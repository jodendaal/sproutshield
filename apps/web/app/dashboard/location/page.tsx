"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { MapPin, Navigation, Clock, RefreshCw, Plus, Trash2, Search, X } from "lucide-react";
import { api, Family, GeocodeResult, SavedPlace } from "@/lib/api";
import { formatRelative } from "@/lib/format";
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
const RADIUS_OPTIONS = [100, 150, 250, 500, 1000];

export default function LocationPage() {
  const [family, setFamily] = useState<Family | null>(null);
  const [locations, setLocations] = useState<LocationInfo[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>("");
  const [places, setPlaces] = useState<SavedPlace[]>([]);
  const [loadingPlaces, setLoadingPlaces] = useState(false);
  const [savingPlaces, setSavingPlaces] = useState(false);

  const [placeName, setPlaceName] = useState("");
  const [placeLat, setPlaceLat] = useState("");
  const [placeLon, setPlaceLon] = useState("");
  const [placeRadius, setPlaceRadius] = useState("150");
  const [notifyEnter, setNotifyEnter] = useState(true);
  const [notifyExit, setNotifyExit] = useState(true);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<GeocodeResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [hasSearched, setHasSearched] = useState(false);
  const [resultsOpen, setResultsOpen] = useState(false);
  const [selectedSearchLabel, setSelectedSearchLabel] = useState("");
  const [focusPoint, setFocusPoint] = useState<MapFocusTarget | null>(null);
  const searchContainerRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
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
        setLoading(false);
        return;
      }
      const fam: Family = await api.getFamily(familyId);
      setFamily(fam);
      const memberNameById = new Map(fam.members.map((m) => [m.user_id, m.name]));
      const locs: LocationInfo[] = fam.devices.map((device) => ({
        deviceId: device.id,
        name: device.name,
        personName: device.child_user_id ? memberNameById.get(device.child_user_id) || null : null,
        latitude: device.last_location?.latitude || 0,
        longitude: device.last_location?.longitude || 0,
        updatedAt: device.last_location?.updated_at || null,
      }));
      setLocations(locs);
      if (fam.devices.length > 0) {
        setSelectedDeviceId((prev) => prev || fam.devices[0].id);
      }
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!selectedDeviceId) return;
    let cancelled = false;
    setLoadingPlaces(true);
    api
      .getDeviceGeofences(selectedDeviceId)
      .then((list) => {
        if (!cancelled) setPlaces(list);
      })
      .catch(() => {
        if (!cancelled) setPlaces([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingPlaces(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedDeviceId]);

  const selectedLocation = useMemo(
    () => locations.find((l) => l.deviceId === selectedDeviceId) || null,
    [locations, selectedDeviceId]
  );

  const memberNameByUserId = useMemo(
    () => new Map((family?.members || []).map((m) => [m.user_id, m.name])),
    [family]
  );

  const draftPlace = useMemo<DraftPlacePreview | null>(() => {
    if (placeLat.trim() === "" || placeLon.trim() === "") return null;
    const lat = parseFloat(placeLat);
    const lon = parseFloat(placeLon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) {
      return null;
    }
    const radius = Math.min(5000, Math.max(100, parseFloat(placeRadius) || 150));
    return {
      latitude: lat,
      longitude: lon,
      radiusMeters: radius,
      name: placeName.trim() || undefined,
    };
  }, [placeLat, placeLon, placeRadius, placeName]);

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

  function handleClearSearch() {
    abortRef.current?.abort();
    setSearchQuery("");
    setSearchResults([]);
    setHasSearched(false);
    setSearchError("");
    setResultsOpen(false);
    setSearching(false);
    setSelectedSearchLabel("");
  }

  async function savePlacesForDevice(deviceId: string, nextPlaces: SavedPlace[], successMsg: string) {
    setSavingPlaces(true);
    setError("");
    setNotice("");
    try {
      const updated = await api.updateDeviceGeofences(deviceId, nextPlaces);
      setPlaces(updated);
      setNotice(successMsg);
    } catch (err: any) {
      setError(err.message || "Failed to update saved places");
    } finally {
      setSavingPlaces(false);
    }
  }

  async function handleAddPlace(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedDeviceId) return;
    const name = placeName.trim();
    const lat = parseFloat(placeLat);
    const lon = parseFloat(placeLon);
    const radius = Math.min(5000, Math.max(100, parseFloat(placeRadius) || 150));
    if (!name || Number.isNaN(lat) || Number.isNaN(lon)) {
      setError("Enter a place name and valid latitude/longitude (search above or click the map).");
      return;
    }

    const newPlace: SavedPlace = {
      id: `${name.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 24) || "place"}-${Date.now().toString(36).slice(-4)}`,
      name,
      latitude: lat,
      longitude: lon,
      radius_meters: radius,
      notify_on_enter: notifyEnter,
      notify_on_exit: notifyExit,
    };

    await savePlacesForDevice(selectedDeviceId, [...places, newPlace], `Added saved place "${name}".`);
    setPlaceName("");
    setPlaceLat("");
    setPlaceLon("");
    handleClearSearch();
  }

  async function handleRemovePlace(placeId: string) {
    if (!selectedDeviceId) return;
    await savePlacesForDevice(
      selectedDeviceId,
      places.filter((p) => p.id !== placeId),
      "Saved place removed."
    );
  }

  async function handleCopyToAllDevices() {
    if (!family || family.devices.length <= 1) return;
    setSavingPlaces(true);
    setError("");
    setNotice("");
    try {
      await Promise.all(
        family.devices
          .filter((d) => d.id !== selectedDeviceId)
          .map((d) => api.updateDeviceGeofences(d.id, places))
      );
      setNotice("Copied saved places to all family devices.");
    } catch (err: any) {
      setError(err.message || "Failed to copy saved places");
    } finally {
      setSavingPlaces(false);
    }
  }

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  const hasAnyLocation = locations.some((l) => l.latitude !== 0 || l.longitude !== 0);

  return (
    <div className="container">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem", marginBottom: "1rem" }}>
        <div>
          <h1 style={{ margin: 0 }}>Location &amp; Saved Places</h1>
          <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
            View device locations and configure arrival/departure alerts for Home, School, or other Saved Places.
          </p>
        </div>
        <button type="button" className="secondary" onClick={load} style={{ padding: "0.45rem 0.8rem" }}>
          <RefreshCw size={15} />
          Refresh
        </button>
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}
      {notice && <div className="success" style={{ marginBottom: "1rem" }}>{notice}</div>}

      {!family || family.devices.length === 0 ? (
        <div className="card">
          <p style={{ color: "var(--muted)" }}>No devices paired yet. Pair a device to see its location.</p>
        </div>
      ) : (
        <>
          <div className="card" style={{ height: 400, padding: 0, overflow: "hidden", marginBottom: "1rem" }}>
            <LocationMap
              locations={locations}
              places={places}
              draftPlace={draftPlace}
              focusPoint={focusPoint}
              onMapClick={(lat, lon) => {
                setPlaceLat(lat.toFixed(5));
                setPlaceLon(lon.toFixed(5));
                setSelectedSearchLabel("");
              }}
            />
          </div>

          {!hasAnyLocation && (
            <div className="card" style={{ marginBottom: "1rem" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <MapPin size={20} style={{ color: "var(--muted)" }} />
                <div>
                  <strong>No GPS pings yet</strong>
                  <span style={{ color: "var(--muted)", fontSize: "0.88rem", marginLeft: "0.45rem" }}>
                    You can still search for an address below or click anywhere on the map above to set up Saved Places in advance.
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Saved Places / Geofencing */}
          <div className="card" style={{ marginBottom: "1rem" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem", marginBottom: "0.75rem" }}>
              <div>
                <h2 style={{ margin: 0 }}>Saved Places &amp; Arrival/Departure Alerts</h2>
                <p style={{ margin: "0.2rem 0 0", color: "var(--muted)", fontSize: "0.86rem" }}>
                  Search for an address or place, or click anywhere on the map to fill coordinates, then save below.
                </p>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                <select
                  aria-label="Select device for saved places"
                  value={selectedDeviceId}
                  onChange={(e) => setSelectedDeviceId(e.target.value)}
                  style={{ width: "auto", minWidth: 170 }}
                >
                  {family.devices.map((d) => {
                    const personName = d.child_user_id ? memberNameByUserId.get(d.child_user_id) : undefined;
                    return (
                      <option key={d.id} value={d.id}>
                        {personName ? `${d.name} (${personName})` : d.name}
                      </option>
                    );
                  })}
                </select>
                {family.devices.length > 1 && places.length > 0 && (
                  <button
                    type="button"
                    className="secondary"
                    disabled={savingPlaces}
                    onClick={handleCopyToAllDevices}
                    style={{ fontSize: "0.84rem" }}
                  >
                    Copy to all devices
                  </button>
                )}
              </div>
            </div>

            <div ref={searchContainerRef} style={{ position: "relative", marginBottom: "0.75rem" }}>
              <div style={{ display: "flex", gap: "0.5rem", alignItems: "stretch", flexWrap: "wrap" }}>
                <div style={{ position: "relative", flex: "1 1 260px", minWidth: 0 }}>
                  <Search
                    size={16}
                    aria-hidden="true"
                    style={{
                      position: "absolute",
                      left: "0.7rem",
                      top: "50%",
                      transform: "translateY(-50%)",
                      color: "var(--muted)",
                      pointerEvents: "none",
                    }}
                  />
                  <input
                    type="text"
                    aria-label="Search for a location"
                    placeholder="Search address, postcode, or place (e.g. school, High Street, postcode)…"
                    value={searchQuery}
                    onChange={(e) => {
                      setSearchQuery(e.target.value);
                      if (e.target.value.trim().length < 2) {
                        setResultsOpen(false);
                      }
                    }}
                    onFocus={() => {
                      if (searchResults.length > 0 || searchError || hasSearched) {
                        setResultsOpen(true);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        runLocationSearch(searchQuery);
                      } else if (e.key === "Escape") {
                        setResultsOpen(false);
                      }
                    }}
                    style={{ paddingLeft: "2.2rem", paddingRight: searchQuery ? "2.1rem" : undefined }}
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      aria-label="Clear location search"
                      onClick={handleClearSearch}
                      style={{
                        position: "absolute",
                        right: "0.35rem",
                        top: "50%",
                        transform: "translateY(-50%)",
                        padding: "0.25rem",
                        background: "transparent",
                        color: "var(--muted)",
                        border: 0,
                      }}
                    >
                      <X size={15} />
                    </button>
                  )}
                </div>
                <button
                  type="button"
                  className="secondary"
                  disabled={searching || searchQuery.trim().length < 2}
                  onClick={() => runLocationSearch(searchQuery)}
                  style={{ whiteSpace: "nowrap" }}
                >
                  <Search size={15} />
                  {searching ? "Searching…" : "Search"}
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
                    top: "calc(100% + 0.3rem)",
                    zIndex: 40,
                    background: "var(--card)",
                    border: "1px solid var(--border)",
                    borderRadius: "0.5rem",
                    boxShadow: "0 12px 28px -6px rgba(15, 23, 42, 0.16), 0 4px 10px -4px rgba(15, 23, 42, 0.08)",
                    maxHeight: 280,
                    overflowY: "auto",
                  }}
                >
                  {searching ? (
                    <div style={{ padding: "0.75rem 0.9rem", color: "var(--muted)", fontSize: "0.88rem" }}>
                      Searching locations…
                    </div>
                  ) : searchError ? (
                    <div style={{ padding: "0.75rem 0.9rem", color: "var(--danger)", fontSize: "0.88rem" }}>
                      {searchError}
                    </div>
                  ) : searchResults.length === 0 ? (
                    <div style={{ padding: "0.75rem 0.9rem", color: "var(--muted)", fontSize: "0.88rem" }}>
                      No matching locations found. Try adding a town, street, or postcode.
                    </div>
                  ) : (
                    <>
                      {searchResults.map((item, idx) => (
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
                            padding: "0.6rem 0.85rem",
                            alignItems: "flex-start",
                          }}
                        >
                          <MapPin size={16} style={{ color: "var(--primary)", flexShrink: 0, marginTop: "0.15rem" }} />
                          <span style={{ minWidth: 0 }}>
                            <span style={{ display: "block", fontWeight: 600, color: "var(--text)" }}>{item.name}</span>
                            <span
                              style={{
                                display: "block",
                                fontSize: "0.8rem",
                                color: "var(--muted)",
                                whiteSpace: "normal",
                                wordBreak: "break-word",
                              }}
                            >
                              {item.display_name}
                            </span>
                          </span>
                        </button>
                      ))}
                      <div
                        style={{
                          padding: "0.4rem 0.85rem",
                          fontSize: "0.74rem",
                          color: "var(--muted)",
                          background: "var(--bg)",
                        }}
                      >
                        Search data &copy; OpenStreetMap contributors
                      </div>
                    </>
                  )}
                </div>
              )}

              {selectedSearchLabel && (
                <div style={{ marginTop: "0.35rem", fontSize: "0.8rem", color: "var(--muted)" }}>
                  Pinned: {selectedSearchLabel}
                </div>
              )}
            </div>

            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", marginBottom: "0.65rem", alignItems: "center" }}>
              <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>Quick name:</span>
              {PLACE_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  className="secondary"
                  style={{ padding: "0.2rem 0.55rem", fontSize: "0.78rem" }}
                  onClick={() => setPlaceName(preset)}
                >
                  {preset}
                </button>
              ))}
              {selectedLocation && (selectedLocation.latitude !== 0 || selectedLocation.longitude !== 0) && (
                <button
                  type="button"
                  className="secondary"
                  style={{ padding: "0.2rem 0.55rem", fontSize: "0.78rem", marginLeft: "auto" }}
                  onClick={() => {
                    setPlaceLat(selectedLocation.latitude.toFixed(5));
                    setPlaceLon(selectedLocation.longitude.toFixed(5));
                    setSelectedSearchLabel("");
                    setFocusPoint((prev) => ({
                      latitude: selectedLocation.latitude,
                      longitude: selectedLocation.longitude,
                      zoom: 16,
                      seq: (prev?.seq ?? 0) + 1,
                    }));
                  }}
                >
                  Use{" "}
                  {selectedLocation.personName
                    ? `${selectedLocation.personName} (${selectedLocation.name})`
                    : selectedLocation.name}
                  &apos;s current coordinates
                </button>
              )}
            </div>

            <form
              onSubmit={handleAddPlace}
              style={{ display: "grid", gap: "0.65rem", gridTemplateColumns: "repeat(auto-fit, minmax(145px, 1fr))", marginBottom: "0.85rem" }}
            >
              <input
                type="text"
                placeholder="Place name (e.g. Home)"
                value={placeName}
                onChange={(e) => setPlaceName(e.target.value)}
                required
              />
              <input
                type="number"
                step="any"
                placeholder="Latitude"
                value={placeLat}
                onChange={(e) => {
                  setPlaceLat(e.target.value);
                  setSelectedSearchLabel("");
                }}
                required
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
                required
              />
              <select value={placeRadius} onChange={(e) => setPlaceRadius(e.target.value)} aria-label="Radius in meters">
                {RADIUS_OPTIONS.map((r) => (
                  <option key={r} value={String(r)}>
                    {r}m radius
                  </option>
                ))}
              </select>
              <button type="submit" disabled={savingPlaces}>
                <Plus size={15} />
                {savingPlaces ? "Saving…" : "Add Place"}
              </button>
            </form>

            <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", fontSize: "0.85rem", marginBottom: "0.85rem" }}>
              <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={notifyEnter}
                  onChange={(e) => setNotifyEnter(e.target.checked)}
                  style={{ width: "auto" }}
                />
                Notify on arrival
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={notifyExit}
                  onChange={(e) => setNotifyExit(e.target.checked)}
                  style={{ width: "auto" }}
                />
                Notify on departure
              </label>
            </div>

            {loadingPlaces ? (
              <p style={{ color: "var(--muted)", marginBottom: 0 }}>Loading saved places…</p>
            ) : places.length === 0 ? (
              <p style={{ color: "var(--muted)", marginBottom: 0, fontSize: "0.88rem" }}>
                No saved places yet for this device.
              </p>
            ) : (
              <ul className="list">
                {places.map((p) => (
                  <li key={p.id}>
                    <span>
                      <strong>{p.name}</strong>{" "}
                      <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}>
                        ({p.latitude.toFixed(4)}, {p.longitude.toFixed(4)} · {Math.round(p.radius_meters)}m)
                      </span>{" "}
                      {p.notify_on_enter && <span className="badge badge-green">Arrival</span>}{" "}
                      {p.notify_on_exit && <span className="badge badge-amber">Departure</span>}
                    </span>
                    <button
                      type="button"
                      className="danger"
                      disabled={savingPlaces}
                      onClick={() => handleRemovePlace(p.id)}
                      style={{ padding: "0.3rem 0.6rem", fontSize: "0.82rem" }}
                    >
                      <Trash2 size={14} />
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {hasAnyLocation && (
            <div className="card">
              <div className="desktop-only" style={{ overflowX: "auto" }}>
                <table className="table" style={{ width: "100%" }}>
                  <thead>
                    <tr>
                      <th>Device</th>
                      <th>Person</th>
                      <th>Last updated</th>
                      <th>Coordinates</th>
                      <th style={{ textAlign: "right" }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {locations.map((loc) => (
                      <tr key={loc.deviceId}>
                        <td><strong>{loc.name}</strong></td>
                        <td>
                          {loc.personName ? (
                            <span>{loc.personName}</span>
                          ) : (
                            <span style={{ color: "var(--muted)" }}>Unassigned</span>
                          )}
                        </td>
                        <td>
                          {loc.updatedAt ? (
                            <span style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
                              <Clock size={14} />
                              {formatRelative(loc.updatedAt)}
                            </span>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>
                          {loc.latitude && loc.longitude
                            ? `${loc.latitude.toFixed(5)}, ${loc.longitude.toFixed(5)}`
                            : "—"}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          {loc.latitude && loc.longitude && (
                            <a
                              href={`https://www.openstreetmap.org/?mlat=${loc.latitude}&mlon=${loc.longitude}&zoom=15`}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="button secondary"
                              style={{ padding: "0.35rem 0.6rem", fontSize: "0.85rem" }}
                            >
                              <Navigation size={14} />
                              Open in Maps
                            </a>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <ul className="list mobile-only">
                {locations.map((loc) => (
                  <li key={loc.deviceId} style={{ gap: "0.75rem" }}>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontWeight: 600 }}>
                        {loc.name}
                        {loc.personName && (
                          <span style={{ color: "var(--muted)", fontWeight: 400 }}> · {loc.personName}</span>
                        )}
                      </div>
                      <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: "0.2rem", display: "flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}>
                        <Clock size={12} />
                        <span>{loc.updatedAt ? formatRelative(loc.updatedAt) : "No timestamp"}</span>
                        {loc.latitude && loc.longitude ? (
                          <span>· {loc.latitude.toFixed(4)}, {loc.longitude.toFixed(4)}</span>
                        ) : null}
                      </div>
                    </div>
                    {loc.latitude && loc.longitude && (
                      <a
                        href={`https://www.openstreetmap.org/?mlat=${loc.latitude}&mlon=${loc.longitude}&zoom=15`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="button secondary"
                        style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem" }}
                      >
                        <Navigation size={13} />
                        Maps
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  );
}
