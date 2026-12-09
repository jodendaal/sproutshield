"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import {
  ArrowLeft,
  ChevronDown,
  ChevronUp,
  Clock,
  Edit2,
  ExternalLink,
  MapPin,
  Maximize2,
  Monitor,
  Plus,
  RefreshCw,
  Search,
  Smartphone,
  Trash2,
  X,
} from "lucide-react";
import { api, Family, FamilyPlace, GeocodeResult } from "@/lib/api";
import { formatPlatform, formatRelative } from "@/lib/format";
import type { DraftPlacePreview, LocationInfo, MapFocusTarget } from "@/components/LocationMap";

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
  const [activeTab, setActiveTab] = useState<"devices" | "places">("devices");
  const [showDesktops, setShowDesktops] = useState(false);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string | null>(null);
  const [selectedPlaceId, setSelectedPlaceId] = useState<string | null>(null);
  const [focusPoint, setFocusPoint] = useState<MapFocusTarget | null>(null);
  const [fitAllSeq, setFitAllSeq] = useState(0);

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

      const memberNameById = new Map(fam.members.map((m) => [m.user_id, m.name]));
      const locs: LocationInfo[] = fam.devices.map((device) => ({
        deviceId: device.id,
        name: device.name,
        personName: device.child_user_id ? memberNameById.get(device.child_user_id) || null : null,
        platform: device.platform,
        latitude: device.last_location?.latitude || 0,
        longitude: device.last_location?.longitude || 0,
        updatedAt: device.last_location?.updated_at || null,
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
  }, [load]);

  const enrichedLocations = useMemo<LocationInfo[]>(() => {
    return locations.map((loc) => {
      const isDesktop = (loc.platform || "").toLowerCase() === "windows";
      if (isDesktop || (loc.latitude === 0 && loc.longitude === 0)) {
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
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
          <button type="button" className="secondary" onClick={() => load()} style={{ padding: "0.45rem 0.8rem" }}>
            <RefreshCw size={15} />
            Refresh
          </button>
          {family && family.devices.length > 0 && editorMode === "closed" && (
            <button type="button" onClick={openAddEditor} style={{ padding: "0.45rem 0.85rem" }}>
              <Plus size={15} />
              Add Place
            </button>
          )}
        </div>
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}
      {notice && <div className="success" style={{ marginBottom: "1rem" }}>{notice}</div>}

      {!family || family.devices.length === 0 ? (
        <div className="card">
          <p style={{ color: "var(--muted)", margin: 0 }}>No devices paired yet. Pair a device to see its location.</p>
        </div>
      ) : (
        <div className="location-workspace">
          {/* Map column */}
          <div className="card location-map-shell">
            <LocationMap
              locations={visibleLocations}
              places={mapPlaces}
              draftPlace={draftPlace}
              focusPoint={focusPoint}
              selectedDeviceId={selectedDeviceId}
              selectedPlaceId={selectedPlaceId}
              draftDraggable={editorMode !== "closed"}
              fitAllSeq={fitAllSeq}
              onMapClick={(lat, lon) => {
                if (editorMode === "closed") {
                  openAddEditor();
                }
                setPlaceLat(lat.toFixed(5));
                setPlaceLon(lon.toFixed(5));
                setSelectedSearchLabel("");
              }}
              onDraftDragEnd={(lat, lon) => {
                setPlaceLat(lat.toFixed(5));
                setPlaceLon(lon.toFixed(5));
                setSelectedSearchLabel("");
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
              {desktopLocations.length > 0 && mobileLocations.length > 0 && (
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

            {editorMode !== "closed" && (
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
                              {isDesktop ? (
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
          </div>
        </div>
      )}
    </div>
  );
}
