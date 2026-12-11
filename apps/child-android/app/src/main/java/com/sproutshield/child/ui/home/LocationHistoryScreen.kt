package com.sproutshield.child.ui.home

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color as AndroidColor
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.BitmapDrawable
import android.view.MotionEvent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DateRangePicker
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDateRangePickerState
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import com.sproutshield.child.BuildConfig
import com.sproutshield.child.R
import com.sproutshield.child.data.remote.model.DeviceLocationHistoryDto
import com.sproutshield.child.data.remote.model.FamilyMemberLiveLocationDto
import com.sproutshield.child.data.remote.model.FamilyMemberLocationDeviceDto
import com.sproutshield.child.data.remote.model.LocationHistoryPointDto
import com.sproutshield.child.data.remote.model.LocationHistoryStopDto
import com.sproutshield.child.data.remote.model.SavedPlaceDto
import com.sproutshield.child.data.repository.ChildRepository
import com.sproutshield.child.ui.components.SproutSectionCard
import com.sproutshield.child.ui.theme.SproutBorder
import com.sproutshield.child.ui.theme.SproutPrimary
import com.sproutshield.child.ui.theme.SproutPrimaryContainer
import com.sproutshield.child.ui.theme.SproutSurface
import com.sproutshield.child.ui.theme.SproutSurfaceSubtle
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.osmdroid.config.Configuration
import org.osmdroid.tileprovider.tilesource.TileSourceFactory
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Marker
import org.osmdroid.views.overlay.Overlay
import org.osmdroid.views.overlay.Polygon
import org.osmdroid.views.overlay.Polyline
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import kotlin.math.max
import kotlin.math.roundToInt

internal const val DEFAULT_HISTORY_MAP_ZOOM = 14.0
internal const val MAX_INITIAL_HISTORY_FIT_ZOOM = 14.0
internal const val PLAYBACK_TICK_MS = 50L
internal const val PLAYBACK_SEGMENTS_PER_SECOND_AT_1X = 1.0
internal const val PLAYBACK_STATIONARY_RADIUS_METERS = 25.0
private const val MIN_FIT_BOUNDING_SPAN_DEGREES = 1e-4
private const val UI_PREFS_NAME = "sproutshield_ui_prefs"
private const val KEY_DISTANCE_UNIT = "distance_unit"
private const val METERS_PER_MILE = 1609.344
private const val FEET_PER_METER = 3.28084

internal enum class DistanceUnit(val prefValue: String) {
    KM("km"),
    MI("mi")
}

internal fun formatDistance(meters: Double, unit: DistanceUnit): String {
    val safeMeters = if (meters.isFinite() && meters > 0.0) meters else 0.0
    return if (unit == DistanceUnit.MI) {
        val miles = safeMeters / METERS_PER_MILE
        if (miles >= 0.1) {
            "${java.lang.String.format(java.util.Locale.US, "%.1f", miles)} mi"
        } else {
            "${(safeMeters * FEET_PER_METER).roundToInt()} ft"
        }
    } else {
        if (safeMeters >= 1000.0) {
            "${java.lang.String.format(java.util.Locale.US, "%.1f", safeMeters / 1000.0)} km"
        } else {
            "${safeMeters.roundToInt()} m"
        }
    }
}

private fun haversineMeters(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
    val r = 6_371_000.0
    val dLat = Math.toRadians(lat2 - lat1)
    val dLon = Math.toRadians(lon2 - lon1)
    val sinLat = kotlin.math.sin(dLat / 2.0)
    val sinLon = kotlin.math.sin(dLon / 2.0)
    val a = sinLat * sinLat +
        kotlin.math.cos(Math.toRadians(lat1)) * kotlin.math.cos(Math.toRadians(lat2)) * sinLon * sinLon
    return 2.0 * r * kotlin.math.atan2(kotlin.math.sqrt(a), kotlin.math.sqrt((1.0 - a).coerceAtLeast(0.0)))
}

internal fun buildPlaybackStepTimestamps(
    devices: List<DeviceLocationHistoryDto>,
    stationaryRadiusMeters: Double = PLAYBACK_STATIONARY_RADIUS_METERS
): List<Long> {
    val timestampSet = linkedSetOf<Long>()
    for (device in devices) {
        val valid = device.points.mapNotNull { p ->
            val ts = parseInstantMs(p.timestamp) ?: return@mapNotNull null
            Triple(p.latitude, p.longitude, ts to (p.source.equals("check_in", ignoreCase = true)))
        }
        if (valid.isEmpty()) continue

        var lastKept = valid[0]
        timestampSet.add(lastKept.third.first)

        for (i in 1 until valid.size) {
            val curr = valid[i]
            val isLast = i == valid.lastIndex
            val distFromLast = haversineMeters(lastKept.first, lastKept.second, curr.first, curr.second)
            val next = if (!isLast) valid[i + 1] else null
            val nextMovesAway = next != null &&
                haversineMeters(lastKept.first, lastKept.second, next.first, next.second) >= stationaryRadiusMeters

            if (isLast || curr.third.second || distFromLast >= stationaryRadiusMeters || nextMovesAway) {
                timestampSet.add(curr.third.first)
                lastKept = curr
            }
        }
    }
    return timestampSet.sorted()
}

internal fun timestampAtPlaybackProgress(stepTimestamps: List<Long>, progress: Double): Long {
    if (stepTimestamps.isEmpty()) return 0L
    val maxIndex = stepTimestamps.size - 1
    if (maxIndex <= 0) return stepTimestamps[0]

    val clamped = progress.coerceIn(0.0, maxIndex.toDouble())
    val idx = kotlin.math.floor(clamped).toInt()
    if (idx >= maxIndex) {
        return stepTimestamps[maxIndex]
    }
    val frac = clamped - idx.toDouble()
    val t0 = stepTimestamps[idx]
    val t1 = stepTimestamps[idx + 1]
    return t0 + ((t1 - t0) * frac).roundToInt().toLong()
}

internal fun playbackProgressFromTimestamp(stepTimestamps: List<Long>, timestampMs: Long): Double {
    if (stepTimestamps.size <= 1) return 0.0
    val maxIndex = stepTimestamps.size - 1
    if (timestampMs <= stepTimestamps[0]) return 0.0
    if (timestampMs >= stepTimestamps[maxIndex]) return maxIndex.toDouble()

    var lo = 0
    var hi = maxIndex
    while (lo + 1 < hi) {
        val mid = (lo + hi) ushr 1
        if (stepTimestamps[mid] <= timestampMs) lo = mid else hi = mid
    }

    val t0 = stepTimestamps[lo]
    val t1 = stepTimestamps[lo + 1]
    val span = (t1 - t0).coerceAtLeast(1L)
    return lo.toDouble() + (timestampMs - t0).toDouble() / span.toDouble()
}

internal fun advancePlaybackProgress(
    currentProgress: Double,
    maxIndex: Int,
    speed: Double,
    tickMs: Long = PLAYBACK_TICK_MS,
    segmentsPerSecondAt1x: Double = PLAYBACK_SEGMENTS_PER_SECOND_AT_1X
): Pair<Double, Boolean> {
    if (maxIndex <= 0) return 0.0 to true
    val delta = (tickMs.toDouble() / 1000.0) * segmentsPerSecondAt1x * speed.coerceAtLeast(0.1)
    val next = currentProgress + delta
    return if (next >= maxIndex.toDouble()) {
        maxIndex.toDouble() to true
    } else {
        next.coerceAtLeast(0.0) to false
    }
}

