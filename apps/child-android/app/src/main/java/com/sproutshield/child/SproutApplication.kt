package com.sproutshield.child

import android.app.Application
import android.app.KeyguardManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.PowerManager
import android.os.SystemClock
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.service.AlertReporter
import com.sproutshield.child.service.BackgroundLocationManager
import com.sproutshield.child.service.GeofenceManager
import com.sproutshield.child.service.LocationQueue
import com.sproutshield.child.service.PolicyCache
import com.sproutshield.child.service.SproutVpnService
import com.sproutshield.child.service.SproutWorker
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

class SproutApplication : Application() {

    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    @Volatile
    private var lastValidatedNetworkHandle: Long = -1L

    @Volatile
    private var lastNetworkLocationTriggerElapsedMs: Long = 0L

    override fun onCreate() {
        super.onCreate()
        // Load persisted policy synchronously and resume protection on process startup.
        if (SecureStorage.getInstance(this).isPaired) {
            val policy = PolicyCache.ensureLoaded(this)
            SproutWorker.schedule(this)
            SproutVpnService.startIfEnabledAndPrepared(this)
            runCatching { GeofenceManager.syncGeofences(this, policy.locationRules, force = true) }
            runCatching { BackgroundLocationManager.syncRegistration(this, policy.locationSettings.highDetailTrail, force = true) }
        }
        registerNetworkCallback()
    }

    private fun registerNetworkCallback() {
        val request = NetworkRequest.Builder()
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        val connectivityManager = getSystemService(ConnectivityManager::class.java)
        connectivityManager?.registerNetworkCallback(request, object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                AlertReporter.getInstance(this@SproutApplication).flush()
                if (SecureStorage.getInstance(this@SproutApplication).isPaired) {
                    SproutWorker.enqueueVersionCheckInIfNeeded(this@SproutApplication)
                    appScope.launch {
                        LocationQueue.getInstance(this@SproutApplication).flush()
                    }
                }
            }

            override fun onLost(network: Network) {
                if (lastValidatedNetworkHandle == network.networkHandle) {
                    lastValidatedNetworkHandle = -1L
                }
            }

            override fun onCapabilitiesChanged(network: Network, networkCapabilities: NetworkCapabilities) {
                val isValidated =
                    networkCapabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                        networkCapabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
                if (!isValidated) return

                val networkChanged = network.networkHandle != lastValidatedNetworkHandle
                if (!networkChanged) return
                lastValidatedNetworkHandle = network.networkHandle

                val isWifi = networkCapabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                val powerManager = getSystemService(PowerManager::class.java)
                val keyguardManager = getSystemService(KeyguardManager::class.java)
                val isInteractiveUnlocked =
                    powerManager?.isInteractive != false && keyguardManager?.isKeyguardLocked != true
                val nowElapsed = SystemClock.elapsedRealtime()
                val elapsed = if (lastNetworkLocationTriggerElapsedMs == 0L) {
                    Long.MAX_VALUE
                } else {
                    nowElapsed - lastNetworkLocationTriggerElapsedMs
                }

                if (SproutWorker.shouldTriggerNetworkLocationSync(
                        isPaired = SecureStorage.getInstance(this@SproutApplication).isPaired,
                        isValidatedInternet = true,
                        networkChanged = true,
                        isWifi = isWifi,
                        isInteractiveUnlocked = isInteractiveUnlocked,
                        elapsedSinceLastTriggerMs = elapsed
                    )
                ) {
                    lastNetworkLocationTriggerElapsedMs = nowElapsed
                    SproutWorker.enqueueNetworkTransitionLocationSync(this@SproutApplication)
                }
            }
        })
    }
}
