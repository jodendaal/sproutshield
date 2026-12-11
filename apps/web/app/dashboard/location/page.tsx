"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import {
  ArrowLeft,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Clock,
  Edit2,
  ExternalLink,
  History,
  MapPin,
  Maximize2,
  Monitor,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Smartphone,
  Trash2,
  X,
} from "lucide-react";
import { api, DeviceLocationHistory, Family, FamilyPlace, GeocodeResult, LocationHistoryPoint, LocationHistoryStop, LocationSharingMode } from "@/lib/api";
import { formatPlatform, formatRelative } from "@/lib/format";
import {
  getDeviceColor,
  HistoryViewMode,
  interpolateDeviceAtTime,
  type DraftPlacePreview,
  type LocationInfo,
  type MapFocusTarget,
} from "@/components/LocationMap";
import LocationPlaybackBar from "@/components/LocationPlaybackBar";
import {
  advancePlaybackProgress,
  buildPlaybackStepTimestamps,
  type DistanceUnit,
  formatDistance,
  getAdjacentPlaybackIndices,
  PLAYBACK_TICK_MS,
  playbackProgressFromTimestamp,
  timestampAtPlaybackProgress,
} from "@/lib/locationPlayback";

const LocationMap = dynamic(() => import("@/components/LocationMap"), {
  ssr: false,
  loading: () => (
    <div style={{ height: "100%", display: "flex", alignItems: "center", justifyContent: "center", color: "var(--muted)" }}>
      Loading map…
    </div>
  ),
});

const PLACE_PRESETS = ["Home", "School", "Practice", "Grandparents"];
const RADIUS_PRESETS = [100, 150, 250, 500, 1000];

function haversineMeters(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = 6_371_000;
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * r * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
}

function formatRadiusLabel(meters: number): string {
  const rounded = Math.round(meters);
  if (rounded >= 1000) {
    const km = rounded / 1000;
    return `${Number.isInteger(km) ? km : km.toFixed(1)}km`;
  }
  return `${rounded}m`;
}