internal fun getAdjacentPlaybackIndices(progress: Double, maxIndex: Int): Pair<Int?, Int?> {
    if (maxIndex <= 0) return null to null
    val clamped = progress.coerceIn(0.0, maxIndex.toDouble())
    val eps = 1e-6
    val prevIndex = if (clamped <= eps) null else (kotlin.math.ceil(clamped - eps).toInt() - 1).coerceAtLeast(0)
    val nextIndex = if (clamped >= maxIndex.toDouble() - eps) null else (kotlin.math.floor(clamped + eps).toInt() + 1).coerceAtMost(maxIndex)
    return prevIndex to nextIndex
}

internal sealed interface InitialMapCameraPlan {
    data class CenterAt(
        val latitude: Double,
        val longitude: Double,
        val zoom: Double
    ) : InitialMapCameraPlan

    data class FitBounds(val maxZoom: Double) : InitialMapCameraPlan
}

internal fun computeInitialHistoryCameraPlan(
    points: List<Pair<Double, Double>>,
    defaultZoom: Double = DEFAULT_HISTORY_MAP_ZOOM,
    maxFitZoom: Double = MAX_INITIAL_HISTORY_FIT_ZOOM
): InitialMapCameraPlan? {
    if (points.isEmpty()) return null
    val effectiveZoom = defaultZoom.coerceAtMost(maxFitZoom)
    if (points.size == 1) {
        val (lat, lon) = points[0]
        return InitialMapCameraPlan.CenterAt(lat, lon, effectiveZoom)
    }
    var minLat = Double.POSITIVE_INFINITY
    var maxLat = Double.NEGATIVE_INFINITY
    var minLon = Double.POSITIVE_INFINITY
    var maxLon = Double.NEGATIVE_INFINITY
    for ((lat, lon) in points) {
        if (lat < minLat) minLat = lat
        if (lat > maxLat) maxLat = lat
        if (lon < minLon) minLon = lon
        if (lon > maxLon) maxLon = lon
    }
    val latSpan = maxLat - minLat
    val lonSpan = maxLon - minLon
    if (latSpan < MIN_FIT_BOUNDING_SPAN_DEGREES && lonSpan < MIN_FIT_BOUNDING_SPAN_DEGREES) {
        return InitialMapCameraPlan.CenterAt(
            latitude = (minLat + maxLat) / 2.0,
            longitude = (minLon + maxLon) / 2.0,
            zoom = effectiveZoom
        )
    }
    return InitialMapCameraPlan.FitBounds(maxZoom = maxFitZoom)
}

internal fun shouldDisallowParentIntercept(actionMasked: Int): Boolean? = when (actionMasked) {
    MotionEvent.ACTION_DOWN,
    MotionEvent.ACTION_POINTER_DOWN,
    MotionEvent.ACTION_MOVE -> true
    MotionEvent.ACTION_UP,
    MotionEvent.ACTION_CANCEL -> false
    else -> null
}

private class SingleFingerPanMapView(context: Context) : MapView(context) {
    override fun dispatchTouchEvent(ev: MotionEvent): Boolean {
        shouldDisallowParentIntercept(ev.actionMasked)?.let { disallow ->
            parent?.requestDisallowInterceptTouchEvent(disallow)
        }
        return super.dispatchTouchEvent(ev)
    }
}

private enum class LocationSectionMode(val label: String) {
    HISTORY("History"),
    FAMILY("Family")
}

internal fun isDesktopPlatform(platform: String): Boolean {
    return when (platform.trim().lowercase()) {
        "windows", "macos", "linux", "desktop" -> true
        else -> false
    }
}

internal fun selectPrimaryFamilyDevice(
    devices: List<FamilyMemberLocationDeviceDto>,
    showDesktops: Boolean
): FamilyMemberLocationDeviceDto? {
    val filtered = if (showDesktops) devices else devices.filterNot { isDesktopPlatform(it.platform) }
    if (filtered.isEmpty()) return null
    return filtered.maxByOrNull { parseInstantMs(it.updatedAt) ?: Long.MIN_VALUE }
}

internal fun historyPersonKey(dev: DeviceLocationHistoryDto): String =
    dev.personId?.takeIf { it.isNotBlank() }
        ?: dev.personName?.takeIf { it.isNotBlank() }
        ?: dev.deviceId

internal data class HistoryPersonOption(
    val key: String,
    val label: String,
    val isSelf: Boolean
)

internal fun buildHistoryPeople(allDevices: List<DeviceLocationHistoryDto>): List<HistoryPersonOption> {
    val byKey = linkedMapOf<String, HistoryPersonOption>()
    for (dev in allDevices) {
        val key = historyPersonKey(dev)
        val baseLabel = dev.personName?.takeIf { it.isNotBlank() } ?: dev.deviceName
        val existing = byKey[key]
        if (existing == null) {
            byKey[key] = HistoryPersonOption(
                key = key,
                label = if (dev.isSelf) "You" else baseLabel,
                isSelf = dev.isSelf
            )
        } else if (dev.isSelf && !existing.isSelf) {
            byKey[key] = existing.copy(label = "You", isSelf = true)
        }
    }
    return byKey.values.sortedWith(compareByDescending<HistoryPersonOption> { it.isSelf }.thenBy { it.label.lowercase() })
}

internal fun resolveVisibleHistoryDevices(
    allDevices: List<DeviceLocationHistoryDto>,
    selectedPersonKeys: Set<String>?
): List<DeviceLocationHistoryDto> {
    if (selectedPersonKeys == null) {
        val selfDevices = allDevices.filter { it.isSelf }
        return if (selfDevices.isNotEmpty()) selfDevices else allDevices
    }
    return allDevices.filter { historyPersonKey(it) in selectedPersonKeys }
}

private enum class HistoryRangePreset(val label: String) {
    TODAY("Today"),
    DAYS_7("7d"),
    DAYS_30("30d"),
    CUSTOM("Custom")
}

private enum class HistoryMapViewMode(val label: String) {
    ROUTE("Route"),
    POINTS("Points"),
    HEATMAP("Heatmap")
}

