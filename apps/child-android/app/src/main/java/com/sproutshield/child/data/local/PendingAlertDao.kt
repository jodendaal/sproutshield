package com.sproutshield.child.data.local

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.Query

@Dao
interface PendingAlertDao {

    @Insert
    suspend fun insert(alert: PendingAlert): Long

    @Query("SELECT * FROM pending_alerts ORDER BY createdAt ASC LIMIT :limit")
    suspend fun oldest(limit: Int): List<PendingAlert>

    @Query("SELECT COUNT(*) FROM pending_alerts")
    suspend fun count(): Int

    @Query("SELECT COUNT(*) FROM pending_alerts WHERE fingerprint = :fingerprint")
    suspend fun countByFingerprint(fingerprint: String): Int

    @Query("DELETE FROM pending_alerts WHERE id = :id")
    suspend fun delete(id: Long)

    @Query("DELETE FROM pending_alerts WHERE createdAt < :cutoff")
    suspend fun deleteOlderThan(cutoff: Long)
}
