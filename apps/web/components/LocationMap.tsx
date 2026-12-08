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
  platform?: string;
  currentPlaceName?: string | null;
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

const draftPinIcon = L.divIcon({
  className: "sproutshield-draft-pin",
  html: `<div style="width:20px;height:20px;border-radius:50%;background:#d97706;border:3px solid #ffffff;box-shadow:0 2px 8px rgba(0,0,0,0.4);"></div>`,
  iconSize: [20, 20],
  iconAnchor: [10, 10],
  popupAnchor: [0, -10],
});

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getInitials(label: string): string {
  const parts = label.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
}

function createDevicePillIcon(
  loc: LocationInfo,
  isSelected: boolean,
  isDesktop: boolean
): L.DivIcon {
  const displayName = loc.personName?.trim() || loc.name;
  const initials = getInitials(displayName);
  const shortLabel = displayName.length > 14 ? `${displayName.slice(0, 13)}…` : displayName;
  const bg = isDesktop ? "#475569" : "#0f766e";
  const ring = isSelected ? "0 0 0 3px rgba(15,118,110,0.35), 0 3px 10px rgba(15,23,42,0.3)" : "0 2px 6px rgba(15,23,42,0.28)";
  const border = isSelected ? "#f59e0b" : "#ffffff";

  return L.divIcon({
    className: "sproutshield-device-pill",
    html: `<div style="display:inline-flex;align-items:center;gap:5px;padding:3px 8px 3px 3px;border-radius:999px;background:#ffffff;border:2px solid ${border};box-shadow:${ring};white-space:nowrap;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
      <span style="width:20px;height:20px;border-radius:50%;background:${bg};color:#ffffff;font-size:10px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;">${escapeHtml(initials)}</span>
      <span style="font-size:11.5px;font-weight:600;color:#0f172a;line-height:1;">${escapeHtml(shortLabel)}</span>
    </div>`,
    iconSize: [0, 0],
    iconAnchor: [16, 14],
    popupAnchor: [0, -14],
  });
}

interface LocationMapProps {
  locations: LocationInfo[];
  places?: SavedPlace[];
  draftPlace?: DraftPlacePreview | null;
  focusPoint?: MapFocusTarget | null;
  selectedDeviceId?: string | null;
  selectedPlaceId?: string | null;
  draftDraggable?: boolean;
  fitAllSeq?: number;
  onMapClick?: (latitude: number, longitude: number) => void;
  onDraftDragEnd?: (latitude: number, longitude: number) => void;
}