private enum class HistoryPrecisionOption(val apiValue: String, val label: String) {
    ALL("all", "All fixes"),
    PRECISE("precise", "Precise GPS"),
    APPROX("approximate", "Approximate"),
    CHECK_IN("check_in", "Check-ins")
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun LocationHistorySection(
    repository: ChildRepository,
    modifier: Modifier = Modifier
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    LaunchedEffect(Unit) {
        Configuration.getInstance().userAgentValue = BuildConfig.APPLICATION_ID
    }

    var sectionMode by remember { mutableStateOf(LocationSectionMode.HISTORY) }
    var showDesktops by remember { mutableStateOf(false) }
    var familyMembers by remember { mutableStateOf<List<FamilyMemberLiveLocationDto>>(emptyList()) }
    var familyPlaces by remember { mutableStateOf<List<SavedPlaceDto>>(emptyList()) }
    var familyLoading by remember { mutableStateOf(false) }
    var familyErrorMsg by remember { mutableStateOf<String?>(null) }
    var selectedFamilyUserId by remember { mutableStateOf<String?>(null) }
    val familyCameraState = remember { OsmFamilyMapCameraState() }

    var rangePreset by remember { mutableStateOf(HistoryRangePreset.TODAY) }
    var dayOffset by remember { mutableIntStateOf(0) }
    var customStartMs by remember { mutableStateOf<Long?>(null) }
    var customEndMs by remember { mutableStateOf<Long?>(null) }
    var showDatePicker by remember { mutableStateOf(false) }
    var showFiltersSheet by remember { mutableStateOf(false) }

    var precisionOption by remember { mutableStateOf(HistoryPrecisionOption.PRECISE) }
    var viewMode by remember { mutableStateOf(HistoryMapViewMode.HEATMAP) }
    var selectedDeviceId by remember { mutableStateOf<String?>(null) }
    var selectedPersonKeys by remember { mutableStateOf<Set<String>?>(null) }

    var allHistoryDevices by remember { mutableStateOf<List<DeviceLocationHistoryDto>>(emptyList()) }
    var places by remember { mutableStateOf<List<SavedPlaceDto>>(emptyList()) }
    var retentionDays by remember { mutableStateOf<Int?>(null) }
    var isLoading by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }

    var selectedStop by remember { mutableStateOf<LocationHistoryStopDto?>(null) }
    var playbackProgress by remember { mutableStateOf<Double?>(null) }
    var isPlaying by remember { mutableStateOf(false) }
    var playbackSpeed by remember { mutableStateOf(0.5) }
    var distanceUnit by remember {
        val saved = context.getSharedPreferences(UI_PREFS_NAME, Context.MODE_PRIVATE)
            .getString(KEY_DISTANCE_UNIT, DistanceUnit.KM.prefValue)
        mutableStateOf(if (saved == DistanceUnit.MI.prefValue) DistanceUnit.MI else DistanceUnit.KM)
    }
    var mapFocusPoint by remember { mutableStateOf<GeoPoint?>(null) }
    val mapCameraState = remember { OsmMapCameraState() }

    val activeFilterCount = (if (selectedDeviceId != null) 1 else 0) +
        (if (precisionOption != HistoryPrecisionOption.PRECISE) 1 else 0)

    fun computeUtcWindow(): Pair<String, String> {
        val zone = ZoneId.systemDefault()
        val today = LocalDate.now(zone)
        val (startDate, endDate) = when (rangePreset) {
            HistoryRangePreset.TODAY -> {
                val d = today.plusDays(dayOffset.toLong())
                d to d
            }
            HistoryRangePreset.DAYS_7 -> today.minusDays(6) to today
            HistoryRangePreset.DAYS_30 -> today.minusDays(29) to today
            HistoryRangePreset.CUSTOM -> {
                val s = customStartMs?.let { Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate() } ?: today
                val e = customEndMs?.let { Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate() } ?: s
                s to e
            }
        }
        val fromIso = DateTimeFormatter.ISO_INSTANT.format(startDate.atStartOfDay(zone).toInstant())
        val toIso = DateTimeFormatter.ISO_INSTANT.format(endDate.plusDays(1).atStartOfDay(zone).minusSeconds(1).toInstant())
        return fromIso to toIso
    }

    fun loadFamilyLive() {
        scope.launch {
            familyLoading = true
            familyErrorMsg = null
            repository.getFamilyLiveLocations()
                .onSuccess { res ->
                    familyMembers = res.members
                    familyPlaces = res.places
                }
                .onFailure { err ->
                    familyErrorMsg = err.localizedMessage ?: "Failed to load family locations"
                }
            familyLoading = false
        }
    }

    fun loadHistory() {
        scope.launch {
            isLoading = true
            errorMsg = null
            val (fromIso, toIso) = computeUtcWindow()
            repository.getLocationHistory(
                fromDate = fromIso,
                toDate = toIso,
                targetDeviceId = selectedDeviceId,
                precision = precisionOption.apiValue,
                includeFamily = true
            ).onSuccess { res ->
                allHistoryDevices = res.devices
                places = res.places
                retentionDays = res.retentionDays
                isPlaying = false
                playbackProgress = null
                selectedStop = null
            }.onFailure { err ->
                errorMsg = err.localizedMessage ?: "Failed to load location history"
            }
            isLoading = false
        }
    }

    val historyPeople = remember(allHistoryDevices) { buildHistoryPeople(allHistoryDevices) }
    val devices = remember(allHistoryDevices, selectedPersonKeys) {
        resolveVisibleHistoryDevices(allHistoryDevices, selectedPersonKeys)
    }

    LaunchedEffect(rangePreset, dayOffset, customStartMs, customEndMs, precisionOption, selectedDeviceId) {
        loadHistory()
    }

    LaunchedEffect(sectionMode) {
        if (sectionMode == LocationSectionMode.FAMILY) {
            loadFamilyLive()
        }
    }

    val playbackBounds = remember(devices) {
        var minTs = Long.MAX_VALUE
        var maxTs = Long.MIN_VALUE
        for (d in devices) {
            for (p in d.points) {
                val t = parseInstantMs(p.timestamp) ?: continue
                if (t < minTs) minTs = t
                if (t > maxTs) maxTs = t
            }
        }
        if (minTs == Long.MAX_VALUE || maxTs <= minTs) null else minTs to maxTs
    }

    val stepTimestamps = remember(devices, playbackBounds) {
        val collapsed = buildPlaybackStepTimestamps(devices)
        if (collapsed.size >= 2) {
            collapsed
        } else {
            playbackBounds?.let { listOf(it.first, it.second) } ?: emptyList()
        }
    }

    val playbackTsMs = remember(stepTimestamps, playbackProgress) {
        val progress = playbackProgress ?: return@remember null
        if (stepTimestamps.isEmpty()) null else timestampAtPlaybackProgress(stepTimestamps, progress)
    }

    LaunchedEffect(isPlaying, stepTimestamps, playbackSpeed) {
        val maxIndex = stepTimestamps.size - 1
        if (!isPlaying || maxIndex <= 0) return@LaunchedEffect
        while (isPlaying) {
            delay(PLAYBACK_TICK_MS)
            val current = playbackProgress ?: 0.0
            val (next, finished) = advancePlaybackProgress(current, maxIndex, playbackSpeed)
            playbackProgress = next
            if (finished) {
                isPlaying = false
            }
        }
    }

