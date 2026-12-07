package com.sproutshield.child

import android.app.Application
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.service.AlertReporter
import com.sproutshield.child.service.PolicyCache
import com.sproutshield.child.service.SproutVpnService
import com.sproutshield.child.service.SproutWorker

class SproutApplication : Application() {

    override fun onCreate() {
        super.onCreate()
        // Load persisted policy synchronously and resume protection on process startup.
        if (SecureStorage.getInstance(this).isPaired) {
            PolicyCache.ensureLoaded(this)
            SproutWorker.schedule(this)
            SproutVpnService.startIfEnabledAndPrepared(this)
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
                }
            }
        })
    }
}
