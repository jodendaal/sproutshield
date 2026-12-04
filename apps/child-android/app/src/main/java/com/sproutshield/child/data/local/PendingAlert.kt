package com.sproutshield.child.data.local

import androidx.room.Entity
import androidx.room.PrimaryKey

/**
 * Local queue of alerts waiting to be sent to the parent dashboard.
 *
 * Alerts are persisted here when the device is offline and flushed when
 * connectivity returns.
 */
@Entity(tableName = "pending_alerts")
data class PendingAlert(
    @PrimaryKey(autoGenerate = true)
    val id: Long = 0,
    val category: String,
    val severity: String,
    val summary: String,
    val details: String?,
    val confidence: Float? = null,
    val createdAt: Long = System.currentTimeMillis()
)