export default function LocationMap({
  locations,
  places = [],
  draftPlace = null,
  focusPoint = null,
  selectedDeviceId = null,
  selectedPlaceId = null,
  draftDraggable = false,
  fitAllSeq = 0,
  onMapClick,
  onDraftDragEnd,
}: LocationMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const draftLayerRef = useRef<L.LayerGroup | null>(null);
  const draftCircleRef = useRef<L.Circle | null>(null);
  const hasInitialFitRef = useRef(false);
  const hasUserFocusedRef = useRef(false);
  const lastBoundsRef = useRef<[number, number][]>([]);
  const onMapClickRef = useRef(onMapClick);
  onMapClickRef.current = onMapClick;
  const onDraftDragEndRef = useRef(onDraftDragEnd);
  onDraftDragEndRef.current = onDraftDragEnd;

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
      draftCircleRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const markersLayer = markersLayerRef.current;
    if (!map || !markersLayer) return;

    markersLayer.clearLayers();

    const valid = locations.filter((l) => l.latitude !== 0 || l.longitude !== 0);
    const bounds: [number, number][] = [];

    // Group devices sharing identical coordinates so pins fan out slightly and remain clickable.
    const coordCounts = new Map<string, number>();
    const coordSeen = new Map<string, number>();
    for (const loc of valid) {
      const key = `${loc.latitude.toFixed(5)},${loc.longitude.toFixed(5)}`;
      coordCounts.set(key, (coordCounts.get(key) ?? 0) + 1);
    }

    for (const place of places) {
      const point: [number, number] = [place.latitude, place.longitude];
      bounds.push(point);
      const isSelected = selectedPlaceId === place.id;
      const circle = L.circle(point, {
        radius: place.radius_meters,
        color: isSelected ? "#0d9488" : "#0f766e",
        weight: isSelected ? 3 : 2,
        fillColor: "#14b8a6",
        fillOpacity: isSelected ? 0.22 : 0.13,
      })
        .addTo(markersLayer)
        .bindPopup(
          `<strong>${escapeHtml(place.name)}</strong><br/>Radius: ${Math.round(place.radius_meters)}m`
        );
      circle.bindTooltip(`${place.name} · ${Math.round(place.radius_meters)}m`, {
        direction: "center",
        opacity: 0.9,
      });
    }

    for (const loc of valid) {
      const key = `${loc.latitude.toFixed(5)},${loc.longitude.toFixed(5)}`;
      const totalAtCoord = coordCounts.get(key) ?? 1;
      const idx = coordSeen.get(key) ?? 0;
      coordSeen.set(key, idx + 1);

      let lat = loc.latitude;
      let lon = loc.longitude;
      if (totalAtCoord > 1) {
        const angle = (2 * Math.PI * idx) / totalAtCoord;
        lat += 0.00018 * Math.sin(angle);
        lon += 0.00024 * Math.cos(angle);
      }

      const point: [number, number] = [lat, lon];
      bounds.push([loc.latitude, loc.longitude]);

      const isDesktop = (loc.platform || "").toLowerCase() === "windows";
      const isSelected = selectedDeviceId === loc.deviceId;
      const updated = loc.updatedAt ? formatRelative(loc.updatedAt) : "No timestamp";
      const statusLine = isDesktop
        ? "Approx. (IP)"
        : loc.currentPlaceName
        ? `At ${loc.currentPlaceName}`
        : "Away";

      const popupHtml = loc.personName
        ? `<strong>${escapeHtml(loc.personName)}</strong> <span style="color:#6b7280">(${escapeHtml(loc.name)})</span><br/>${escapeHtml(statusLine)} · ${escapeHtml(updated)}`
        : `<strong>${escapeHtml(loc.name)}</strong><br/>${escapeHtml(statusLine)} · ${escapeHtml(updated)}`;

      L.marker(point, {
        icon: createDevicePillIcon(loc, isSelected, isDesktop),
        zIndexOffset: isSelected ? 500 : 100,
      })
        .addTo(markersLayer)
        .bindPopup(popupHtml);
    }

    lastBoundsRef.current = bounds;

    if (!hasInitialFitRef.current && !hasUserFocusedRef.current && bounds.length > 0) {
      hasInitialFitRef.current = true;
      if (bounds.length === 1) {
        map.setView(bounds[0], 14);
      } else {
        map.fitBounds(bounds, { padding: [48, 48], maxZoom: 15 });
      }
    }
  }, [locations, places, selectedDeviceId, selectedPlaceId]);

  useEffect(() => {
    const draftLayer = draftLayerRef.current;
    if (!draftLayer) return;

    draftLayer.clearLayers();
    draftCircleRef.current = null;
    if (!draftPlace || !Number.isFinite(draftPlace.latitude) || !Number.isFinite(draftPlace.longitude)) {
      return;
    }

    const point: [number, number] = [draftPlace.latitude, draftPlace.longitude];
    const label = draftPlace.name ? escapeHtml(draftPlace.name) : "Selected location";
    const radiusText = `${Math.round(draftPlace.radiusMeters)}m radius`;

    const circle = L.circle(point, {
      radius: draftPlace.radiusMeters,
      color: "#d97706",
      weight: 2,
      dashArray: "6 4",
      fillColor: "#f59e0b",
      fillOpacity: 0.14,
    }).addTo(draftLayer);
    draftCircleRef.current = circle;

    const marker = L.marker(point, {
      icon: draftPinIcon,
      draggable: draftDraggable,
      zIndexOffset: 800,
    })
      .addTo(draftLayer)
      .bindPopup(`<strong>${label}</strong><br/>${escapeHtml(radiusText)}`);

    if (draftDraggable) {
      marker.on("drag", (e: L.LeafletEvent) => {
        const latlng = (e.target as L.Marker).getLatLng();
        draftCircleRef.current?.setLatLng(latlng);
      });
      marker.on("dragend", (e: L.LeafletEvent) => {
        const latlng = (e.target as L.Marker).getLatLng();
        onDraftDragEndRef.current?.(latlng.lat, latlng.lng);
      });
    }
  }, [draftPlace, draftDraggable]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusPoint) return;

    hasUserFocusedRef.current = true;
    map.setView([focusPoint.latitude, focusPoint.longitude], focusPoint.zoom ?? 16, { animate: true });
  }, [focusPoint]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || fitAllSeq <= 0) return;

    const bounds = lastBoundsRef.current;
    if (bounds.length === 1) {
      map.setView(bounds[0], 14, { animate: true });
    } else if (bounds.length > 1) {
      map.fitBounds(bounds, { padding: [48, 48], maxZoom: 15, animate: true });
    }
  }, [fitAllSeq]);

  return <div ref={containerRef} style={{ height: "100%", width: "100%", minHeight: 360 }} />;
}
