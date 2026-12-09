package com.sproutshield.child.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.VpnService
import android.os.Build
import android.os.ParcelFileDescriptor
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.sproutshield.child.MainActivity
import com.sproutshield.child.R
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.service.dns.BlockedSiteTracker
import com.sproutshield.child.service.dns.CloudflareDohClient
import com.sproutshield.child.service.dns.DnsPacketProcessor
import com.sproutshield.child.service.dns.DnsPolicyEvaluator
import com.sproutshield.child.service.dns.DomainTrie
import com.sproutshield.child.service.dns.IpUdpPacketCodec
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import java.io.FileInputStream
import java.io.FileOutputStream
import java.util.concurrent.ConcurrentHashMap

/**
 * Dual-stack local DNS-filtering VPN.
 *
 * Captures DNS packets sent to virtual DNS servers (10.10.0.2 / fd00:10:10::2),
 * applies hybrid local rules (allow/block/categories/SafeSearch/DoH canary guard),
 * and forwards remaining queries over encrypted Cloudflare DoH while excluding
 * SproutShield itself via [VpnService.Builder.addDisallowedApplication].
 */
class SproutVpnService : VpnService() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val dohClient = CloudflareDohClient()
    private val recentBlockAlerts = ConcurrentHashMap<String, Long>()
    private val recentBlockNotifications = ConcurrentHashMap<String, Long>()
    private val writeLock = Any()
    private val inFlightLimiter = Semaphore(32)

    private data class DnsPolicyKey(
        val webRules: List<com.sproutshield.child.data.model.WebRule>,
        val webFiltering: com.sproutshield.child.data.model.WebFilteringSettings,
        val screenTime: com.sproutshield.child.data.model.ScreenTimeSettings
    )

    private val evaluatorLock = Any()

    @Volatile
    private var compiledKey: DnsPolicyKey? = null

    @Volatile
    private var evaluator: DnsPolicyEvaluator = DnsPolicyEvaluator.compile(PolicyCache.current())
    private var tunInterface: ParcelFileDescriptor? = null
    private var packetLoopJob: Job? = null
    private var policyObserverJob: Job? = null

    private val processor by lazy {
        DnsPacketProcessor(dohClient) { domain, reason ->
            notifyBlocked(domain, reason)
        }
    }

    override fun onCreate() {
        super.onCreate()
        PolicyCache.ensureLoaded(this)
        updateEvaluatorIfNeeded(PolicyCache.current())
        createNotificationChannels()

        policyObserverJob = serviceScope.launch {
            PolicyCache.policy.collect { policy ->
                updateEvaluatorIfNeeded(policy)
                if (!policy.shouldRunWebShield() && isRunning) {
                    Log.i(TAG, "Web filtering disabled by policy; stopping Web Shield VPN")
                    stopVpn()
                    stopSelf()
                }
            }
        }
    }

    private fun updateEvaluatorIfNeeded(policy: com.sproutshield.child.data.model.Policy) {
        val key = DnsPolicyKey(policy.webRules, policy.webFiltering, policy.screenTime)
        if (key == compiledKey) return
        synchronized(evaluatorLock) {
            if (key == compiledKey) return
            evaluator = DnsPolicyEvaluator.compile(policy)
            compiledKey = key
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopVpn()
                stopSelf()
                return START_NOT_STICKY
            }
        }

        PolicyCache.ensureLoaded(this)
        val policy = PolicyCache.current()
        updateEvaluatorIfNeeded(policy)

        if (!SecureStorage.getInstance(this).isPaired || !policy.shouldRunWebShield()) {
            stopVpn()
            stopSelf()
            return START_NOT_STICKY
        }

        startForegroundNotification()
        if (tunInterface == null) {
            if (!establishVpn()) {
                stopSelf()
                return START_NOT_STICKY
            }
        }
        return START_STICKY
    }

    override fun onRevoke() {
        Log.w(TAG, "Web Shield VPN permission revoked by user/system")
        isRunning = false
        AlertReporter.getInstance(this).report(
            category = "tamper",
            severity = "high",
            summary = "SproutShield Web Shield (VPN) was turned off",
            details = "Website and SafeSearch DNS protection was paused on this device."
        )
        postAlertNotification(
            id = NOTIFICATION_ID_TAMPER,
            title = "SproutShield Web Shield paused",
            text = "Web filtering is currently turned off. Open SproutShield to resume protection."
        )
        stopVpn()
        stopSelf()
        super.onRevoke()
    }

    override fun onDestroy() {
        stopVpn()
        serviceScope.cancel()
        super.onDestroy()
    }

    private fun startForegroundNotification() {
        val openIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )

        val notification: Notification = NotificationCompat.Builder(this, CHANNEL_VPN_STATUS)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("SproutShield Web Shield active")
            .setContentText("Protecting browsing & search safely with Cloudflare DNS")
            .setOngoing(true)
            .setSilent(true)
            .setContentIntent(openIntent)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(
                NOTIFICATION_ID_FOREGROUND,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
            )
        } else {
            startForeground(NOTIFICATION_ID_FOREGROUND, notification)
        }
    }

    private fun establishVpn(): Boolean {
        val builder = Builder()
            .setSession("SproutShield Web Shield")
            .setBlocking(true)
            .setMtu(1500)
            .addAddress("10.10.0.1", 32)
            .addDnsServer("10.10.0.2")
            .addRoute("10.10.0.2", 32)
            .addAddress("fd00:10:10::1", 128)
            .addDnsServer("fd00:10:10::2")
            .addRoute("fd00:10:10::2", 128)

        try {
            builder.addDisallowedApplication(packageName)
        } catch (e: Exception) {
            Log.w(TAG, "addDisallowedApplication failed", e)
        }

        val pfd = try {
            builder.establish()
        } catch (e: Exception) {
            Log.e(TAG, "Failed to establish VPN interface", e)
            null
        }

        if (pfd == null) {
            Log.w(TAG, "VpnService.Builder.establish() returned null (not prepared?)")
            isRunning = false
            return false
        }

        tunInterface = pfd
        isRunning = true
        Log.i(TAG, "Web Shield dual-stack DNS VPN established")

        packetLoopJob = serviceScope.launch {
            runPacketLoop(pfd)
        }
        return true
    }

    private fun runPacketLoop(pfd: ParcelFileDescriptor) {
        val input = FileInputStream(pfd.fileDescriptor)
        val output = FileOutputStream(pfd.fileDescriptor)
        val buffer = ByteArray(2048)

        while (isRunning) {
            val readLen = try {
                input.read(buffer)
            } catch (e: Exception) {
                if (isRunning) Log.w(TAG, "TUN read stopped: ${e.message}")
                break
            }
            if (readLen < 0) break
            if (readLen == 0) {
                Thread.sleep(10)
                continue
            }

            val rawPacket = buffer.copyOfRange(0, readLen)
            val udpDns = IpUdpPacketCodec.parseUdpDns(rawPacket, readLen)
            if (udpDns != null && udpDns.dstPort == 53) {
                serviceScope.launch {
                    inFlightLimiter.withPermit {
                        val dnsReply = processor.process(udpDns.dnsPayload, evaluator) ?: return@withPermit
                        val ipReply = IpUdpPacketCodec.buildUdpReply(udpDns, dnsReply)
                        writeTunPacket(output, ipReply)
                    }
                }
                continue
            }

            // Fast-fail TCP SYN to 10.10.0.2 / fd00:10:10::2 (e.g., port 853 DoT probes) with RST+ACK
            val tcpSyn = IpUdpPacketCodec.parseTcpSyn(rawPacket, readLen)
            if (tcpSyn != null) {
                val rst = IpUdpPacketCodec.buildTcpRstAck(tcpSyn)
                writeTunPacket(output, rst)
            }
        }
    }

    private fun writeTunPacket(output: FileOutputStream, packet: ByteArray) {
        synchronized(writeLock) {
            if (!isRunning) return
            try {
                output.write(packet)
            } catch (_: Exception) {
                // Interface closed
            }
        }
    }

    private fun notifyBlocked(domain: String, reason: String) {
        val entry = BlockedSiteTracker.getInstance(this).record(domain, reason) ?: return
        if (reason == "cloudflare_family") return

        val now = System.currentTimeMillis()
        val lastNotif = recentBlockNotifications[entry.key]
        if (lastNotif == null || now - lastNotif >= BLOCK_NOTIFICATION_COOLDOWN_MS) {
            if (recentBlockNotifications.size > 512) recentBlockNotifications.clear()
            recentBlockNotifications[entry.key] = now
            postBlockedSiteNotification(
                title = "Blocked by SproutShield",
                text = formatBlockedSiteMessage(entry.displayDomain, reason)
            )
        }

        val last = recentBlockAlerts[entry.key]
        if (last != null && now - last < BLOCK_REPORT_COOLDOWN_MS) return
        if (recentBlockAlerts.size > 512) recentBlockAlerts.clear()
        recentBlockAlerts[entry.key] = now

        AlertReporter.getInstance(this).report(
            category = "web_blocked",
            severity = "low",
            summary = "Blocked access to ${entry.displayDomain}",
            details = "Policy rule: $reason"
        )
    }

    private fun postBlockedSiteNotification(title: String, text: String) {
        val nm = getSystemService(NotificationManager::class.java) ?: return
        val openIntent = PendingIntent.getActivity(
            this,
            NOTIFICATION_ID_SITE_BLOCKED,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification = NotificationCompat.Builder(this, CHANNEL_SITE_BLOCKED)
            .setSmallIcon(R.drawable.ic_shield_check)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setOnlyAlertOnce(false)
            .setDefaults(NotificationCompat.DEFAULT_ALL)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_STATUS)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setTimeoutAfter(8_000L)
            .setContentIntent(openIntent)
            .build()
        try {
            nm.notify(NOTIFICATION_ID_SITE_BLOCKED, notification)
        } catch (_: SecurityException) {
            // POST_NOTIFICATIONS permission not granted
        }
    }

    private fun postAlertNotification(id: Int, title: String, text: String) {
        val nm = getSystemService(NotificationManager::class.java) ?: return
        val openIntent = PendingIntent.getActivity(
            this,
            id,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification = NotificationCompat.Builder(this, CHANNEL_WEB_ALERTS)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title)
            .setContentText(text)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setContentIntent(openIntent)
            .build()
        try {
            nm.notify(id, notification)
        } catch (_: SecurityException) {
            // POST_NOTIFICATIONS permission not granted
        }
    }

    private fun createNotificationChannels() {
        val nm = getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(
                CHANNEL_VPN_STATUS,
                "Web Shield Status",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Persistent indicator while local DNS web filtering is running."
                setShowBadge(false)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(
                CHANNEL_WEB_ALERTS,
                "Web Shield Alerts",
                NotificationManager.IMPORTANCE_DEFAULT
            ).apply {
                description = "Alerts if Web Shield protection needs attention or was turned off."
            }
        )
        // Remove the legacy silent channel so existing installs pick up heads-up peeking.
        nm.deleteNotificationChannel(LEGACY_CHANNEL_SITE_BLOCKED)
        nm.createNotificationChannel(
            NotificationChannel(
                CHANNEL_SITE_BLOCKED,
                "Blocked Websites",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Heads-up banner when a website is blocked by your family policy."
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                setShowBadge(false)
            }
        )
    }

    private fun stopVpn() {
        isRunning = false
        packetLoopJob?.cancel()
        packetLoopJob = null
        try {
            tunInterface?.close()
        } catch (_: Exception) {
        }
        tunInterface = null
    }

    companion object {
        private const val TAG = "SproutVpnService"
        private const val CHANNEL_VPN_STATUS = "sproutshield_vpn_status"
        private const val CHANNEL_WEB_ALERTS = "sproutshield_web_alerts"
        private const val LEGACY_CHANNEL_SITE_BLOCKED = "sproutshield_site_blocked"
        private const val CHANNEL_SITE_BLOCKED = "sproutshield_site_blocked_v2"
        private const val NOTIFICATION_ID_FOREGROUND = 1001
        private const val NOTIFICATION_ID_TAMPER = 1002
        private const val NOTIFICATION_ID_SITE_BLOCKED = 1003
        private const val BLOCK_NOTIFICATION_COOLDOWN_MS = 10_000L
        private const val BLOCK_REPORT_COOLDOWN_MS = 30L * 60L * 1000L

        internal fun formatBlockedSiteMessage(displayDomain: String, reason: String?): String = when {
            reason == "internet_paused" ->
                "Internet is currently paused by your family policy."
            reason != null && reason.startsWith("schedule:", ignoreCase = true) -> {
                val name = reason.removePrefix("schedule:").trim()
                if (name.isNotEmpty()) "$displayDomain is paused during \"$name\"."
                else "$displayDomain is paused during an active schedule."
            }
            reason != null && reason.startsWith("category:", ignoreCase = true) ->
                "$displayDomain is blocked (${BlockedSiteTracker.formatReasonLabel(reason)})."
            reason == "cloudflare_malware" ->
                "$displayDomain was blocked for your safety."
            else ->
                "$displayDomain is blocked by your family policy."
        }

        const val ACTION_START = "com.sproutshield.child.vpn.START"
        const val ACTION_STOP = "com.sproutshield.child.vpn.STOP"

        @Volatile
        var isRunning: Boolean = false
            private set

        fun isPrepared(context: Context): Boolean = prepare(context) == null

        fun start(context: Context) {
            val intent = Intent(context, SproutVpnService::class.java).apply {
                action = ACTION_START
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun stop(context: Context) {
            if (!isRunning) return
            val intent = Intent(context, SproutVpnService::class.java).apply {
                action = ACTION_STOP
            }
            context.startService(intent)
        }

        fun startIfEnabledAndPrepared(context: Context) {
            val storage = SecureStorage.getInstance(context)
            val policy = PolicyCache.ensureLoaded(context)
            if (!storage.isPaired || !policy.shouldRunWebShield()) return
            if (!isPrepared(context) || isRunning) return
            try {
                start(context)
            } catch (e: Exception) {
                Log.w(TAG, "Unable to auto-start VPN from current context: ${e.message}")
            }
        }
    }
}
