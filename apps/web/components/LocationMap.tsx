"use client";

import { useEffect, useRef } from "react";
import L from "leaflet";
import type { SavedPlace } from "@/lib/api";
import { formatRelative } from "@/lib/format";
import "leaflet/dist/leaflet.css";

export interface LocationInfo {
  deviceId: string;
  name: string;
  latitude: number;
  longitude: number;
  updatedAt: string | null;
}

const pinIcon = L.divIcon({
  className: "sproutshield-map-pin",
  html: `<div style="width:18px;height:18px;border-radius:50%;background:#0f766e;border:3px solid #ffffff;box-shadow:0 2px 6px rgba(0,0,0,0.35);"></div>`,
  iconSize: [18, 18],
  iconAnchor: [9, 9],
  popupAnchor: [0, -10],
});

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

interface LocationMapProps {
  locations: LocationInfo[];
  places?: SavedPlace[];
  onMapClick?: (latitude: number, longitude: number) => void;
}

export default function LocationMap({ locations, places = [], onMapClick }: LocationMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const onMapClickRef = useRef(onMapClick);
  onMapClickRef.current = onMapClick;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const valid = locations.filter((l) => l.latitude !== 0 || l.longitude !== 0);
    const center: [number, number] =
      valid.length > 0
        ? [valid[0].latitude, valid[0].longitude]
        : places.length > 0
        ? [places[0].latitude, places[0].longitude]
        : [51.505, -0.09];

    const map = L.map(container).setView(center, valid.length > 0 || places.length > 0 ? 13 : 4);

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);

    map.on("click", (e: L.LeafletMouseEvent) => {
      onMapClickRef.current?.(e.latlng.lat, e.latlng.lng);
    });

    const bounds: [number, number][] = [];
    for (const loc of valid) {
      const point: [number, number] = [loc.latitude, loc.longitude];
      bounds.push(point);
      const updated = loc.updatedAt ? formatRelative(loc.updatedAt) : "No timestamp";
      L.marker(point, { icon: pinIcon })
        .addTo(map)
        .bindPopup(`<strong>${escapeHtml(loc.name)}</strong><br/>${escapeHtml(updated)}`);
    }

    for (const place of places) {
      const point: [number, number] = [place.latitude, place.longitude];
      bounds.push(point);
      L.circle(point, {
        radius: place.radius_meters,
        color: "#0f766e",
        weight: 2,
        fillColor: "#14b8a6",
        fillOpacity: 0.14,
      })
        .addTo(map)
        .bindPopup(
          `<strong>${escapeHtml(place.name)}</strong><br/>Radius: ${Math.round(place.radius_meters)}m`
        );
    }

    if (bounds.length > 1) {
      map.fitBounds(bounds, { padding: [40, 40], maxZoom: 15 });
    }

    return () => {
      map.remove();
    };
  }, [locations, places]);

  return <div ref={containerRef} style={{ height: "100%", width: "100%", minHeight: 360 }} />;
}
