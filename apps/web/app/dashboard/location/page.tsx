"use client";

import { useCallback, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { MapPin, Navigation, Clock, RefreshCw } from "lucide-react";
import { api, Family } from "@/lib/api";
import { formatRelative } from "@/lib/format";
import type { LocationInfo } from "@/components/LocationMap";

const LocationMap = dynamic(() => import("@/components/LocationMap"), {
  ssr: false,
  loading: () => (
    <div style={{ height: "100%", display: "flex", alignItems: "center", justifyContent: "center", color: "var(--muted)" }}>
      Loading map…
    </div>
  ),
});

export default function LocationPage() {
  const [family, setFamily] = useState<Family | null>(null);
  const [locations, setLocations] = useState<LocationInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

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
      const locs: LocationInfo[] = fam.devices.map((device) => ({
        deviceId: device.id,
        name: device.name,
        latitude: device.last_location?.latitude || 0,
        longitude: device.last_location?.longitude || 0,
        updatedAt: device.last_location?.updated_at || null,
      }));
      setLocations(locs);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  const hasAnyLocation = locations.some((l) => l.latitude !== 0 || l.longitude !== 0);

  return (
    <div className="container">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem", marginBottom: "1rem" }}>
        <div>
          <h1 style={{ margin: 0 }}>Location</h1>
          <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
            Mobile devices report GPS location; Windows PCs without GPS fall back to approximate city-level IP location.
          </p>
        </div>
        <button type="button" className="secondary" onClick={load} style={{ padding: "0.45rem 0.8rem" }}>
          <RefreshCw size={15} />
          Refresh
        </button>
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}

      {!family || family.devices.length === 0 ? (
        <div className="card">
          <p style={{ color: "var(--muted)" }}>No devices paired yet. Pair a device to see its location.</p>
        </div>
      ) : !hasAnyLocation ? (
        <div className="card" style={{ maxWidth: 600 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginBottom: "0.5rem" }}>
            <MapPin size={24} style={{ color: "var(--muted)" }} />
            <h2 style={{ margin: 0 }}>No location data yet</h2>
          </div>
          <p style={{ color: "var(--muted)" }}>
            Location is only available when a device has GPS or Windows location services enabled and
            the SproutShield agent has permission to access it. Desktop PCs often do not report a
            precise location.
          </p>
        </div>
      ) : (
        <>
          <div className="card" style={{ height: 400, padding: 0, overflow: "hidden", marginBottom: "1rem" }}>
            <LocationMap locations={locations} />
          </div>

          <div className="card">
            <div className="desktop-only" style={{ overflowX: "auto" }}>
              <table className="table" style={{ width: "100%" }}>
                <thead>
                  <tr>
                    <th>Device</th>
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
                    <div style={{ fontWeight: 600 }}>{loc.name}</div>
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
        </>
      )}
    </div>
  );
}