    Column(modifier = modifier.fillMaxWidth()) {
        // Top-level mode switch: History vs Family Live
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Surface(
                shape = RoundedCornerShape(12.dp),
                color = SproutSurfaceSubtle,
                border = BorderStroke(1.dp, SproutBorder)
            ) {
                Row(modifier = Modifier.padding(3.dp)) {
                    LocationSectionMode.entries.forEach { mode ->
                        val selected = sectionMode == mode
                        Surface(
                            shape = RoundedCornerShape(9.dp),
                            color = if (selected) SproutPrimary else Color.Transparent,
                            modifier = Modifier.clickable {
                                sectionMode = mode
                                mapFocusPoint = null
                                isPlaying = false
                            }
                        ) {
                            Text(
                                text = mode.label,
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.SemiBold,
                                color = if (selected) Color.White else MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                            )
                        }
                    }
                }
            }

            if (sectionMode == LocationSectionMode.FAMILY) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    FilterChip(
                        selected = showDesktops,
                        onClick = { showDesktops = !showDesktops },
                        label = { Text("Desktops", style = MaterialTheme.typography.labelSmall) }
                    )
                    OutlinedButton(
                        onClick = { loadFamilyLive() },
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                        modifier = Modifier.height(32.dp)
                    ) {
                        Text("Refresh", style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }

        if (sectionMode == LocationSectionMode.FAMILY) {
            familyErrorMsg?.let { err ->
                Text(
                    text = err,
                    color = MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(bottom = 8.dp)
                )
            }

            val visibleFamilyPins = remember(familyMembers, showDesktops) {
                familyMembers.mapNotNull { member ->
                    val primary = selectPrimaryFamilyDevice(member.devices, showDesktops)
                    if (primary != null) member to primary else null
                }
            }

            SproutSectionCard(
                contentPadding = PaddingValues(0.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .height(340.dp)
                    .padding(bottom = 12.dp)
            ) {
                Box(modifier = Modifier.fillMaxSize()) {
                    AndroidView(
                        modifier = Modifier.fillMaxSize(),
                        factory = { ctx ->
                            SingleFingerPanMapView(ctx).apply {
                                setTileSource(TileSourceFactory.MAPNIK)
                                setMultiTouchControls(true)
                                controller.setZoom(DEFAULT_HISTORY_MAP_ZOOM)
                            }
                        },
                        update = { mapView ->
                            renderOsmFamilyLiveMap(
                                context = context,
                                mapView = mapView,
                                pins = visibleFamilyPins,
                                places = familyPlaces,
                                selectedUserId = selectedFamilyUserId,
                                focusPoint = mapFocusPoint,
                                cameraState = familyCameraState,
                                onMemberTapped = { member, dev ->
                                    selectedFamilyUserId = member.userId
                                    mapFocusPoint = GeoPoint(dev.latitude, dev.longitude)
                                }
                            )
                        }
                    )
                    if (familyLoading) {
                        Surface(
                            color = Color.White.copy(alpha = 0.92f),
                            shape = RoundedCornerShape(999.dp),
                            modifier = Modifier
                                .align(Alignment.TopStart)
                                .padding(10.dp)
                        ) {
                            Text(
                                text = "Loading…",
                                style = MaterialTheme.typography.labelSmall,
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                            )
                        }
                    }
                }
            }

            SproutSectionCard(contentPadding = PaddingValues(14.dp)) {
                Text(
                    text = "Family Members",
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.padding(bottom = 8.dp)
                )
                if (familyMembers.none { !it.isSelf }) {
                    Text(
                        text = "No other family members are sharing their location yet. A parent can turn on opt-in sharing per person in the Parent Portal.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(bottom = 10.dp)
                    )
                }
                if (visibleFamilyPins.isEmpty() && !familyLoading) {
                    Text(
                        text = "No recent locations available for the current filter.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                } else {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        familyMembers.forEach { member ->
                            val primary = selectPrimaryFamilyDevice(member.devices, showDesktops)
                            val isSelected = selectedFamilyUserId == member.userId
                            Surface(
                                shape = RoundedCornerShape(12.dp),
                                color = if (isSelected) SproutPrimaryContainer else SproutSurfaceSubtle,
                                border = BorderStroke(1.dp, if (isSelected) SproutPrimary else SproutBorder),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable(enabled = primary != null) {
                                        if (primary != null) {
                                            selectedFamilyUserId = member.userId
                                            mapFocusPoint = GeoPoint(primary.latitude, primary.longitude)
                                        }
                                    }
                            ) {
                                Row(
                                    modifier = Modifier.padding(12.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.SpaceBetween
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                                        ) {
                                            Text(
                                                text = member.name.ifBlank { "Family member" },
                                                style = MaterialTheme.typography.bodyMedium,
                                                fontWeight = FontWeight.SemiBold,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis
                                            )
                                            if (member.isSelf) {
                                                Surface(
                                                    shape = RoundedCornerShape(6.dp),
                                                    color = SproutPrimaryContainer
                                                ) {
                                                    Text(
                                                        text = "You",
                                                        style = MaterialTheme.typography.labelSmall,
                                                        color = SproutPrimary,
                                                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                                                    )
                                                }
                                            }
                                            primary?.placeName?.let { place ->
                                                Surface(
                                                    shape = RoundedCornerShape(6.dp),
                                                    color = Color(0xFFCCFBF1)
                                                ) {
                                                    Text(
                                                        text = place,
                                                        style = MaterialTheme.typography.labelSmall,
                                                        color = Color(0xFF0F766E),
                                                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                                                    )
                                                }
                                            }
                                        }
                                        Text(
                                            text = if (primary != null) {
                                                "${primary.deviceName} · ${formatShortDateTime(primary.updatedAt)}"
                                            } else {
                                                "No mobile location yet"
                                            },
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            modifier = Modifier.padding(top = 2.dp)
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        } else {
        // Single clean top bar: Date Range segmented pill + Filters button
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = if (rangePreset == HistoryRangePreset.TODAY) 6.dp else 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Surface(
                shape = RoundedCornerShape(12.dp),
                color = SproutSurfaceSubtle,
                border = BorderStroke(1.dp, SproutBorder)
            ) {
                Row(modifier = Modifier.padding(3.dp)) {
                    HistoryRangePreset.entries.forEach { preset ->
                        val selected = rangePreset == preset
                        Surface(
                            shape = RoundedCornerShape(9.dp),
                            color = if (selected) SproutSurface else Color.Transparent,
                            modifier = Modifier.clickable {
                                if (preset == HistoryRangePreset.CUSTOM) {
                                    showDatePicker = true
                                } else {
                                    rangePreset = preset
                                    dayOffset = 0
                                }
                            }
                        ) {
                            Text(
                                text = preset.label,
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                color = if (selected) SproutPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp)
                            )
                        }
                    }
                }
            }

            OutlinedButton(
                onClick = { showFiltersSheet = true },
                shape = RoundedCornerShape(11.dp),
                border = BorderStroke(1.dp, if (activeFilterCount > 0) SproutPrimary else SproutBorder),
                contentPadding = PaddingValues(horizontal = 11.dp, vertical = 6.dp),
                modifier = Modifier.height(34.dp)
            ) {
                Icon(
                    painter = painterResource(R.drawable.ic_sliders),
                    contentDescription = null,
                    tint = if (activeFilterCount > 0) SproutPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.size(14.dp)
                )
                Spacer(modifier = Modifier.width(5.dp))
                Text(
                    text = if (activeFilterCount > 0) "Filters ($activeFilterCount)" else "Filters",
                    style = MaterialTheme.typography.labelMedium,
                    color = if (activeFilterCount > 0) SproutPrimary else MaterialTheme.colorScheme.onSurface
                )
            }
        }

        // Slim day stepper when viewing single day
        if (rangePreset == HistoryRangePreset.TODAY) {
            val targetDate = LocalDate.now(ZoneId.systemDefault()).plusDays(dayOffset.toLong())
            val dayLabel = when (dayOffset) {
                0 -> "Today, ${targetDate.format(DateTimeFormatter.ofPattern("MMM d"))}"
                -1 -> "Yesterday, ${targetDate.format(DateTimeFormatter.ofPattern("MMM d"))}"
                else -> targetDate.format(DateTimeFormatter.ofPattern("EEE, MMM d"))
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 10.dp),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically
            ) {
                TextButton(
                    onClick = { dayOffset -= 1 },
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
                    modifier = Modifier.height(30.dp)
                ) { Text("‹ Prev", style = MaterialTheme.typography.labelMedium) }

                Text(
                    text = dayLabel,
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.padding(horizontal = 12.dp)
                )

                TextButton(
                    onClick = { dayOffset += 1 },
                    enabled = dayOffset < 0,
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
                    modifier = Modifier.height(30.dp)
                ) { Text("Next ›", style = MaterialTheme.typography.labelMedium) }
            }
        }

        if (retentionDays == 0) {
            SproutSectionCard(
                containerColor = Color(0xFFFEF3C7),
                borderColor = Color(0xFFFCD34D),
                contentPadding = PaddingValues(12.dp),
                modifier = Modifier.padding(bottom = 10.dp)
            ) {
                Text(
                    text = "Location history is turned off by your family settings. Only your latest location is stored.",
                    style = MaterialTheme.typography.bodySmall,
                    color = Color(0xFF92400E)
                )
            }
        }

        if (historyPeople.size > 1) {
            val defaultKeys = historyPeople.filter { it.isSelf }.map { it.key }.toSet()
                .ifEmpty { setOf(historyPeople.first().key) }
            val activeKeys = selectedPersonKeys?.intersect(historyPeople.map { it.key }.toSet())
                ?.takeIf { it.isNotEmpty() }
                ?: defaultKeys

            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
                modifier = Modifier.padding(bottom = 8.dp)
            ) {
                historyPeople.forEach { person ->
                    val selected = person.key in activeKeys
                    FilterChip(
                        selected = selected,
                        onClick = {
                            val next = activeKeys.toMutableSet()
                            if (person.key in next) {
                                if (next.size > 1) next.remove(person.key)
                            } else {
                                next.add(person.key)
                            }
                            selectedPersonKeys = next
                            selectedDeviceId = null
                            isPlaying = false
                            playbackProgress = null
                            selectedStop = null
                        },
                        label = { Text(person.label) }
                    )
                }
            }
        }

        errorMsg?.let { err ->
            Text(
                text = err,
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(bottom = 8.dp)
            )
        }

        // Map Card with floating Route/Points/Heatmap switcher
        SproutSectionCard(
            contentPadding = PaddingValues(0.dp),
            modifier = Modifier
                .fillMaxWidth()
                .height(370.dp)
                .padding(bottom = 12.dp)
        ) {
            Box(modifier = Modifier.fillMaxSize()) {
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = { ctx ->
                        SingleFingerPanMapView(ctx).apply {
                            setTileSource(TileSourceFactory.MAPNIK)
                            setMultiTouchControls(true)
                            controller.setZoom(DEFAULT_HISTORY_MAP_ZOOM)
                        }
                    },
                    update = { mapView ->
                        renderOsmHistoryMap(
                            context = context,
                            mapView = mapView,
                            devices = devices,
                            places = places,
                            viewMode = viewMode,
                            selectedStopId = selectedStop?.id,
                            playbackTsMs = playbackTsMs,
                            focusPoint = mapFocusPoint,
                            cameraState = mapCameraState,
                            onStopTapped = { stop ->
                                selectedStop = stop
                                isPlaying = false
                                playbackProgress = parseInstantMs(stop.startedAt)?.let {
                                    playbackProgressFromTimestamp(stepTimestamps, it)
                                }
                            }
                        )
                    }
                )

                // Floating Route / Points / Heatmap pill
                Surface(
                    shape = RoundedCornerShape(11.dp),
                    color = SproutSurface.copy(alpha = 0.95f),
                    border = BorderStroke(1.dp, SproutBorder),
                    shadowElevation = 3.dp,
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(10.dp)
                ) {
                    Row(modifier = Modifier.padding(3.dp)) {
                        HistoryMapViewMode.entries.forEach { vm ->
                            val selected = viewMode == vm
                            Surface(
                                shape = RoundedCornerShape(8.dp),
                                color = if (selected) SproutPrimary else Color.Transparent,
                                modifier = Modifier.clickable { viewMode = vm }
                            ) {
                                Text(
                                    text = vm.label,
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.SemiBold,
                                    color = if (selected) Color.White else MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.padding(horizontal = 9.dp, vertical = 5.dp)
                                )
                            }
                        }
                    }
                }

                if (isLoading) {
                    Surface(
                        color = Color.White.copy(alpha = 0.92f),
                        shape = RoundedCornerShape(999.dp),
                        modifier = Modifier
                            .align(Alignment.TopStart)
                            .padding(10.dp)
                    ) {
                        Text(
                            text = "Loading…",
                            style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp)
                        )
                    }
                }
            }
        }

        // Playback Bar
        playbackBounds?.let { (minTs, maxTs) ->
            val maxIndex = (stepTimestamps.size - 1).coerceAtLeast(1)
            val currentProgress = (playbackProgress ?: 0.0).coerceIn(0.0, maxIndex.toDouble())
            val currentTs = (playbackTsMs ?: minTs).coerceIn(minTs, maxTs)
            val (prevIndex, nextIndex) = getAdjacentPlaybackIndices(currentProgress, maxIndex)
            SproutSectionCard(
                contentPadding = PaddingValues(12.dp),
                modifier = Modifier.padding(bottom = 12.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    OutlinedButton(
                        onClick = {
                            prevIndex?.let {
                                isPlaying = false
                                mapFocusPoint = null
                                playbackProgress = it.toDouble()
                            }
                        },
                        enabled = prevIndex != null,
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                        modifier = Modifier.height(32.dp)
                    ) {
                        Text("‹", fontWeight = FontWeight.Bold)
                    }
                    FilledTonalButton(
                        onClick = {
                            mapFocusPoint = null
                            if (!isPlaying && (playbackProgress == null || playbackProgress!! >= maxIndex.toDouble())) {
                                playbackProgress = 0.0
                            }
                            isPlaying = !isPlaying
                        },
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                        modifier = Modifier.height(32.dp)
                    ) {
                        Text(if (isPlaying) "Pause" else "Play")
                    }
                    OutlinedButton(
                        onClick = {
                            nextIndex?.let {
                                isPlaying = false
                                mapFocusPoint = null
                                playbackProgress = it.toDouble()
                            }
                        },
                        enabled = nextIndex != null,
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                        modifier = Modifier.height(32.dp)
                    ) {
                        Text("›", fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(
                        onClick = {
                            playbackSpeed = when (playbackSpeed) {
                                0.5 -> 1.0
                                1.0 -> 2.0
                                2.0 -> 5.0
                                5.0 -> 10.0
                                else -> 0.5
                            }
                        },
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                        modifier = Modifier.height(32.dp)
                    ) {
                        Text(if (playbackSpeed == 0.5) "0.5x" else "${playbackSpeed.toInt()}x")
                    }
                    Spacer(modifier = Modifier.weight(1f))
                    Text(
                        text = formatShortTime(currentTs),
                        style = MaterialTheme.typography.labelMedium,
                        color = SproutPrimary
                    )
                }
                Slider(
                    value = (currentProgress / maxIndex.toDouble()).toFloat().coerceIn(0f, 1f),
                    onValueChange = { frac ->
                        isPlaying = false
                        mapFocusPoint = null
                        playbackProgress = (maxIndex.toDouble() * frac.toDouble()).coerceIn(0.0, maxIndex.toDouble())
                    }
                )
            }
        }

        // Summary + Stops Timeline
        val totalDist = devices.sumOf { it.summary.totalDistanceMeters }
        val totalStops = devices.sumOf { it.summary.stopCount }
        val totalPoints = devices.sumOf { it.summary.pointCount }

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            MetricBox(
                label = "Distance (${if (distanceUnit == DistanceUnit.KM) "km/mi" else "mi/km"})",
                value = formatDistance(totalDist, distanceUnit),
                modifier = Modifier.weight(1f),
                onClick = {
                    val next = if (distanceUnit == DistanceUnit.KM) DistanceUnit.MI else DistanceUnit.KM
                    distanceUnit = next
                    context.getSharedPreferences(UI_PREFS_NAME, Context.MODE_PRIVATE)
                        .edit()
                        .putString(KEY_DISTANCE_UNIT, next.prefValue)
                        .apply()
                }
            )
            MetricBox(label = "Stops", value = totalStops.toString(), modifier = Modifier.weight(1f))
            MetricBox(label = "Points", value = totalPoints.toString(), modifier = Modifier.weight(1f))
        }

        val hasMultiplePeople = remember(devices) {
            devices.mapNotNull { it.personName?.takeIf { n -> n.isNotBlank() } }.distinct().size > 1
        }
        val allStops = remember(devices, hasMultiplePeople) {
            devices.flatMap { dev ->
                val label = if (hasMultiplePeople && !dev.personName.isNullOrBlank()) {
                    "${dev.personName} · ${dev.deviceName}"
                } else {
                    dev.deviceName
                }
                dev.stops.map { it to label }
            }.sortedByDescending { parseInstantMs(it.first.startedAt) ?: 0L }
        }

        SproutSectionCard(contentPadding = PaddingValues(14.dp)) {
            Text(
                text = "Stops & Check-ins",
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(bottom = 8.dp)
            )
            if (allStops.isEmpty()) {
                Text(
                    text = if (totalPoints > 0) {
                        "Location points recorded, but no stops longer than 10 minutes or check-ins in this range."
                    } else {
                        "No location history recorded in this range."
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    allStops.forEach { (stop, devName) ->
                        val isSelected = selectedStop?.id == stop.id
                        Surface(
                            shape = RoundedCornerShape(12.dp),
                            color = if (isSelected) SproutPrimaryContainer else SproutSurfaceSubtle,
                            border = BorderStroke(1.dp, if (isSelected) SproutPrimary else SproutBorder),
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    selectedStop = stop
                                    isPlaying = false
                                    playbackProgress = parseInstantMs(stop.startedAt)?.let {
                                        playbackProgressFromTimestamp(stepTimestamps, it)
                                    }
                                    mapFocusPoint = GeoPoint(stop.latitude, stop.longitude)
                                }
                        ) {
                            Column(modifier = Modifier.padding(10.dp)) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Text(
                                        text = stop.placeName ?: "Stop",
                                        style = MaterialTheme.typography.titleSmall,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                        modifier = Modifier.weight(1f)
                                    )
                                    Text(
                                        text = "${max(1, stop.durationSeconds / 60)}m",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = SproutPrimary
                                    )
                                }
                                Text(
                                    text = "$devName · ${formatShortDateTime(stop.startedAt)}",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                                stop.checkInNotes.firstOrNull()?.let { note ->
                                    Text(
                                        text = "“$note”",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = Color(0xFF92400E),
                                        modifier = Modifier.padding(top = 2.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
        }
    }

    if (showFiltersSheet) {
        val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        ModalBottomSheet(
            onDismissRequest = { showFiltersSheet = false },
            sheetState = sheetState,
            containerColor = SproutSurface
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 8.dp)
                    .padding(bottom = 24.dp)
            ) {
                Text(
                    text = "Filter Location History",
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.padding(bottom = 12.dp)
                )

                if (devices.size > 1 || selectedDeviceId != null) {
                    Text(
                        text = "Device",
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(bottom = 6.dp)
                    )
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                        modifier = Modifier.padding(bottom = 14.dp)
                    ) {
                        val hasMultiplePeople = devices.mapNotNull { it.personName?.takeIf { n -> n.isNotBlank() } }.distinct().size > 1
                        FilterChip(
                            selected = selectedDeviceId == null,
                            onClick = { selectedDeviceId = null },
                            label = { Text(if (hasMultiplePeople) "All family devices" else "All my devices") }
                        )
                        devices.forEach { dev ->
                            val chipLabel = if (hasMultiplePeople && !dev.personName.isNullOrBlank()) {
                                "${dev.personName} · ${dev.deviceName}"
                            } else {
                                dev.deviceName
                            }
                            FilterChip(
                                selected = selectedDeviceId == dev.deviceId,
                                onClick = { selectedDeviceId = if (selectedDeviceId == dev.deviceId) null else dev.deviceId },
                                label = { Text(chipLabel) }
                            )
                        }
                    }
                }

                Text(
                    text = "Fix precision",
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(bottom = 6.dp)
                )
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                    modifier = Modifier.padding(bottom = 18.dp)
                ) {
                    HistoryPrecisionOption.entries.forEach { opt ->
                        FilterChip(
                            selected = precisionOption == opt,
                            onClick = { precisionOption = opt },
                            label = { Text(opt.label) }
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End
                ) {
                    if (activeFilterCount > 0) {
                        TextButton(onClick = {
                            selectedDeviceId = null
                            precisionOption = HistoryPrecisionOption.PRECISE
                        }) { Text("Reset") }
                        Spacer(modifier = Modifier.width(8.dp))
                    }
                    Button(
                        onClick = { showFiltersSheet = false },
                        shape = RoundedCornerShape(10.dp)
                    ) { Text("Done") }
                }
            }
        }
    }

    if (showDatePicker) {
        val pickerState = rememberDateRangePickerState()
        DatePickerDialog(
            onDismissRequest = { showDatePicker = false },
            confirmButton = {
                TextButton(
                    onClick = {
                        customStartMs = pickerState.selectedStartDateMillis
                        customEndMs = pickerState.selectedEndDateMillis ?: pickerState.selectedStartDateMillis
                        rangePreset = HistoryRangePreset.CUSTOM
                        showDatePicker = false
                    }
                ) { Text("Apply") }
            },
            dismissButton = {
                TextButton(onClick = { showDatePicker = false }) { Text("Cancel") }
            }
        ) {
            DateRangePicker(state = pickerState)
        }
    }
}

@Composable
private fun MetricBox(
    label: String,
    value: String,
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null
) {
    val cardModifier = if (onClick != null) modifier.clickable { onClick() } else modifier
    SproutSectionCard(modifier = cardModifier, contentPadding = PaddingValues(10.dp)) {
        Text(text = label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(modifier = Modifier.height(2.dp))
        Text(text = value, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, color = SproutPrimary)
    }
}

private fun createCirclePinDrawable(
    context: Context,
    label: String?,
    fillColor: Int,
    sizeDp: Int = 26
): BitmapDrawable {
    val density = context.resources.displayMetrics.density
    val sizePx = (sizeDp * density).roundToInt().coerceAtLeast(16)
    val bitmap = Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.ARGB_8888)
    val canvas = Canvas(bitmap)
    val cx = sizePx / 2f
    val cy = sizePx / 2f
    val r = (sizePx / 2f) - (2f * density)

    val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = fillColor }
    val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = AndroidColor.WHITE
        style = Paint.Style.STROKE
        strokeWidth = 2.2f * density
    }
    canvas.drawCircle(cx, cy, r, fillPaint)
    canvas.drawCircle(cx, cy, r, borderPaint)

    if (!label.isNullOrEmpty()) {
        val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = AndroidColor.WHITE
            textAlign = Paint.Align.CENTER
            textSize = 11f * density
            typeface = Typeface.DEFAULT_BOLD
        }
        val textY = cy - (textPaint.descent() + textPaint.ascent()) / 2f
        canvas.drawText(label, cx, textY, textPaint)
    }
    return BitmapDrawable(context.resources, bitmap)
}

private class OsmFamilyMapCameraState {
    var lastPinKeys: List<String>? = null
    var lastFocusPoint: GeoPoint? = null
}

private fun renderOsmFamilyLiveMap(
    context: Context,
    mapView: MapView,
    pins: List<Pair<FamilyMemberLiveLocationDto, FamilyMemberLocationDeviceDto>>,
    places: List<SavedPlaceDto>,
    selectedUserId: String?,
    focusPoint: GeoPoint?,
    cameraState: OsmFamilyMapCameraState,
    onMemberTapped: (FamilyMemberLiveLocationDto, FamilyMemberLocationDeviceDto) -> Unit
) {
    mapView.overlays.clear()

    for (place in places) {
        val center = GeoPoint(place.latitude, place.longitude)
        val circle = Polygon(mapView).apply {
            points = Polygon.pointsAsCircle(center, place.radiusMeters)
            fillPaint.color = AndroidColor.argb(28, 20, 184, 166)
            outlinePaint.color = AndroidColor.rgb(15, 118, 110)
            outlinePaint.strokeWidth = 3f
            title = place.name
        }
        mapView.overlays.add(circle)
    }

    val palette = listOf(
        AndroidColor.rgb(15, 118, 110),
        AndroidColor.rgb(79, 70, 229),
        AndroidColor.rgb(217, 119, 6),
        AndroidColor.rgb(225, 29, 72),
        AndroidColor.rgb(5, 150, 105),
        AndroidColor.rgb(124, 58, 237)
    )

    val points = mutableListOf<GeoPoint>()
    pins.forEachIndexed { idx, (member, dev) ->
        val gp = GeoPoint(dev.latitude, dev.longitude)
        points.add(gp)
        val color = palette[idx % palette.size]
        val initial = member.name.trim().firstOrNull()?.uppercaseChar()?.toString() ?: "?"
        val isSelected = selectedUserId == member.userId
        val marker = Marker(mapView).apply {
            position = gp
            setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER)
            icon = createCirclePinDrawable(context, initial, color, sizeDp = if (isSelected) 34 else 28)
            title = if (member.isSelf) "${member.name} (You)" else member.name
            snippet = listOfNotNull(
                dev.placeName,
                dev.deviceName,
                formatShortDateTime(dev.updatedAt)
            ).joinToString(" · ")
            setOnMarkerClickListener { m, _ ->
                m.showInfoWindow()
                onMemberTapped(member, dev)
                true
            }
        }
        mapView.overlays.add(marker)
    }

    if (focusPoint != null && focusPoint != cameraState.lastFocusPoint) {
        cameraState.lastFocusPoint = focusPoint
        mapView.controller.animateTo(focusPoint, 16.0, 350L)
    } else {
        val pinKeys = pins.map { "${it.first.userId}:${it.second.deviceId}" }
        if (pinKeys != cameraState.lastPinKeys && points.isNotEmpty()) {
            cameraState.lastPinKeys = pinKeys
            when (val plan = computeInitialHistoryCameraPlan(points.map { it.latitude to it.longitude })) {
                is InitialMapCameraPlan.CenterAt -> {
                    mapView.controller.setZoom(plan.zoom)
                    mapView.controller.setCenter(GeoPoint(plan.latitude, plan.longitude))
                }
                is InitialMapCameraPlan.FitBounds -> {
                    val box = BoundingBox.fromGeoPoints(points)
                    mapView.post {
                        runCatching {
                            mapView.zoomToBoundingBox(box, false, 80, plan.maxZoom, null)
                        }
                    }
                }
                null -> Unit
            }
        }
    }
    mapView.invalidate()
}

private class OsmMapCameraState {
    var lastFittedDevices: List<DeviceLocationHistoryDto>? = null
    var lastFocusPoint: GeoPoint? = null
    var lastPannedPlaybackTs: Long? = null
}

private fun renderOsmHistoryMap(
    context: Context,
    mapView: MapView,
    devices: List<DeviceLocationHistoryDto>,
    places: List<SavedPlaceDto>,
    viewMode: HistoryMapViewMode,
    selectedStopId: String?,
    playbackTsMs: Long?,
    focusPoint: GeoPoint?,
    cameraState: OsmMapCameraState,
    onStopTapped: (LocationHistoryStopDto) -> Unit
) {
    mapView.overlays.clear()
    val allPoints = mutableListOf<GeoPoint>()

    // Saved places circles
    for (place in places) {
        val center = GeoPoint(place.latitude, place.longitude)
        val circle = Polygon(mapView).apply {
            points = Polygon.pointsAsCircle(center, place.radiusMeters)
            fillPaint.color = AndroidColor.argb(28, 20, 184, 166)
            outlinePaint.color = AndroidColor.rgb(15, 118, 110)
            outlinePaint.strokeWidth = 3f
            title = place.name
        }
        mapView.overlays.add(circle)
    }

    val heatPoints = mutableListOf<GeoPoint>()

    var exactPlaybackPoint: GeoPoint? = null
    var fallbackPlaybackPoint: GeoPoint? = null

    devices.forEachIndexed { idx, dev ->
        val color = if (idx % 2 == 0) AndroidColor.rgb(15, 118, 110) else AndroidColor.rgb(79, 70, 229)
        val pts = dev.points
        pts.forEach { p ->
            val gp = GeoPoint(p.latitude, p.longitude)
            allPoints.add(gp)
            heatPoints.add(gp)
        }

        if (viewMode == HistoryMapViewMode.ROUTE && pts.isNotEmpty()) {
            val line = Polyline(mapView).apply {
                setPoints(pts.map { GeoPoint(it.latitude, it.longitude) })
                outlinePaint.color = color
                outlinePaint.strokeWidth = 8f
            }
            mapView.overlays.add(line)

            dev.stops.forEachIndexed { stopIdx, stop ->
                val pinColor = if (stop.hasCheckIn) AndroidColor.rgb(217, 119, 6) else color
                val pinLabel = if (stop.hasCheckIn) "★" else "${stopIdx + 1}"
                val isSelected = selectedStopId == stop.id
                val marker = Marker(mapView).apply {
                    position = GeoPoint(stop.latitude, stop.longitude)
                    icon = createCirclePinDrawable(context, pinLabel, pinColor, if (isSelected) 30 else 26)
                    title = stop.placeName ?: "Stop ${stopIdx + 1}"
                    snippet = "${max(1, stop.durationSeconds / 60)}m · ${formatShortDateTime(stop.startedAt)}"
                    setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER)
                    setOnMarkerClickListener { m, _ ->
                        m.showInfoWindow()
                        onStopTapped(stop)
                        true
                    }
                }
                mapView.overlays.add(marker)
            }
        } else if (viewMode == HistoryMapViewMode.POINTS) {
            pts.forEach { p ->
                val dotColor = if (p.source == "check_in") AndroidColor.rgb(217, 119, 6) else color
                val marker = Marker(mapView).apply {
                    position = GeoPoint(p.latitude, p.longitude)
                    icon = createCirclePinDrawable(context, null, dotColor, 14)
                    title = if (p.precision == "approximate") "Approximate (±${p.accuracyMeters?.roundToInt() ?: 0}m)" else "Precise GPS"
                    snippet = formatShortDateTime(p.timestamp)
                    setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER)
                }
                mapView.overlays.add(marker)
            }
        }

        if (playbackTsMs != null && pts.isNotEmpty()) {
            interpolateAndroidPoint(pts, playbackTsMs)?.let { gp ->
                if (exactPlaybackPoint == null && pts.any { parseInstantMs(it.timestamp) == playbackTsMs }) {
                    exactPlaybackPoint = gp
                }
                if (fallbackPlaybackPoint == null) {
                    fallbackPlaybackPoint = gp
                }
                val pbMarker = Marker(mapView).apply {
                    position = gp
                    icon = createCirclePinDrawable(context, "●", AndroidColor.rgb(225, 29, 72), 22)
                    title = dev.deviceName
                    setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER)
                }
                mapView.overlays.add(pbMarker)
            }
        }
    }

    if (viewMode == HistoryMapViewMode.HEATMAP && heatPoints.isNotEmpty()) {
        mapView.overlays.add(OsmHeatmapOverlay(heatPoints))
    }

    if (devices !== cameraState.lastFittedDevices && allPoints.isNotEmpty()) {
        cameraState.lastFittedDevices = devices
        val plan = computeInitialHistoryCameraPlan(allPoints.map { it.latitude to it.longitude })
        if (plan != null) {
            mapView.post {
                runCatching {
                    when (plan) {
                        is InitialMapCameraPlan.CenterAt -> {
                            mapView.controller.setZoom(plan.zoom)
                            mapView.controller.setCenter(GeoPoint(plan.latitude, plan.longitude))
                        }
                        is InitialMapCameraPlan.FitBounds -> {
                            val box = BoundingBox.fromGeoPoints(allPoints)
                            mapView.zoomToBoundingBox(box, false, 64, plan.maxZoom, null)
                            if (mapView.zoomLevelDouble > plan.maxZoom) {
                                mapView.controller.setZoom(plan.maxZoom)
                            }
                        }
                    }
                }
            }
        }
        }
    }

    if (focusPoint != null && focusPoint != cameraState.lastFocusPoint) {
        cameraState.lastFocusPoint = focusPoint
        mapView.controller.animateTo(focusPoint)
    } else if (focusPoint == null) {
        cameraState.lastFocusPoint = null
    }

    if (playbackTsMs == null) {
        cameraState.lastPannedPlaybackTs = null
    } else if (playbackTsMs != cameraState.lastPannedPlaybackTs) {
        val targetPlaybackPoint = exactPlaybackPoint ?: fallbackPlaybackPoint
        if (targetPlaybackPoint != null) {
            cameraState.lastPannedPlaybackTs = playbackTsMs
            mapView.controller.animateTo(targetPlaybackPoint)
        }
    }
    mapView.invalidate()
}

private class OsmHeatmapOverlay(private val geoPoints: List<GeoPoint>) : Overlay() {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val reusablePt = android.graphics.Point()

