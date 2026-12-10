package com.sproutshield.child.data.local

import androidx.room.Entity
import androidx.room.PrimaryKey

/**
 * Local queue of location fixes captured while offline or awaiting batch sync.
 */
@Entity(tableName = "pending_locations")
data class PendingLocation(
    @PrimaryKey(autoGenerate = true)
    val id: Long = 0,
    val latitude: Double,
    val longitude: Double,
    val accuracyMeters: Float? = null,
    val source: String? = null,
    val precision: String? = null,
    val recordedAt: Long = System.currentTimeMillis()
)
