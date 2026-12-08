"use client";

import { useEffect, useRef } from "react";
import L from "leaflet";
import type { SavedPlace } from "@/lib/api";
import { formatRelative } from "@/lib/format";
import "leaflet/dist/leaflet.css";

export interface LocationInfo {
  deviceId: string;
  name: string;
  personName?: string | null;
  latitude: number;
  longitude: number;
  updatedAt: string | null;
}

export interface DraftPlacePreview {
  latitude: number;
  longitude: number;
  radiusMeters: number;
  name?: string;
}

export interface MapFocusTarget {
  latitude: number;
  longitude: number;
  zoom?: number;
  seq: number;
}

const pinIcon = L.divIcon({
  className: "sproutshield-map-pin",
  html: `<div style="width:18px;height:18px;border-radius:50%;background:#0f766e;border:3px solid #ffffff;box-shadow:0 2px 6px rgba(0,0,0,0.35);"></div>`,
  iconSize: [18, 18],
  iconAnchor: [9, 9],
  popupAnchor: [0, -10],
});

const draftPinIcon = L.divIcon({
  className: "sproutshield-draft-pin",
  html: `<div style="width:18px;height:18px;border-radius:50%;background:#d97706;border:3px solid #ffffff;box-shadow:0 2px 6px rgba(0,0,0,0.35);"></div>`,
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
  draftPlace?: DraftPlacePreview | null;
  focusPoint?: MapFocusTarget | null;
  onMapClick?: (latitude: number, longitude: number) => void;
}

export default function LocationMap({
  locations,
  places = [],
  draftPlace = null,
  focusPoint = null,
  onMapClick,
}: LocationMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const draftLayerRef = useRef<L.LayerGroup | null>(null);
  const hasInitialFitRef = useRef(false);
  const hasUserFocusedRef = useRef(false);
  const onMapClickRef = useRef(onMapClick);
  onMapClickRef.current = onMapClick;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const map = L.map(container).setView([51.505, -0.09], 4);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);

    const markersLayer = L.layerGroup().addTo(map);
    const draftLayer = L.layerGroup().addTo(map);

    map.on("click", (e: L.LeafletMouseEvent) => {
      onMapClickRef.current?.(e.latlng.lat, e.latlng.lng);
    });

    mapRef.current = map;
    markersLayerRef.current = markersLayer;
    draftLayerRef.current = draftLayer;
    hasInitialFitRef.current = false;

    return () => {
      map.remove();
      mapRef.current = null;
      markersLayerRef.current = null;
      draftLayerRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const markersLayer = markersLayerRef.current;
    if (!map || !markersLayer) return;

    markersLayer.clearLayers();

    const valid = locations.filter((l) => l.latitude !== 0 || l.longitude !== 0);
    const bounds: [number, number][] = [];

    for (const loc of valid) {
      const point: [number, number] = [loc.latitude, loc.longitude];
      bounds.push(point);
      const updated = loc.updatedAt ? formatRelative(loc.updatedAt) : "No timestamp";
      const tooltipText = loc.personName ? `${loc.personName} (${loc.name})` : loc.name;
      const popupHtml = loc.personName
        ? `<strong>${escapeHtml(loc.personName)}</strong> <span style="color:#6b7280">(${escapeHtml(loc.name)})</span><br/>${escapeHtml(updated)}`
        : `<strong>${escapeHtml(loc.name)}</strong><br/>${escapeHtml(updated)}`;
      L.marker(point, { icon: pinIcon })
        .addTo(markersLayer)
        .bindTooltip(tooltipText, { direction: "top", offset: [0, -10] })
        .bindPopup(popupHtml);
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
        .addTo(markersLayer)
        .bindPopup(
          `<strong>${escapeHtml(place.name)}</strong><br/>Radius: ${Math.round(place.radius_meters)}m`
        );
    }

    if (!hasInitialFitRef.current && !hasUserFocusedRef.current && bounds.length > 0) {
      hasInitialFitRef.current = true;
      if (bounds.length === 1) {
        map.setView(bounds[0], 13);
      } else {
        map.fitBounds(bounds, { padding: [40, 40], maxZoom: 15 });
      }
    }
  }, [locations, places]);

  useEffect(() => {
    const draftLayer = draftLayerRef.current;
    if (!draftLayer) return;

    draftLayer.clearLayers();
    if (!draftPlace || !Number.isFinite(draftPlace.latitude) || !Number.isFinite(draftPlace.longitude)) {
      return;
    }

    const point: [number, number] = [draftPlace.latitude, draftPlace.longitude];
    const label = draftPlace.name ? escapeHtml(draftPlace.name) : "Selected location";
    const radiusText = `${Math.round(draftPlace.radiusMeters)}m preview`;

    L.circle(point, {
      radius: draftPlace.radiusMeters,
      color: "#d97706",
      weight: 2,
      dashArray: "6 4",
      fillColor: "#f59e0b",
      fillOpacity: 0.12,
    }).addTo(draftLayer);

    L.marker(point, { icon: draftPinIcon })
      .addTo(draftLayer)
      .bindPopup(`<strong>${label}</strong><br/>${escapeHtml(radiusText)}`);
  }, [draftPlace]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusPoint) return;

    hasUserFocusedRef.current = true;
    map.setView([focusPoint.latitude, focusPoint.longitude], focusPoint.zoom ?? 16, { animate: true });
  }, [focusPoint]);

  return <div ref={containerRef} style={{ height: "100%", width: "100%", minHeight: 360 }} />;
}