    override fun draw(canvas: Canvas, mapView: MapView, shadow: Boolean) {
        if (shadow) return
        val proj = mapView.projection
        val radius = 56f
        for (gp in geoPoints) {
            proj.toPixels(gp, reusablePt)
            val x = reusablePt.x.toFloat()
            val y = reusablePt.y.toFloat()
            paint.shader = RadialGradient(
                x,
                y,
                radius,
                intArrayOf(
                    AndroidColor.argb(110, 15, 118, 110),
                    AndroidColor.argb(55, 20, 184, 166),
                    AndroidColor.argb(0, 245, 158, 11)
                ),
                floatArrayOf(0f, 0.55f, 1f),
                Shader.TileMode.CLAMP
            )
            canvas.drawCircle(x, y, radius, paint)
        }
    }
}

private fun interpolateAndroidPoint(pts: List<LocationHistoryPointDto>, targetMs: Long): GeoPoint? {
    if (pts.isEmpty()) return null
    val times = pts.map { parseInstantMs(it.timestamp) ?: 0L }
    if (targetMs <= times.first()) return GeoPoint(pts.first().latitude, pts.first().longitude)
    if (targetMs >= times.last()) return GeoPoint(pts.last().latitude, pts.last().longitude)
    for (i in 1 until pts.size) {
        if (times[i] >= targetMs) {
            val span = (times[i] - times[i - 1]).coerceAtLeast(1L)
            val ratio = (targetMs - times[i - 1]).toDouble() / span.toDouble()
            val lat = pts[i - 1].latitude + (pts[i].latitude - pts[i - 1].latitude) * ratio
            val lon = pts[i - 1].longitude + (pts[i].longitude - pts[i - 1].longitude) * ratio
            return GeoPoint(lat, lon)
        }
    }
    return GeoPoint(pts.last().latitude, pts.last().longitude)
}

private fun parseInstantMs(iso: String): Long? =
    runCatching { Instant.parse(iso).toEpochMilli() }.getOrNull()

private fun formatShortTime(ms: Long): String {
    val dt = Instant.ofEpochMilli(ms).atZone(ZoneId.systemDefault())
    return dt.format(DateTimeFormatter.ofPattern("MMM d, HH:mm"))
}

private fun formatShortDateTime(iso: String): String {
    val ms = parseInstantMs(iso) ?: return iso
    return formatShortTime(ms)
}
