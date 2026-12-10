package com.sproutshield.child.data.local

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.Query

@Dao
interface PendingLocationDao {

    @Insert
    suspend fun insert(location: PendingLocation): Long

    @Query("SELECT * FROM pending_locations ORDER BY recordedAt ASC LIMIT :limit")
    suspend fun oldest(limit: Int): List<PendingLocation>

    @Query("SELECT COUNT(*) FROM pending_locations")
    suspend fun count(): Int

    @Query("DELETE FROM pending_locations WHERE id IN (:ids)")
    suspend fun deleteByIds(ids: List<Long>)

    @Query("DELETE FROM pending_locations WHERE recordedAt < :cutoff")
    suspend fun deleteOlderThan(cutoff: Long)

    @Query(
        "DELETE FROM pending_locations WHERE id NOT IN " +
            "(SELECT id FROM pending_locations ORDER BY recordedAt DESC LIMIT :keepCount)"
    )
    suspend fun trimToLatest(keepCount: Int)
}