export default function LocationPage() {
  const [family, setFamily] = useState<Family | null>(null);
  const [locations, setLocations] = useState<LocationInfo[]>([]);
  const [places, setPlaces] = useState<FamilyPlace[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingPlace, setSavingPlace] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Workspace UI state
  const [pageMode, setPageMode] = useState<"live" | "history">("live");
  const [activeTab, setActiveTab] = useState<"devices" | "places">("devices");
  const [showDesktops, setShowDesktops] = useState(false);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string | null>(null);
  const [selectedPlaceId, setSelectedPlaceId] = useState<string | null>(null);
  const [focusPoint, setFocusPoint] = useState<MapFocusTarget | null>(null);
  const [fitAllSeq, setFitAllSeq] = useState(0);

  // History mode state
  const [historyPreset, setHistoryPreset] = useState<"today" | "yesterday" | "7d" | "30d" | "custom">("today");
  const [dayOffset, setDayOffset] = useState(0);
  const [customFrom, setCustomFrom] = useState(() => new Date().toISOString().slice(0, 10));
  const [customTo, setCustomTo] = useState(() => new Date().toISOString().slice(0, 10));
  const [historyDeviceIds, setHistoryDeviceIds] = useState<string[]>([]);
  const [precisionFilter, setPrecisionFilter] = useState<"all" | "precise" | "approximate" | "check_in">("precise");
  const [includeGeoip, setIncludeGeoip] = useState(false);
  const [historyViewMode, setHistoryViewMode] = useState<HistoryViewMode>("heatmap");
  const [historyDevices, setHistoryDevices] = useState<DeviceLocationHistory[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [retentionDays, setRetentionDays] = useState<number | null>(null);
  const [showRetentionSettings, setShowRetentionSettings] = useState(false);
  const [savingRetention, setSavingRetention] = useState(false);
  const [showSharingSettings, setShowSharingSettings] = useState(false);
  const [savingSharingMemberId, setSavingSharingMemberId] = useState<string | null>(null);
  const [selectedStopId, setSelectedStopId] = useState<string | null>(null);
  const [historyListTab, setHistoryListTab] = useState<"stops" | "points">("stops");
  const [selectedPointId, setSelectedPointId] = useState<string | null>(null);
  const [distanceUnit, setDistanceUnit] = useState<DistanceUnit>("km");

  useEffect(() => {
    try {
      const saved = localStorage.getItem("sproutshield_distance_unit");
      if (saved === "mi" || saved === "km") {
        setDistanceUnit(saved);
      }
    } catch {
      // ignore storage errors
    }
  }, []);

  function toggleDistanceUnit() {
    setDistanceUnit((prev) => {
      const next: DistanceUnit = prev === "km" ? "mi" : "km";
      try {
        localStorage.setItem("sproutshield_distance_unit", next);
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }

  // Playback state
  const [playbackProgress, setPlaybackProgress] = useState<number | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState(0.5);

  // Add / Edit Place editor state
  const [editorMode, setEditorMode] = useState<"closed" | "add" | "edit">("closed");
  const [editingPlaceId, setEditingPlaceId] = useState<string | null>(null);
  const [placeName, setPlaceName] = useState("");
  const [placeLat, setPlaceLat] = useState("");
  const [placeLon, setPlaceLon] = useState("");
  const [placeRadius, setPlaceRadius] = useState(150);
  const [notifyEnter, setNotifyEnter] = useState(true);
  const [notifyExit, setNotifyExit] = useState(true);
  const [applyToAllMobile, setApplyToAllMobile] = useState(true);
  const [selectedPlaceDeviceIds, setSelectedPlaceDeviceIds] = useState<string[]>([]);
  const [showAdvancedCoords, setShowAdvancedCoords] = useState(false);

  // Location search state
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<GeocodeResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [hasSearched, setHasSearched] = useState(false);
  const [resultsOpen, setResultsOpen] = useState(false);
  const [selectedSearchLabel, setSelectedSearchLabel] = useState("");
  const searchContainerRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError("");
    }
    try {
      let familyId = localStorage.getItem("sproutshield_family_id");
      if (!familyId) {
        const families: Family[] = await api.listFamilies();
        if (families.length > 0) {
          familyId = families[0].id;
          localStorage.setItem("sproutshield_family_id", familyId);
        }
      }
      if (!familyId) {
        if (!silent) setLoading(false);
        return;
      }
      const [fam, familyPlaces] = await Promise.all([
        api.getFamily(familyId) as Promise<Family>,
        api.listFamilyPlaces(familyId).catch(() => [] as FamilyPlace[]),
      ]);
      setFamily(fam);
      setPlaces(familyPlaces);
      setRetentionDays(fam.location_history_retention_days ?? null);

      const memberNameById = new Map(fam.members.map((m) => [m.user_id, m.name]));
      const locs: LocationInfo[] = fam.devices.map((device) => ({
        deviceId: device.id,
        name: device.name,
        personName: device.child_user_id ? memberNameById.get(device.child_user_id) || null : null,
        platform: device.platform,
        latitude: device.last_location?.latitude || 0,
        longitude: device.last_location?.longitude || 0,
        updatedAt: device.last_location?.updated_at || null,
        source: device.last_location?.source ?? null,
        precision: device.last_location?.precision ?? null,
        accuracyMeters: device.last_location?.accuracy_meters ?? null,
        locationServices: device.protection_status?.location_services ?? null,
      }));
      setLocations(locs);
    } catch (err: any) {
      if (!silent) setError(err.message);
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (pageMode !== "live") return;
    const refreshSilently = () => {
      if (document.visibilityState === "visible") {
        load(true).catch(() => {});
      }
    };
    const intervalId = setInterval(refreshSilently, 30000);
    document.addEventListener("visibilitychange", refreshSilently);
    return () => {
      clearInterval(intervalId);
      document.removeEventListener("visibilitychange", refreshSilently);
    };
  }, [load, pageMode]);

  const enrichedLocations = useMemo<LocationInfo[]>(() => {
    return locations.map((loc) => {
      const isDesktop = (loc.platform || "").toLowerCase() === "windows";
      if (isDesktop || loc.precision === "ip" || (loc.latitude === 0 && loc.longitude === 0)) {
        return { ...loc, currentPlaceName: null };
      }
      let bestName: string | null = null;
      let bestDist = Infinity;
      for (const place of places) {
        const assigned =
          place.assigned_device_ids.length > 0
            ? place.assigned_device_ids.includes(loc.deviceId)
            : place.apply_to_all_mobile || place.device_ids.includes(loc.deviceId);
        if (!assigned) continue;
        const dist = haversineMeters(loc.latitude, loc.longitude, place.latitude, place.longitude);
        if (dist <= place.radius_meters && dist < bestDist) {
          bestDist = dist;
          bestName = place.name;
        }
      }
      return { ...loc, currentPlaceName: bestName };
    });
  }, [locations, places]);

  const mobileLocations = useMemo(
    () => enrichedLocations.filter((l) => (l.platform || "").toLowerCase() !== "windows"),
    [enrichedLocations]
  );
  const desktopLocations = useMemo(
    () => enrichedLocations.filter((l) => (l.platform || "").toLowerCase() === "windows"),
    [enrichedLocations]
  );

  const visibleLocations = useMemo(() => {
    if (mobileLocations.length === 0) return enrichedLocations;
    return showDesktops ? enrichedLocations : mobileLocations;
  }, [enrichedLocations, mobileLocations, showDesktops]);

  const deviceColorMap = useMemo(() => {
    const map: Record<string, string> = {};
    (family?.devices || []).forEach((d, idx) => {
      map[d.id] = getDeviceColor(d.id, idx);
    });
    return map;
  }, [family]);

  const historyRange = useMemo(() => {
    const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), 0, 0, 0, 0);
    const endOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), 23, 59, 59, 999);
    const now = new Date();

    if (historyPreset === "custom") {
      const s = new Date(`${customFrom}T00:00:00`);
      const e = new Date(`${customTo}T23:59:59`);
      return {
        fromIso: (Number.isNaN(s.getTime()) ? startOfDay(now) : s).toISOString(),
        toIso: (Number.isNaN(e.getTime()) ? endOfDay(now) : e).toISOString(),
      };
    }

    if (historyPreset === "yesterday") {
      const target = new Date(now);
      target.setDate(now.getDate() - 1 + dayOffset);
      return { fromIso: startOfDay(target).toISOString(), toIso: endOfDay(target).toISOString() };
    }

    if (historyPreset === "7d") {
      const end = endOfDay(now);
      const start = startOfDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 6));
      return { fromIso: start.toISOString(), toIso: end.toISOString() };
    }

    if (historyPreset === "30d") {
      const end = endOfDay(now);
      const start = startOfDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 29));
      return { fromIso: start.toISOString(), toIso: end.toISOString() };
    }

    const target = new Date(now);
    target.setDate(now.getDate() + dayOffset);
    return { fromIso: startOfDay(target).toISOString(), toIso: endOfDay(target).toISOString() };
  }, [historyPreset, dayOffset, customFrom, customTo]);

  const familyId = family?.id ?? null;

  const loadHistory = useCallback(async () => {
    if (!familyId) return;
    setHistoryLoading(true);
    try {
      const res = await api.getFamilyLocationHistory(familyId, {
        from_date: historyRange.fromIso,
        to_date: historyRange.toIso,
        device_ids: historyDeviceIds.length > 0 ? historyDeviceIds : undefined,
        precision: precisionFilter,
        include_geoip: includeGeoip,
      });
      setHistoryDevices(res.devices);
      setRetentionDays(res.retention_days ?? null);
      setIsPlaying(false);
      setPlaybackProgress(null);
      setSelectedStopId(null);
      setSelectedPointId(null);
    } catch (err: any) {
      setError(err.message || "Failed to load location history");
    } finally {
      setHistoryLoading(false);
    }
  }, [familyId, historyRange, historyDeviceIds, precisionFilter, includeGeoip]);

  useEffect(() => {
    if (pageMode === "history" && familyId) {
      loadHistory();
    }
  }, [pageMode, familyId, loadHistory]);

  const playbackBounds = useMemo(() => {
    let min = Infinity;
    let max = -Infinity;
    const ticks: { timestampMs: number; label: string; isCheckIn?: boolean }[] = [];
    for (const d of historyDevices) {
      for (const p of d.points) {
        const ts = Date.parse(p.timestamp);
        if (!Number.isFinite(ts)) continue;
        if (ts < min) min = ts;
        if (ts > max) max = ts;
      }
      for (const s of d.stops) {
        ticks.push({
          timestampMs: Date.parse(s.started_at),
          label: `${d.person_name || d.device_name}: ${s.place_name || "Stop"}`,
          isCheckIn: s.has_check_in,
        });
      }
    }
    if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) {
      return null;
    }
    const collapsed = buildPlaybackStepTimestamps(historyDevices);
    const stepTimestamps = collapsed.length >= 2 ? collapsed : [min, max];
    return { minTs: min, maxTs: max, ticks, stepTimestamps };
  }, [historyDevices]);

  const playbackTs = useMemo(() => {
    if (!playbackBounds || playbackProgress == null) return null;
    return timestampAtPlaybackProgress(playbackBounds.stepTimestamps, playbackProgress);
  }, [playbackBounds, playbackProgress]);

  useEffect(() => {
    if (!isPlaying || !playbackBounds) return;
    const maxIndex = playbackBounds.stepTimestamps.length - 1;
    if (maxIndex <= 0) {
      setIsPlaying(false);
      return;
    }
    const id = window.setInterval(() => {
      setPlaybackProgress((prev) => {
        const cur = prev ?? 0;
        const { progress } = advancePlaybackProgress(cur, maxIndex, playbackSpeed);
        return progress;
      });
    }, PLAYBACK_TICK_MS);
    return () => window.clearInterval(id);
  }, [isPlaying, playbackBounds, playbackSpeed]);

  useEffect(() => {
    if (!isPlaying || !playbackBounds || playbackProgress == null) return;
    const maxIndex = playbackBounds.stepTimestamps.length - 1;
    if (playbackProgress >= maxIndex) {
      setIsPlaying(false);
    }
  }, [isPlaying, playbackBounds, playbackProgress]);

  const activePlaybackLabels = useMemo(() => {
    if (playbackTs == null) return [];
    return historyDevices
      .map((d) => {
        const interp = interpolateDeviceAtTime(d, playbackTs);
        if (!interp) return null;
        return {
          deviceId: d.device_id,
          name: d.person_name || d.device_name,
          color: deviceColorMap[d.device_id] || "#0f766e",
          place: interp.placeName,
        };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);
  }, [historyDevices, playbackTs, deviceColorMap]);

  const allTimelineStops = useMemo(() => {
    const items: (LocationHistoryStop & { personName: string; color: string })[] = [];
    for (const d of historyDevices) {
      const personName = d.person_name || d.device_name;
      const color = deviceColorMap[d.device_id] || "#0f766e";
      for (const s of d.stops) {
        items.push({ ...s, personName, color });
      }
    }
    items.sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at));
    return items;
  }, [historyDevices, deviceColorMap]);

  const allTimelinePoints = useMemo(() => {
    const items: (LocationHistoryPoint & { personName: string; color: string; tsMs: number })[] = [];
    for (const d of historyDevices) {
      const personName = d.person_name || d.device_name;
      const color = deviceColorMap[d.device_id] || "#0f766e";
      for (const p of d.points) {
        const tsMs = Date.parse(p.timestamp);
        if (!Number.isFinite(tsMs)) continue;
        items.push({ ...p, personName, color, tsMs });
      }
    }
    items.sort((a, b) => b.tsMs - a.tsMs);
    return items;
  }, [historyDevices, deviceColorMap]);

  const historySummaryTotals = useMemo(() => {
    let dist = 0;
    let stops = 0;
    let points = 0;
    for (const d of historyDevices) {
      dist += d.summary.total_distance_meters;
      stops += d.summary.stop_count;
      points += d.summary.point_count;
    }
    return { dist, stops, points };
  }, [historyDevices]);

  async function handleSaveRetention(nextDays: number | null) {
    if (!family) return;
    setSavingRetention(true);
    setError("");
    setNotice("");
    try {
      const res = await api.updateFamilyLocationSettings(family.id, nextDays);
      setRetentionDays(res.retention_days);
      setNotice(
        res.retention_days === 0
          ? "Location history turned off (latest location will still update)."
          : res.retention_days === null
          ? "Location history retention set to Indefinite."
          : `Location history retention set to ${res.retention_days} days.`
      );
      await loadHistory();
    } catch (err: any) {
      setError(err.message || "Failed to update retention");
    } finally {
      setSavingRetention(false);
    }
  }

  async function handleClearHistory() {
    if (!family) return;
    if (!confirm("Clear saved location history? Each device's latest position will still be preserved.")) return;
    setSavingRetention(true);
    setError("");
    setNotice("");
    try {
      const res = await api.clearFamilyLocationHistory(family.id);
      setNotice(`Cleared ${res.deleted} historical location point(s).`);
      await loadHistory();
    } catch (err: any) {
      setError(err.message || "Failed to clear history");
    } finally {
      setSavingRetention(false);
    }
  }

  const draftPlace = useMemo<DraftPlacePreview | null>(() => {
    if (editorMode === "closed") return null;
    if (placeLat.trim() === "" || placeLon.trim() === "") return null;
    const lat = parseFloat(placeLat);
    const lon = parseFloat(placeLon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) {
      return null;
    }
    return {
      latitude: lat,
      longitude: lon,
      radiusMeters: Math.min(5000, Math.max(100, placeRadius || 150)),
      name: placeName.trim() || undefined,
    };
  }, [editorMode, placeLat, placeLon, placeRadius, placeName]);

  const runLocationSearch = useCallback(async (queryText: string) => {
    const trimmed = queryText.trim();
    abortRef.current?.abort();
    if (trimmed.length < 2) {
      setSearchResults([]);
      setHasSearched(false);
      setSearchError("");
      setSearching(false);
      return;
    }

    const controller = new AbortController();
    abortRef.current = controller;
    setSearching(true);
    setSearchError("");

    try {
      const res = await api.searchLocations(trimmed, 5, controller.signal);
      if (controller.signal.aborted) return;
      setSearchResults(res.items);
      setHasSearched(true);
      setResultsOpen(true);
    } catch (err: any) {
      if (err?.name === "AbortError" || controller.signal.aborted) return;
      setSearchError(err?.message || "Location search failed");
      setSearchResults([]);
      setHasSearched(true);
      setResultsOpen(true);
    } finally {
      if (!controller.signal.aborted) {
        setSearching(false);
      }
    }
  }, []);

  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (trimmed.length < 3) {
      if (trimmed.length === 0) {
        abortRef.current?.abort();
        setSearchResults([]);
        setHasSearched(false);
        setSearchError("");
        setResultsOpen(false);
        setSearching(false);
      }
      return;
    }

    const timer = window.setTimeout(() => {
      runLocationSearch(trimmed);
    }, 450);

    return () => {
      window.clearTimeout(timer);
    };
  }, [searchQuery, runLocationSearch]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    function handleOutsideClick(e: MouseEvent) {
      if (searchContainerRef.current && !searchContainerRef.current.contains(e.target as Node)) {
        setResultsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
    };
  }, []);

  function clearSearch() {
    abortRef.current?.abort();
    setSearchQuery("");
    setSearchResults([]);
    setHasSearched(false);
    setSearchError("");
    setResultsOpen(false);
    setSearching(false);
    setSelectedSearchLabel("");
  }

  function openAddEditor() {
    setError("");
    setNotice("");
    setActiveTab("places");
    setEditorMode("add");
    setEditingPlaceId(null);
    setSelectedPlaceId(null);
    setPlaceName("");
    setPlaceLat("");
    setPlaceLon("");
    setPlaceRadius(150);
    setNotifyEnter(true);
    setNotifyExit(true);
    setApplyToAllMobile(true);
    setSelectedPlaceDeviceIds([]);
    setShowAdvancedCoords(false);
    clearSearch();
  }

  function openEditEditor(place: FamilyPlace) {
    setError("");
    setNotice("");
    setActiveTab("places");
    setEditorMode("edit");
    setEditingPlaceId(place.id);
    setSelectedPlaceId(place.id);
    setPlaceName(place.name);
    setPlaceLat(place.latitude.toFixed(5));
    setPlaceLon(place.longitude.toFixed(5));
    setPlaceRadius(Math.round(place.radius_meters));
    setNotifyEnter(place.notify_on_enter);
    setNotifyExit(place.notify_on_exit);
    setApplyToAllMobile(place.apply_to_all_mobile);
    setSelectedPlaceDeviceIds(place.device_ids || []);
    setShowAdvancedCoords(false);
    clearSearch();
    setFocusPoint((prev) => ({
      latitude: place.latitude,
      longitude: place.longitude,
      zoom: 16,
      seq: (prev?.seq ?? 0) + 1,
    }));
  }

  function closeEditor() {
    setEditorMode("closed");
    setEditingPlaceId(null);
    clearSearch();
  }

  function handleSelectSearchResult(item: GeocodeResult) {
    setPlaceLat(item.latitude.toFixed(5));
    setPlaceLon(item.longitude.toFixed(5));
    if (!placeName.trim()) {
      setPlaceName(item.name);
    }
    setSelectedSearchLabel(item.display_name);
    setResultsOpen(false);
    setSearchError("");
    setFocusPoint((prev) => ({
      latitude: item.latitude,
      longitude: item.longitude,
      zoom: 16,
      seq: (prev?.seq ?? 0) + 1,
    }));
  }

  async function handleSavePlace(e: React.FormEvent) {
    e.preventDefault();
    if (!family) return;
    const cleanName = placeName.trim();
    const lat = parseFloat(placeLat);
    const lon = parseFloat(placeLon);
    if (!cleanName || Number.isNaN(lat) || Number.isNaN(lon)) {
      setError("Search for an address or click on the map to choose a location, and enter a place name.");
      return;
    }
    if (!applyToAllMobile && selectedPlaceDeviceIds.length === 0) {
      setError("Select at least one device, or switch 'Applies to' back to All mobile devices.");
      return;
    }

    const payload = {
      name: cleanName,
      latitude: lat,
      longitude: lon,
      radius_meters: Math.min(5000, Math.max(100, placeRadius || 150)),
      notify_on_enter: notifyEnter,
      notify_on_exit: notifyExit,
      apply_to_all_mobile: applyToAllMobile,
      device_ids: applyToAllMobile ? [] : selectedPlaceDeviceIds,
    };

    setSavingPlace(true);
    setError("");
    setNotice("");
    try {
      if (editorMode === "edit" && editingPlaceId) {
        const updated = await api.updateFamilyPlace(family.id, editingPlaceId, payload);
        setPlaces((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
        setNotice(`Updated "${updated.name}".`);
      } else {
        const created = await api.createFamilyPlace(family.id, payload);
        setPlaces((prev) => [...prev, created]);
        setNotice(`Added "${created.name}" for ${created.apply_to_all_mobile ? "all mobile devices" : `${created.assigned_device_ids.length} device(s)`}.`);
      }
      closeEditor();
    } catch (err: any) {
      setError(err.message || "Failed to save place");
    } finally {
      setSavingPlace(false);
    }
  }

  async function handleDeletePlace(place: FamilyPlace) {
    if (!family) return;
    if (!confirm(`Remove "${place.name}"? Arrival and departure alerts for this place will stop.`)) {
      return;
    }
    setSavingPlace(true);
    setError("");
    setNotice("");
    try {
      await api.deleteFamilyPlace(family.id, place.id);
      setPlaces((prev) => prev.filter((p) => p.id !== place.id));
      if (selectedPlaceId === place.id) setSelectedPlaceId(null);
      setNotice(`Removed "${place.name}".`);
    } catch (err: any) {
      setError(err.message || "Failed to delete place");
    } finally {
      setSavingPlace(false);
    }
  }

  function formatPlaceAssignment(place: FamilyPlace): string {
    if (place.apply_to_all_mobile) {
      return "All mobile devices";
    }
    const count = place.assigned_device_ids.length;
    if (count === 0) return "No devices selected";
    const labels = place.assigned_device_ids
      .map((id) => {
        const loc = enrichedLocations.find((l) => l.deviceId === id);
        return loc ? loc.personName || loc.name : null;
      })
      .filter(Boolean) as string[];
    if (labels.length === 0) return `${count} device${count === 1 ? "" : "s"}`;
    if (labels.length <= 2) return labels.join(", ");
    return `${labels.slice(0, 2).join(", ")} +${labels.length - 2}`;
  }

  const firstMobileWithCoords = useMemo(
    () =>
      enrichedLocations.find(
        (l) => (l.platform || "").toLowerCase() !== "windows" && (l.latitude !== 0 || l.longitude !== 0)
      ) || enrichedLocations.find((l) => l.latitude !== 0 || l.longitude !== 0) || null,
    [enrichedLocations]
  );

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  const mapPlaces = editorMode === "edit" && editingPlaceId
    ? places.filter((p) => p.id !== editingPlaceId)
    : places;

  return (
    <div className="container">
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        <div>
          <h1 style={{ margin: 0 }}>Location &amp; Saved Places</h1>
          <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
            See where family devices are and configure shared arrival/departure geofences.
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
          <div
            role="tablist"
            aria-label="Location view mode"
            style={{
              display: "inline-flex",
              background: "var(--bg)",
              border: "1px solid var(--border)",
              borderRadius: "0.55rem",
              padding: "0.18rem",
            }}
          >
            <button
              type="button"
              role="tab"
              aria-selected={pageMode === "live"}
              onClick={() => {
                setPageMode("live");
                setIsPlaying(false);
                setPlaybackProgress(null);
              }}
              style={{
                padding: "0.35rem 0.75rem",
                fontSize: "0.84rem",
                borderRadius: "0.42rem",
                background: pageMode === "live" ? "var(--primary)" : "transparent",
                color: pageMode === "live" ? "#ffffff" : "var(--muted)",
              }}
            >
              <MapPin size={14} />
              Live
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={pageMode === "history"}
              onClick={() => {
                setPageMode("history");
                setEditorMode("closed");
              }}
              style={{
                padding: "0.35rem 0.75rem",
                fontSize: "0.84rem",
                borderRadius: "0.42rem",
                background: pageMode === "history" ? "var(--primary)" : "transparent",
                color: pageMode === "history" ? "#ffffff" : "var(--muted)",
              }}
            >
              <History size={14} />
              History
            </button>
          </div>
          <button
            type="button"
            className="secondary"
            onClick={() => (pageMode === "history" ? loadHistory() : load())}
            style={{ padding: "0.45rem 0.8rem" }}
          >
            <RefreshCw size={15} />
            Refresh
          </button>
          {family && family.members.length > 0 && (
            <button
              type="button"
              className={showSharingSettings ? "" : "secondary"}
              onClick={() => setShowSharingSettings((v) => !v)}
              style={{ padding: "0.45rem 0.8rem" }}
            >
              <Settings size={15} />
              App Sharing
            </button>
          )}
          {pageMode === "live" && family && family.devices.length > 0 && editorMode === "closed" && (
            <button type="button" onClick={openAddEditor} style={{ padding: "0.45rem 0.85rem" }}>
              <Plus size={15} />
              Add Place
            </button>
          )}
        </div>
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}
      {notice && <div className="success" style={{ marginBottom: "1rem" }}>{notice}</div>}

      {showSharingSettings && family && (
        <div className="card" style={{ marginBottom: "0.85rem", padding: "0.85rem 1rem" }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", marginBottom: "0.5rem" }}>
            <div>
              <strong style={{ fontSize: "0.92rem" }}>Family app location sharing (opt-in)</strong>
              <p style={{ margin: "0.15rem 0 0", fontSize: "0.8rem", color: "var(--muted)" }}>
                Choose who is visible on the Windows and Android app Family map. Off by default.
              </p>
            </div>
            <button
              type="button"
              className="secondary"
              onClick={() => setShowSharingSettings(false)}
              style={{ padding: "0.25rem 0.55rem", fontSize: "0.78rem" }}
            >
              Close
            </button>
          </div>
          <div style={{ display: "grid", gap: "0.45rem", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))" }}>
            {family.members.map((m) => (
              <div
                key={m.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "0.5rem",
                  padding: "0.45rem 0.6rem",
                  border: "1px solid var(--border)",
                  borderRadius: "0.5rem",
                }}
              >
                <span style={{ fontSize: "0.84rem", fontWeight: 600 }}>{m.name}</span>
                <select
                  aria-label={`App location sharing for ${m.name}`}
                  disabled={savingSharingMemberId === m.id}
                  value={m.location_sharing_mode || "off"}
                  onChange={async (e) => {
                    const mode = e.target.value as LocationSharingMode;
                    setSavingSharingMemberId(m.id);
                    setError("");
                    try {
                      await api.updateMemberLocationSharing(family.id, m.id, mode);
                      await load();
                    } catch (err: any) {
                      setError(err.message);
                    } finally {
                      setSavingSharingMemberId(null);
                    }
                  }}
                  style={{ padding: "0.22rem 0.45rem", fontSize: "0.78rem", width: "auto" }}
                >
                  <option value="off">Off</option>
                  <option value="live_only">Live only</option>
                  <option value="live_and_history">Live + History</option>
                </select>
              </div>
            ))}
          </div>
        </div>
      )}

      {!family || family.devices.length === 0 ? (
        <div className="card">
          <p style={{ color: "var(--muted)", margin: 0 }}>No devices paired yet. Pair a device to see its location.</p>
        </div>
      ) : (
        <>
          {pageMode === "history" && (
            <div className="card" style={{ marginBottom: "0.85rem", padding: "0.75rem 1rem" }}>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.6rem", alignItems: "center", justifyContent: "space-between" }}>
                {/* Date Range Controls */}
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", alignItems: "center" }}>
                  {(["today", "yesterday", "7d", "30d", "custom"] as const).map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      className={historyPreset === preset ? "" : "secondary"}
                      onClick={() => {
                        setHistoryPreset(preset);
                        setDayOffset(0);
                      }}
                      style={{ padding: "0.3rem 0.65rem", fontSize: "0.8rem" }}
                    >
                      {preset === "today" ? "Today" : preset === "yesterday" ? "Yesterday" : preset === "custom" ? "Custom" : preset}
                    </button>
                  ))}
                  {(historyPreset === "today" || historyPreset === "yesterday") && (
                    <div style={{ display: "inline-flex", gap: "0.2rem", marginLeft: "0.2rem" }}>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => setDayOffset((d) => d - 1)}
                        title="Previous day"
                        style={{ padding: "0.28rem 0.45rem" }}
                      >
                        <ChevronLeft size={14} />
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        disabled={historyPreset === "today" ? dayOffset >= 0 : dayOffset >= 1}
                        onClick={() => setDayOffset((d) => d + 1)}
                        title="Next day"
                        style={{ padding: "0.28rem 0.45rem" }}
                      >
                        <ChevronRight size={14} />
                      </button>
                    </div>
                  )}
                  {historyPreset === "custom" && (
                    <div style={{ display: "inline-flex", gap: "0.35rem", alignItems: "center", marginLeft: "0.25rem" }}>
                      <input
                        type="date"
                        value={customFrom}
                        onChange={(e) => setCustomFrom(e.target.value)}
                        style={{ padding: "0.25rem 0.45rem", fontSize: "0.8rem", width: "auto" }}
                      />
                      <span style={{ fontSize: "0.8rem", color: "var(--muted)" }}>to</span>
                      <input
                        type="date"
                        value={customTo}
                        onChange={(e) => setCustomTo(e.target.value)}
                        style={{ padding: "0.25rem 0.45rem", fontSize: "0.8rem", width: "auto" }}
                      />
                    </div>
                  )}
                </div>

                {/* View Mode + Precision + Settings */}
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", alignItems: "center" }}>
                  <div style={{ display: "inline-flex", border: "1px solid var(--border)", borderRadius: "0.45rem", overflow: "hidden" }}>
                    {(["route", "points", "heatmap"] as const).map((vm) => (
                      <button
                        key={vm}
                        type="button"
                        onClick={() => setHistoryViewMode(vm)}
                        style={{
                          borderRadius: 0,
                          padding: "0.28rem 0.6rem",
                          fontSize: "0.78rem",
                          background: historyViewMode === vm ? "var(--primary)" : "var(--card)",
                          color: historyViewMode === vm ? "#fff" : "var(--text)",
                        }}
                      >
                        {vm === "route" ? "Route" : vm === "points" ? "Points" : "Heatmap"}
                      </button>
                    ))}
                  </div>

                  <select
                    aria-label="Precision filter"
                    value={precisionFilter}
                    onChange={(e) => setPrecisionFilter(e.target.value as any)}
                    style={{ padding: "0.28rem 0.55rem", fontSize: "0.8rem", width: "auto" }}
                  >
                    <option value="all">All fixes</option>
                    <option value="precise">Precise GPS only</option>
                    <option value="approximate">Approximate only</option>
                    <option value="check_in">Check-ins only</option>
                  </select>

                  <label style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem", fontSize: "0.78rem", margin: 0, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={includeGeoip}
                      onChange={(e) => setIncludeGeoip(e.target.checked)}
                      style={{ width: "auto" }}
                    />
                    Include IP
                  </label>

                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setShowRetentionSettings((v) => !v)}
                    style={{ padding: "0.3rem 0.6rem", fontSize: "0.78rem" }}
                  >
                    <Settings size={13} />
                    Retention
                  </button>
                </div>
              </div>

              {/* Person / Device multi-select chips */}
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem", marginTop: "0.6rem", alignItems: "center" }}>
                <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Devices:</span>
                {family.devices.map((d) => {
                  const selected = historyDeviceIds.length === 0 || historyDeviceIds.includes(d.id);
                  const color = deviceColorMap[d.id] || "#0f766e";
                  const member = family.members.find((m) => m.user_id === d.child_user_id);
                  return (
                    <button
                      key={d.id}
                      type="button"
                      onClick={() => {
                        setHistoryDeviceIds((prev) => {
                          if (prev.length === 0) return [d.id];
                          if (prev.includes(d.id)) {
                            const next = prev.filter((id) => id !== d.id);
                            return next;
                          }
                          return [...prev, d.id];
                        });
                      }}
                      style={{
                        padding: "0.2rem 0.6rem",
                        fontSize: "0.78rem",
                        borderRadius: "999px",
                        border: `1.5px solid ${selected ? color : "var(--border)"}`,
                        background: selected ? "#f8fafc" : "transparent",
                        color: selected ? "var(--text)" : "var(--muted)",
                        opacity: selected ? 1 : 0.65,
                      }}
                    >
                      <span style={{ width: 8, height: 8, borderRadius: "50%", background: color, display: "inline-block" }} />
                      {member?.name || d.name}
                    </button>
                  );
                })}
                {historyDeviceIds.length > 0 && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setHistoryDeviceIds([])}
                    style={{ padding: "0.18rem 0.5rem", fontSize: "0.74rem" }}
                  >
                    Show all
                  </button>
                )}
              </div>

              {showRetentionSettings && (
                <div
                  style={{
                    marginTop: "0.7rem",
                    paddingTop: "0.7rem",
                    borderTop: "1px solid var(--border)",
                    display: "flex",
                    flexWrap: "wrap",
                    gap: "0.75rem",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                    <label htmlFor="retention-select" style={{ margin: 0, fontSize: "0.84rem", fontWeight: 600 }}>
                      Keep location history:
                    </label>
                    <select
                      id="retention-select"
                      disabled={savingRetention}
                      value={retentionDays === null ? "indefinite" : String(retentionDays)}
                      onChange={(e) => {
                        const val = e.target.value;
                        handleSaveRetention(val === "indefinite" ? null : Number(val));
                      }}
                      style={{ padding: "0.28rem 0.6rem", fontSize: "0.82rem", width: "auto" }}
                    >
                      <option value="indefinite">Indefinitely (default)</option>
                      <option value="365">1 year</option>
                      <option value="90">90 days</option>
                      <option value="30">30 days</option>
                      <option value="7">7 days</option>
                      <option value="0">Off (keep latest location only)</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    className="danger"
                    disabled={savingRetention}
                    onClick={handleClearHistory}
                    style={{ padding: "0.3rem 0.65rem", fontSize: "0.8rem" }}
                  >
                    <Trash2 size={13} />
                    Clear saved history
                  </button>
                </div>
              )}
            </div>
          )}

        <div className="location-workspace">
          {/* Map column */}
          <div className="card location-map-shell">
            <LocationMap
              mode={pageMode}
              locations={visibleLocations}
              places={mapPlaces}
              draftPlace={pageMode === "live" ? draftPlace : null}
              focusPoint={focusPoint}
              selectedDeviceId={selectedDeviceId}
              selectedPlaceId={selectedPlaceId}
              draftDraggable={pageMode === "live" && editorMode !== "closed"}
              fitAllSeq={fitAllSeq}
              historyDevices={historyDevices}
              historyViewMode={historyViewMode}
              selectedStopId={selectedStopId}
              playbackTimestampMs={playbackTs}
              deviceColorMap={deviceColorMap}
              onMapClick={
                pageMode === "live"
                  ? (lat, lon) => {
                      if (editorMode === "closed") {
                        openAddEditor();
                      }
                      setPlaceLat(lat.toFixed(5));
                      setPlaceLon(lon.toFixed(5));
                      setSelectedSearchLabel("");
                    }
                  : undefined
              }
              onDraftDragEnd={(lat, lon) => {
                setPlaceLat(lat.toFixed(5));
                setPlaceLon(lon.toFixed(5));
                setSelectedSearchLabel("");
              }}
              onSelectStop={(stop) => {
                setSelectedStopId(stop.id);
                setIsPlaying(false);
                if (playbackBounds) {
                  setPlaybackProgress(playbackProgressFromTimestamp(playbackBounds.stepTimestamps, Date.parse(stop.started_at)));
                }
              }}
            />

            {/* Floating map controls */}
            <div
              style={{
                position: "absolute",
                top: "0.65rem",
                right: "0.65rem",
                zIndex: 400,
                display: "flex",
                gap: "0.4rem",
                flexWrap: "wrap",
              }}
            >
              {pageMode === "live" && desktopLocations.length > 0 && mobileLocations.length > 0 && (
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowDesktops((v) => !v)}
                  style={{
                    padding: "0.3rem 0.65rem",
                    fontSize: "0.78rem",
                    boxShadow: "0 2px 6px rgba(15,23,42,0.16)",
                    background: showDesktops ? "#0f766e" : "#ffffff",
                    color: showDesktops ? "#ffffff" : "var(--text)",
                    borderColor: showDesktops ? "#0f766e" : "var(--border)",
                  }}
                >
                  <Monitor size={13} />
                  {showDesktops ? "Hide desktops" : `Show desktops (${desktopLocations.length})`}
                </button>
              )}
              <button
                type="button"
                className="secondary"
                onClick={() => setFitAllSeq((s) => s + 1)}
                style={{
                  padding: "0.3rem 0.65rem",
                  fontSize: "0.78rem",
                  boxShadow: "0 2px 6px rgba(15,23,42,0.16)",
                }}
              >
                <Maximize2 size={13} />
                Fit all
              </button>
            </div>

            {pageMode === "history" && playbackBounds && (() => {
              const maxIndex = playbackBounds.stepTimestamps.length - 1;
              const currentProgress = Math.min(maxIndex, Math.max(0, playbackProgress ?? 0));
              const currentTs = playbackTs ?? playbackBounds.minTs;
              const { prevIndex, nextIndex } = getAdjacentPlaybackIndices(currentProgress, maxIndex);
              return (
                <LocationPlaybackBar
                  minTs={playbackBounds.minTs}
                  maxTs={playbackBounds.maxTs}
                  currentTs={currentTs}
                  stepTimestamps={playbackBounds.stepTimestamps}
                  progress={currentProgress}
                  isPlaying={isPlaying}
                  speed={playbackSpeed}
                  ticks={playbackBounds.ticks}
                  activeLabels={activePlaybackLabels}
                  canStepPrev={prevIndex !== null}
                  canStepNext={nextIndex !== null}
                  onStepPrev={() => {
                    if (prevIndex !== null) {
                      setIsPlaying(false);
                      setPlaybackProgress(prevIndex);
                    }
                  }}
                  onStepNext={() => {
                    if (nextIndex !== null) {
                      setIsPlaying(false);
                      setPlaybackProgress(nextIndex);
                    }
                  }}
                  onPlayPause={() => {
                    if (!isPlaying && (playbackProgress == null || playbackProgress >= maxIndex)) {
                      setPlaybackProgress(0);
                    }
                    setIsPlaying((p) => !p);
                  }}
                  onSeekProgress={(nextProgress) => {
                    setIsPlaying(false);
                    setPlaybackProgress(nextProgress);
                  }}
                  onSpeedChange={setPlaybackSpeed}
                  onReset={() => {
                    setIsPlaying(false);
                    setPlaybackProgress(null);
                  }}
                />
              );
            })()}

            {pageMode === "live" && editorMode !== "closed" && (
              <div
                style={{
                  position: "absolute",
                  bottom: "0.75rem",
                  left: "50%",
                  transform: "translateX(-50%)",
                  zIndex: 400,
                  background: "rgba(15, 23, 42, 0.85)",
                  color: "#ffffff",
                  padding: "0.35rem 0.8rem",
                  borderRadius: "999px",
                  fontSize: "0.78rem",
                  whiteSpace: "nowrap",
                  pointerEvents: "none",
                }}
              >
                {draftPlace
                  ? "Drag the amber pin or click the map to fine-tune"
                  : "Search on the right or click anywhere on the map to drop a pin"}
              </div>
            )}
          </div>

          {/* Right tabbed panel */}
          <div className="card location-panel">
            {pageMode === "history" ? (
              <div style={{ padding: "1rem", overflowY: "auto", flex: 1 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "0.75rem" }}>
                  <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Timeline &amp; Stops</h2>
                  {historyLoading && <span style={{ fontSize: "0.8rem", color: "var(--muted)" }}>Loading…</span>}
                </div>

                {retentionDays === 0 && (
                  <div
                    style={{
                      background: "#fef3c7",
                      color: "#92400e",
                      borderRadius: "0.55rem",
                      padding: "0.6rem 0.75rem",
                      fontSize: "0.82rem",
                      marginBottom: "0.75rem",
                    }}
                  >
                    Location history is currently turned off. Only each device&apos;s latest location is kept.
                  </div>
                )}

                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: "0.5rem", marginBottom: "0.85rem" }}>
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={toggleDistanceUnit}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        toggleDistanceUnit();
                      }
                    }}
                    title="Click to switch between km and miles"
                    style={{ background: "var(--bg)", padding: "0.5rem 0.6rem", borderRadius: "0.5rem", cursor: "pointer" }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: "0.72rem", color: "var(--muted)" }}>
                      <span>Distance</span>
                      <span style={{ fontSize: "0.66rem", opacity: 0.75 }}>{distanceUnit === "km" ? "km/mi" : "mi/km"}</span>
                    </div>
                    <div style={{ fontWeight: 700, fontSize: "0.95rem" }}>
                      {formatDistance(historySummaryTotals.dist, distanceUnit)}
                    </div>
                  </div>
                  <div style={{ background: "var(--bg)", padding: "0.5rem 0.6rem", borderRadius: "0.5rem" }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>Stops</div>
                    <div style={{ fontWeight: 700, fontSize: "0.95rem" }}>{historySummaryTotals.stops}</div>
                  </div>
                  <div style={{ background: "var(--bg)", padding: "0.5rem 0.6rem", borderRadius: "0.5rem" }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>Points</div>
                    <div style={{ fontWeight: 700, fontSize: "0.95rem" }}>{historySummaryTotals.points}</div>
                  </div>
                </div>

                <div
                  role="tablist"
                  aria-label="Timeline items"
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 1fr",
                    gap: "0.3rem",
                    background: "var(--bg)",
                    border: "1px solid var(--border)",
                    borderRadius: "0.55rem",
                    padding: "0.2rem",
                    marginBottom: "0.85rem",
                  }}
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={historyListTab === "stops"}
                    onClick={() => setHistoryListTab("stops")}
                    style={{
                      padding: "0.35rem 0.6rem",
                      fontSize: "0.8rem",
                      borderRadius: "0.42rem",
                      background: historyListTab === "stops" ? "var(--primary)" : "transparent",
                      color: historyListTab === "stops" ? "#ffffff" : "var(--muted)",
                      fontWeight: historyListTab === "stops" ? 600 : 500,
                    }}
                  >
                    Stops ({allTimelineStops.length})
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={historyListTab === "points"}
                    onClick={() => setHistoryListTab("points")}
                    style={{
                      padding: "0.35rem 0.6rem",
                      fontSize: "0.8rem",
                      borderRadius: "0.42rem",
                      background: historyListTab === "points" ? "var(--primary)" : "transparent",
                      color: historyListTab === "points" ? "#ffffff" : "var(--muted)",
                      fontWeight: historyListTab === "points" ? 600 : 500,
                    }}
                  >
                    All Points ({allTimelinePoints.length})
                  </button>
                </div>

                {historyListTab === "stops" ? (
                  allTimelineStops.length === 0 ? (
                    <p style={{ color: "var(--muted)", fontSize: "0.86rem", margin: 0 }}>
                      {historySummaryTotals.points > 0
                        ? "Points recorded in this range, but no stops longer than 10 minutes or check-ins yet."
                        : "No location history recorded in this date range."}
                    </p>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: "0.55rem" }}>
                      {allTimelineStops.map((stop) => {
                        const isSelected = selectedStopId === stop.id;
                        const mins = Math.max(1, Math.round(stop.duration_seconds / 60));
                        const startStr = new Date(stop.started_at).toLocaleString([], {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                          minute: "2-digit",
                        });
                        return (
                          <div
                            key={stop.id}
                            role="button"
                            tabIndex={0}
                            onClick={() => {
                              setSelectedStopId(stop.id);
                              setSelectedPointId(null);
                              setIsPlaying(false);
                              if (playbackBounds) {
                                setPlaybackProgress(
                                  playbackProgressFromTimestamp(playbackBounds.stepTimestamps, Date.parse(stop.started_at))
                                );
                              }
                              setFocusPoint((prev) => ({
                                latitude: stop.latitude,
                                longitude: stop.longitude,
                                zoom: 16,
                                seq: (prev?.seq ?? 0) + 1,
                              }));
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                (e.currentTarget as HTMLDivElement).click();
                              }
                            }}
                            style={{
                              border: `1.5px solid ${isSelected ? stop.color : "var(--border)"}`,
                              background: isSelected ? "#f0fdfa" : "var(--card)",
                              borderRadius: "0.6rem",
                              padding: "0.65rem 0.75rem",
                              cursor: "pointer",
                            }}
                          >
                            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
                              <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", minWidth: 0 }}>
                                <span style={{ width: 9, height: 9, borderRadius: "50%", background: stop.color, flexShrink: 0 }} />
                                <strong style={{ fontSize: "0.9rem" }}>{stop.place_name || "Stop"}</strong>
                                {stop.has_check_in && (
                                  <span className="badge badge-amber" style={{ textTransform: "none" }}>
                                    Check-in
                                  </span>
                                )}
                              </div>
                              <span style={{ fontSize: "0.76rem", color: "var(--muted)", whiteSpace: "nowrap" }}>{mins}m</span>
                            </div>
                            <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: "0.2rem" }}>
                              {stop.personName} · {startStr}
                            </div>
                            {stop.check_in_notes.length > 0 && (
                              <div style={{ fontSize: "0.8rem", color: "#92400e", marginTop: "0.25rem" }}>
                                “{stop.check_in_notes[0]}”
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )
                ) : allTimelinePoints.length === 0 ? (
                  <p style={{ color: "var(--muted)", fontSize: "0.86rem", margin: 0 }}>
                    No location points recorded in this date range.
                  </p>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                    {allTimelinePoints.map((p) => {
                      const isSelected = selectedPointId === p.id;
                      const isCheckIn = (p.source || "").toLowerCase() === "check_in";
                      const accLabel = p.accuracy_meters ? ` (±${Math.round(p.accuracy_meters)}m)` : "";
                      const precisionLabel =
                        p.precision === "precise"
                          ? `Precise GPS${accLabel}`
                          : p.precision === "approximate"
                          ? `Approx.${accLabel}`
                          : p.precision === "ip"
                          ? "IP"
                          : p.precision || "Location";
                      const timeStr = new Date(p.tsMs).toLocaleString([], {
                        month: "short",
                        day: "numeric",
                        hour: "2-digit",
                        minute: "2-digit",
                      });
                      return (
                        <div
                          key={p.id}
                          role="button"
                          tabIndex={0}
                          onClick={() => {
                            setSelectedPointId(p.id);
                            setSelectedStopId(null);
                            setIsPlaying(false);
                            if (playbackBounds) {
                              setPlaybackProgress(
                                playbackProgressFromTimestamp(playbackBounds.stepTimestamps, p.tsMs)
                              );
                            }
                            setFocusPoint((prev) => ({
                              latitude: p.latitude,
                              longitude: p.longitude,
                              zoom: 16,
                              seq: (prev?.seq ?? 0) + 1,
                            }));
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              (e.currentTarget as HTMLDivElement).click();
                            }
                          }}
                          style={{
                            border: `1.5px solid ${isSelected ? p.color : "var(--border)"}`,
                            background: isSelected ? "#f0fdfa" : "var(--card)",
                            borderRadius: "0.6rem",
                            padding: "0.6rem 0.75rem",
                            cursor: "pointer",
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
                            <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", minWidth: 0 }}>
                              <span style={{ width: 9, height: 9, borderRadius: "50%", background: p.color, flexShrink: 0 }} />
                              <strong style={{ fontSize: "0.88rem" }}>
                                {p.place_name || (isCheckIn ? "Check-in" : "Location point")}
                              </strong>
                              {isCheckIn && (
                                <span className="badge badge-amber" style={{ textTransform: "none" }}>
                                  Check-in
                                </span>
                              )}
                            </div>
                            <span style={{ fontSize: "0.74rem", color: "var(--muted)", whiteSpace: "nowrap" }}>
                              {timeStr}
                            </span>
                          </div>
                          <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: "0.18rem" }}>
                            {p.personName} · {precisionLabel}
                          </div>
                          {p.note && (
                            <div style={{ fontSize: "0.8rem", color: "#92400e", marginTop: "0.25rem" }}>
                              “{p.note}”
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            ) : (
            <>
            {/* Tabs */}
            <div
              role="tablist"
              aria-label="Location sections"
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr",
                borderBottom: "1px solid var(--border)",
                background: "var(--bg)",
                flexShrink: 0,
              }}
            >
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === "devices"}
                onClick={() => setActiveTab("devices")}
                style={{
                  borderRadius: 0,
                  padding: "0.75rem 0.9rem",
                  background: activeTab === "devices" ? "var(--card)" : "transparent",
                  color: activeTab === "devices" ? "var(--primary)" : "var(--muted)",
                  borderBottom: activeTab === "devices" ? "2px solid var(--primary)" : "2px solid transparent",
                  fontWeight: activeTab === "devices" ? 600 : 500,
                  fontSize: "0.9rem",
                }}
              >
                Devices ({visibleLocations.length})
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === "places"}
                onClick={() => setActiveTab("places")}
                style={{
                  borderRadius: 0,
                  padding: "0.75rem 0.9rem",
                  background: activeTab === "places" ? "var(--card)" : "transparent",
                  color: activeTab === "places" ? "var(--primary)" : "var(--muted)",
                  borderBottom: activeTab === "places" ? "2px solid var(--primary)" : "2px solid transparent",
                  fontWeight: activeTab === "places" ? 600 : 500,
                  fontSize: "0.9rem",
                }}
              >
                Saved Places ({places.length})
              </button>
            </div>

            {/* Tab body */}
            <div style={{ padding: "1rem", overflowY: "auto", flex: 1 }}>
              {activeTab === "devices" ? (
                visibleLocations.length === 0 ? (
                  <p style={{ color: "var(--muted)", margin: 0, fontSize: "0.9rem" }}>
                    No devices to display.
                  </p>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
                    {visibleLocations.map((loc) => {
                      const isDesktop = (loc.platform || "").toLowerCase() === "windows";
                      const hasCoords = loc.latitude !== 0 || loc.longitude !== 0;
                      const isSelected = selectedDeviceId === loc.deviceId;
                      return (
                        <div
                          key={loc.deviceId}
                          role="button"
                          tabIndex={0}
                          onClick={() => {
                            setSelectedDeviceId(loc.deviceId);
                            setSelectedPlaceId(null);
                            if (hasCoords) {
                              setFocusPoint((prev) => ({
                                latitude: loc.latitude,
                                longitude: loc.longitude,
                                zoom: 16,
                                seq: (prev?.seq ?? 0) + 1,
                              }));
                            }
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              (e.currentTarget as HTMLDivElement).click();
                            }
                          }}
                          style={{
                            border: `1.5px solid ${isSelected ? "var(--primary)" : "var(--border)"}`,
                            background: isSelected ? "#f0fdfa" : "var(--card)",
                            borderRadius: "0.65rem",
                            padding: "0.75rem 0.85rem",
                            cursor: "pointer",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "0.65rem",
                          }}
                        >
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                              {isDesktop ? (
                                <Monitor size={15} style={{ color: "var(--muted)", flexShrink: 0 }} />
                              ) : (
                                <Smartphone size={15} style={{ color: "var(--primary)", flexShrink: 0 }} />
                              )}
                              <strong style={{ fontSize: "0.94rem" }}>
                                {loc.personName || loc.name}
                              </strong>
                              {isDesktop || loc.precision === "ip" ? (
                                <span
                                  className="badge"
                                  style={{ background: "#f1f5f9", color: "#475569", textTransform: "none" }}
                                >
                                  Approx. (IP)
                                </span>
                              ) : loc.currentPlaceName ? (
                                <span className="badge badge-green" style={{ textTransform: "none" }}>
                                  At {loc.currentPlaceName}
                                </span>
                              ) : hasCoords ? (
                                <span
                                  className="badge"
                                  style={{ background: "#f1f5f9", color: "#475569", textTransform: "none" }}
                                >
                                  Away
                                </span>
                              ) : (
                                <span
                                  className="badge"
                                  style={{ background: "#fef3c7", color: "#92400e", textTransform: "none" }}
                                >
                                  No GPS yet
                                </span>
                              )}
                              {!isDesktop && loc.locationServices === "off" && (
                                <span
                                  className="badge"
                                  style={{ background: "#fef3c7", color: "#92400e", textTransform: "none" }}
                                >
                                  Location off
                                </span>
                              )}
                              {!isDesktop && loc.locationServices === "no_permission" && (
                                <span
                                  className="badge"
                                  style={{ background: "#fef3c7", color: "#92400e", textTransform: "none" }}
                                >
                                  Location permission off
                                </span>
                              )}
                            </div>

                            <div
                              style={{
                                fontSize: "0.8rem",
                                color: "var(--muted)",
                                marginTop: "0.25rem",
                                display: "flex",
                                alignItems: "center",
                                gap: "0.35rem",
                                flexWrap: "wrap",
                              }}
                            >
                              {loc.personName && <span>{loc.name} ·</span>}
                              <span>{formatPlatform(loc.platform || "android")}</span>
                              <span>·</span>
                              <Clock size={12} />
                              <span>{loc.updatedAt ? formatRelative(loc.updatedAt) : "Never"}</span>
                            </div>
                          </div>

                          {hasCoords && (
                            <a
                              href={`https://www.openstreetmap.org/?mlat=${loc.latitude}&mlon=${loc.longitude}&zoom=15`}
                              target="_blank"
                              rel="noopener noreferrer"
                              title="Open in OpenStreetMap"
                              aria-label={`Open ${loc.personName || loc.name} in OpenStreetMap`}
                              onClick={(e) => e.stopPropagation()}
                              className="icon-menu-trigger"
                            >
                              <ExternalLink size={14} />
                            </a>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )
              ) : editorMode === "closed" ? (
                <div>
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      marginBottom: "0.75rem",
                      gap: "0.5rem",
                    }}
                  >
                    <span style={{ fontSize: "0.84rem", color: "var(--muted)" }}>
                      Shared places apply across assigned devices.
                    </span>
                    <button
                      type="button"
                      onClick={openAddEditor}
                      style={{ padding: "0.38rem 0.7rem", fontSize: "0.82rem", whiteSpace: "nowrap" }}
                    >
                      <Plus size={14} />
                      Add Place
                    </button>
                  </div>

                  {places.length === 0 ? (
                    <div
                      style={{
                        border: "1px dashed var(--border)",
                        borderRadius: "0.65rem",
                        padding: "1.25rem 1rem",
                        textAlign: "center",
                      }}
                    >
                      <MapPin size={22} style={{ color: "var(--muted)", marginBottom: "0.35rem" }} />
                      <div style={{ fontWeight: 600, marginBottom: "0.25rem" }}>No Saved Places yet</div>
                      <p style={{ color: "var(--muted)", fontSize: "0.84rem", margin: "0 0 0.85rem" }}>
                        Add Home, School, or Practice once and get arrival/departure alerts for your family.
                      </p>
                      <button type="button" onClick={openAddEditor} style={{ fontSize: "0.86rem" }}>
                        <Plus size={15} />
                        Add your first place
                      </button>
                    </div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
                      {places.map((p) => {
                        const isSelected = selectedPlaceId === p.id;
                        return (
                          <div
                            key={p.id}
                            role="button"
                            tabIndex={0}
                            onClick={() => {
                              setSelectedPlaceId(p.id);
                              setSelectedDeviceId(null);
                              setFocusPoint((prev) => ({
                                latitude: p.latitude,
                                longitude: p.longitude,
                                zoom: 16,
                                seq: (prev?.seq ?? 0) + 1,
                              }));
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                (e.currentTarget as HTMLDivElement).click();
                              }
                            }}
                            style={{
                              border: `1.5px solid ${isSelected ? "var(--primary)" : "var(--border)"}`,
                              background: isSelected ? "#f0fdfa" : "var(--card)",
                              borderRadius: "0.65rem",
                              padding: "0.75rem 0.85rem",
                              cursor: "pointer",
                            }}
                          >
                            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "0.5rem" }}>
                              <div style={{ minWidth: 0 }}>
                                <div style={{ fontWeight: 600, fontSize: "0.95rem" }}>
                                  {p.name}{" "}
                                  <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: "0.82rem" }}>
                                    · {formatRadiusLabel(p.radius_meters)}
                                  </span>
                                </div>
                                <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: "0.18rem" }}>
                                  {formatPlaceAssignment(p)}
                                </div>
                                <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", marginTop: "0.4rem" }}>
                                  {p.notify_on_enter && <span className="badge badge-green">Arrival</span>}
                                  {p.notify_on_exit && <span className="badge badge-amber">Departure</span>}
                                </div>
                              </div>

                              <div style={{ display: "flex", gap: "0.35rem", flexShrink: 0 }}>
                                <button
                                  type="button"
                                  className="icon-menu-trigger"
                                  aria-label={`Edit ${p.name}`}
                                  title="Edit place"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    openEditEditor(p);
                                  }}
                                >
                                  <Edit2 size={14} />
                                </button>
                                <button
                                  type="button"
                                  className="icon-menu-trigger"
                                  aria-label={`Delete ${p.name}`}
                                  title="Delete place"
                                  disabled={savingPlace}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    handleDeletePlace(p);
                                  }}
                                  style={{ color: "var(--danger)" }}
                                >
                                  <Trash2 size={14} />
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              ) : (
                /* Add / Edit Place inline editor */
                <form onSubmit={handleSavePlace} style={{ display: "flex", flexDirection: "column", gap: "0.8rem" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <button
                      type="button"
                      className="icon-menu-trigger"
                      aria-label="Back to Saved Places"
                      onClick={closeEditor}
                    >
                      <ArrowLeft size={15} />
                    </button>
                    <strong style={{ fontSize: "0.98rem" }}>
                      {editorMode === "edit" ? `Edit ${placeName || "Place"}` : "Add Saved Place"}
                    </strong>
                  </div>

                  {/* Address / place search */}
                  <div ref={searchContainerRef} style={{ position: "relative" }}>
                    <label htmlFor="place-search" style={{ fontSize: "0.82rem" }}>
                      Find address or place
                    </label>
                    <div style={{ display: "flex", gap: "0.4rem" }}>
                      <div style={{ position: "relative", flex: 1, minWidth: 0 }}>
                        <Search
                          size={15}
                          aria-hidden="true"
                          style={{
                            position: "absolute",
                            left: "0.65rem",
                            top: "50%",
                            transform: "translateY(-50%)",
                            color: "var(--muted)",
                            pointerEvents: "none",
                          }}
                        />
                        <input
                          id="place-search"
                          type="text"
                          placeholder="Address, postcode, or school…"
                          value={searchQuery}
                          onChange={(e) => {
                            setSearchQuery(e.target.value);
                            if (e.target.value.trim().length < 2) setResultsOpen(false);
                          }}
                          onFocus={() => {
                            if (searchResults.length > 0 || searchError || hasSearched) setResultsOpen(true);
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              runLocationSearch(searchQuery);
                            } else if (e.key === "Escape") {
                              setResultsOpen(false);
                            }
                          }}
                          style={{
                            paddingLeft: "2.1rem",
                            paddingRight: searchQuery ? "2rem" : undefined,
                            fontSize: "0.9rem",
                          }}
                        />
                        {searchQuery && (
                          <button
                            type="button"
                            aria-label="Clear location search"
                            onClick={clearSearch}
                            style={{
                              position: "absolute",
                              right: "0.3rem",
                              top: "50%",
                              transform: "translateY(-50%)",
                              padding: "0.2rem",
                              background: "transparent",
                              color: "var(--muted)",
                              border: 0,
                            }}
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                      <button
                        type="button"
                        className="secondary"
                        disabled={searching || searchQuery.trim().length < 2}
                        onClick={() => runLocationSearch(searchQuery)}
                        style={{ padding: "0.45rem 0.7rem", fontSize: "0.84rem" }}
                      >
                        {searching ? "…" : "Go"}
                      </button>
                    </div>

                    {resultsOpen && (searching || searchError || hasSearched) && (
                      <div
                        role="listbox"
                        aria-label="Location search results"
                        style={{
                          position: "absolute",
                          left: 0,
                          right: 0,
                          top: "calc(100% + 0.25rem)",
                          zIndex: 50,
                          background: "var(--card)",
                          border: "1px solid var(--border)",
                          borderRadius: "0.5rem",
                          boxShadow: "0 12px 28px -6px rgba(15, 23, 42, 0.16)",
                          maxHeight: 220,
                          overflowY: "auto",
                        }}
                      >
                        {searching ? (
                          <div style={{ padding: "0.65rem 0.8rem", color: "var(--muted)", fontSize: "0.84rem" }}>
                            Searching…
                          </div>
                        ) : searchError ? (
                          <div style={{ padding: "0.65rem 0.8rem", color: "var(--danger)", fontSize: "0.84rem" }}>
                            {searchError}
                          </div>
                        ) : searchResults.length === 0 ? (
                          <div style={{ padding: "0.65rem 0.8rem", color: "var(--muted)", fontSize: "0.84rem" }}>
                            No matching locations found.
                          </div>
                        ) : (
                          searchResults.map((item, idx) => (
                            <button
                              key={`${item.latitude}-${item.longitude}-${idx}`}
                              type="button"
                              role="option"
                              aria-selected={false}
                              className="dropdown-item"
                              onClick={() => handleSelectSearchResult(item)}
                              style={{
                                borderRadius: 0,
                                borderBottom: "1px solid var(--border)",
                                padding: "0.55rem 0.75rem",
                                alignItems: "flex-start",
                              }}
                            >
                              <MapPin size={15} style={{ color: "var(--primary)", flexShrink: 0, marginTop: "0.15rem" }} />
                              <span style={{ minWidth: 0 }}>
                                <span style={{ display: "block", fontWeight: 600, fontSize: "0.86rem" }}>{item.name}</span>
                                <span
                                  style={{
                                    display: "block",
                                    fontSize: "0.76rem",
                                    color: "var(--muted)",
                                    whiteSpace: "normal",
                                    wordBreak: "break-word",
                                  }}
                                >
                                  {item.display_name}
                                </span>
                              </span>
                            </button>
                          ))
                        )}
                      </div>
                    )}

                    {selectedSearchLabel && (
                      <div style={{ marginTop: "0.3rem", fontSize: "0.76rem", color: "var(--muted)" }}>
                        Pinned: {selectedSearchLabel}
                      </div>
                    )}
                  </div>

                  {/* Place Name + Quick presets */}
                  <div>
                    <label htmlFor="place-name" style={{ fontSize: "0.82rem" }}>Place name</label>
                    <input
                      id="place-name"
                      type="text"
                      placeholder="e.g. Home"
                      value={placeName}
                      onChange={(e) => setPlaceName(e.target.value)}
                      required
                      style={{ fontSize: "0.92rem" }}
                    />
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "0.3rem", marginTop: "0.4rem" }}>
                      {PLACE_PRESETS.map((preset) => (
                        <button
                          key={preset}
                          type="button"
                          className="secondary"
                          onClick={() => setPlaceName(preset)}
                          style={{
                            padding: "0.18rem 0.5rem",
                            fontSize: "0.75rem",
                            background: placeName === preset ? "#f0fdfa" : undefined,
                            borderColor: placeName === preset ? "var(--primary)" : undefined,
                          }}
                        >
                          {preset}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Radius slider + quick presets */}
                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.2rem" }}>
                      <label htmlFor="place-radius" style={{ margin: 0, fontSize: "0.82rem" }}>
                        Zone radius
                      </label>
                      <strong style={{ fontSize: "0.84rem", color: "var(--primary)" }}>
                        {formatRadiusLabel(placeRadius)}
                      </strong>
                    </div>
                    <input
                      id="place-radius"
                      type="range"
                      min={100}
                      max={2000}
                      step={50}
                      value={Math.min(2000, Math.max(100, placeRadius))}
                      onChange={(e) => setPlaceRadius(parseInt(e.target.value, 10))}
                    />
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "0.3rem", marginTop: "0.3rem" }}>
                      {RADIUS_PRESETS.map((r) => (
                        <button
                          key={r}
                          type="button"
                          className="secondary"
                          onClick={() => setPlaceRadius(r)}
                          style={{
                            padding: "0.16rem 0.45rem",
                            fontSize: "0.74rem",
                            background: placeRadius === r ? "#f0fdfa" : undefined,
                            borderColor: placeRadius === r ? "var(--primary)" : undefined,
                          }}
                        >
                          {formatRadiusLabel(r)}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Applies to */}
                  <div>
                    <label style={{ fontSize: "0.82rem", marginBottom: "0.35rem" }}>Applies to</label>
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "1fr 1fr",
                        background: "var(--bg)",
                        padding: "0.2rem",
                        borderRadius: "0.5rem",
                        border: "1px solid var(--border)",
                        gap: "0.2rem",
                      }}
                    >
                      <button
                        type="button"
                        onClick={() => setApplyToAllMobile(true)}
                        style={{
                          padding: "0.35rem 0.5rem",
                          fontSize: "0.8rem",
                          borderRadius: "0.35rem",
                          background: applyToAllMobile ? "var(--card)" : "transparent",
                          color: applyToAllMobile ? "var(--text)" : "var(--muted)",
                          fontWeight: applyToAllMobile ? 600 : 500,
                          boxShadow: applyToAllMobile ? "0 1px 2px rgba(0,0,0,0.08)" : "none",
                        }}
                      >
                        All mobile devices
                      </button>
                      <button
                        type="button"
                        onClick={() => setApplyToAllMobile(false)}
                        style={{
                          padding: "0.35rem 0.5rem",
                          fontSize: "0.8rem",
                          borderRadius: "0.35rem",
                          background: !applyToAllMobile ? "var(--card)" : "transparent",
                          color: !applyToAllMobile ? "var(--text)" : "var(--muted)",
                          fontWeight: !applyToAllMobile ? 600 : 500,
                          boxShadow: !applyToAllMobile ? "0 1px 2px rgba(0,0,0,0.08)" : "none",
                        }}
                      >
                        Specific devices
                      </button>
                    </div>

                    {!applyToAllMobile && (
                      <div
                        style={{
                          marginTop: "0.45rem",
                          border: "1px solid var(--border)",
                          borderRadius: "0.5rem",
                          padding: "0.5rem 0.65rem",
                          display: "flex",
                          flexDirection: "column",
                          gap: "0.35rem",
                          maxHeight: 130,
                          overflowY: "auto",
                        }}
                      >
                        {enrichedLocations.map((loc) => {
                          const checked = selectedPlaceDeviceIds.includes(loc.deviceId);
                          return (
                            <label
                              key={loc.deviceId}
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "0.45rem",
                                margin: 0,
                                fontSize: "0.82rem",
                                fontWeight: 400,
                                cursor: "pointer",
                              }}
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) => {
                                  setSelectedPlaceDeviceIds((prev) =>
                                    e.target.checked
                                      ? [...prev, loc.deviceId]
                                      : prev.filter((id) => id !== loc.deviceId)
                                  );
                                }}
                                style={{ width: "auto" }}
                              />
                              <span>
                                {loc.personName ? `${loc.personName} (${loc.name})` : loc.name}
                              </span>
                            </label>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* Auto check-in alerts */}
                  <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", fontSize: "0.83rem" }}>
                    <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", margin: 0, cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={notifyEnter}
                        onChange={(e) => setNotifyEnter(e.target.checked)}
                        style={{ width: "auto" }}
                      />
                      Notify on arrival
                    </label>
                    <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", margin: 0, cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={notifyExit}
                        onChange={(e) => setNotifyExit(e.target.checked)}
                        style={{ width: "auto" }}
                      />
                      Notify on departure
                    </label>
                  </div>

                  {/* Collapsible Advanced coordinates */}
                  <div>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => setShowAdvancedCoords((v) => !v)}
                      style={{
                        width: "100%",
                        justifyContent: "space-between",
                        padding: "0.4rem 0.65rem",
                        fontSize: "0.8rem",
                        color: "var(--muted)",
                      }}
                    >
                      <span>
                        Advanced coordinates
                        {draftPlace ? ` (${draftPlace.latitude.toFixed(4)}, ${draftPlace.longitude.toFixed(4)})` : ""}
                      </span>
                      {showAdvancedCoords ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                    </button>

                    {showAdvancedCoords && (
                      <div style={{ marginTop: "0.5rem", display: "grid", gap: "0.45rem" }}>
                        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.45rem" }}>
                          <input
                            type="number"
                            step="any"
                            placeholder="Latitude"
                            value={placeLat}
                            onChange={(e) => {
                              setPlaceLat(e.target.value);
                              setSelectedSearchLabel("");
                            }}
                            style={{ fontSize: "0.86rem" }}
                          />
                          <input
                            type="number"
                            step="any"
                            placeholder="Longitude"
                            value={placeLon}
                            onChange={(e) => {
                              setPlaceLon(e.target.value);
                              setSelectedSearchLabel("");
                            }}
                            style={{ fontSize: "0.86rem" }}
                          />
                        </div>
                        {firstMobileWithCoords && (
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => {
                              setPlaceLat(firstMobileWithCoords.latitude.toFixed(5));
                              setPlaceLon(firstMobileWithCoords.longitude.toFixed(5));
                              setSelectedSearchLabel("");
                              setFocusPoint((prev) => ({
                                latitude: firstMobileWithCoords.latitude,
                                longitude: firstMobileWithCoords.longitude,
                                zoom: 16,
                                seq: (prev?.seq ?? 0) + 1,
                              }));
                            }}
                            style={{ padding: "0.3rem 0.55rem", fontSize: "0.78rem" }}
                          >
                            Use {firstMobileWithCoords.personName || firstMobileWithCoords.name}&apos;s current location
                          </button>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Save / Cancel */}
                  <div style={{ display: "flex", gap: "0.5rem", paddingTop: "0.2rem" }}>
                    <button type="submit" disabled={savingPlace} style={{ flex: 1, fontSize: "0.9rem" }}>
                      {savingPlace
                        ? "Saving…"
                        : editorMode === "edit"
                        ? "Save Changes"
                        : "Save Place"}
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      onClick={closeEditor}
                      style={{ fontSize: "0.9rem" }}
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              )}
            </div>
            </>
            )}
          </div>
        </div>
        </>
      )}
    </div>
  );
}
