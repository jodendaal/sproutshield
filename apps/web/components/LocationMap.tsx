"use client";

import { useEffect, useRef } from "react";
import L from "leaflet";
import type { DeviceLocationHistory, LocationHistoryPoint, LocationHistoryStop, SavedPlace } from "@/lib/api";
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
  precision?: string | null;
  accuracyMeters?: number | null;
  source?: string | null;
  locationServices?: "active" | "off" | "no_permission" | "unknown" | null;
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

export type HistoryViewMode = "route" | "points" | "heatmap";

export const DEVICE_COLORS = [
  "#0f766e", // teal
  "#4f46e5", // indigo
  "#d97706", // amber
  "#e11d48", // rose
  "#059669", // emerald
  "#7c3aed", // violet
  "#0284c7", // sky
  "#ea580c", // orange
];

export function getDeviceColor(deviceId: string, indexHint?: number): string {
  if (typeof indexHint === "number" && indexHint >= 0) {
    return DEVICE_COLORS[indexHint % DEVICE_COLORS.length];
  }
  let hash = 0;
  for (let i = 0; i < deviceId.length; i++) {
    hash = (hash * 31 + deviceId.charCodeAt(i)) >>> 0;
  }
  return DEVICE_COLORS[hash % DEVICE_COLORS.length];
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
  isDesktop: boolean,
  accentColor: string,
  dimmed = false
): L.DivIcon {
  const displayName = loc.personName?.trim() || loc.name;
  const initials = getInitials(displayName);
  const shortLabel = displayName.length > 14 ? `${displayName.slice(0, 13)}…` : displayName;
  const bg = isDesktop ? "#475569" : accentColor;
  const ring = isSelected
    ? "0 0 0 3px rgba(15,118,110,0.35), 0 3px 10px rgba(15,23,42,0.3)"
    : "0 2px 6px rgba(15,23,42,0.28)";
  const border = isSelected ? "#f59e0b" : "#ffffff";
  const opacity = dimmed ? "0.55" : "1";

  return L.divIcon({
    className: "sproutshield-device-pill",
    html: `<div style="opacity:${opacity};display:inline-flex;align-items:center;gap:5px;padding:3px 8px 3px 3px;border-radius:999px;background:#ffffff;border:2px solid ${border};box-shadow:${ring};white-space:nowrap;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
      <span style="width:20px;height:20px;border-radius:50%;background:${bg};color:#ffffff;font-size:10px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;">${escapeHtml(initials)}</span>
      <span style="font-size:11.5px;font-weight:600;color:#0f172a;line-height:1;">${escapeHtml(shortLabel)}</span>
    </div>`,
    iconSize: [0, 0],
    iconAnchor: [16, 14],
    popupAnchor: [0, -14],
  });
}

function createGroupPillIcon(items: { loc: LocationInfo; color: string }[]): L.DivIcon {
  const avatars = items
    .slice(0, 3)
    .map((item, idx) => {
      const displayName = item.loc.personName?.trim() || item.loc.name;
      const initials = getInitials(displayName);
      const marginLeft = idx === 0 ? "0" : "-7px";
      return `<span style="margin-left:${marginLeft};width:20px;height:20px;border-radius:50%;background:${item.color};color:#ffffff;font-size:9.5px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;border:1.5px solid #ffffff;flex-shrink:0;">${escapeHtml(initials)}</span>`;
    })
    .join("");
  const placeName = items.find((i) => i.loc.currentPlaceName)?.loc.currentPlaceName;
  const label = placeName ? `${items.length} at ${placeName}` : `${items.length} people`;

  return L.divIcon({
    className: "sproutshield-group-pill",
    html: `<div style="display:inline-flex;align-items:center;gap:6px;padding:3px 9px 3px 4px;border-radius:999px;background:#ffffff;border:2px solid #0f766e;box-shadow:0 3px 10px rgba(15,23,42,0.3);white-space:nowrap;cursor:pointer;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
      <span style="display:inline-flex;align-items:center;">${avatars}</span>
      <span style="font-size:11.5px;font-weight:700;color:#0f172a;line-height:1;">${escapeHtml(label)}</span>
    </div>`,
    iconSize: [0, 0],
    iconAnchor: [24, 14],
    popupAnchor: [0, -14],
  });
}

function createStopPinIcon(index: number, color: string, isSelected: boolean, isCheckIn: boolean): L.DivIcon {
  const bg = isCheckIn ? "#d97706" : color;
  const ring = isSelected ? "0 0 0 3px rgba(245,158,11,0.45), 0 3px 8px rgba(0,0,0,0.35)" : "0 2px 6px rgba(0,0,0,0.3)";
  return L.divIcon({
    className: "sproutshield-stop-pin",
    html: `<div style="width:24px;height:24px;border-radius:50%;background:${bg};color:#ffffff;border:2px solid #ffffff;box-shadow:${ring};display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">${
      isCheckIn ? "★" : index + 1
    }</div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
    popupAnchor: [0, -12],
  });
}

class CanvasHeatmapLayer extends L.Layer {
  private canvas: HTMLCanvasElement | null = null;
  private points: [number, number][] = [];

  constructor(points: [number, number][]) {
    super();
    this.points = points;
  }

  onAdd(map: L.Map): this {
    const canvas = L.DomUtil.create("canvas", "sproutshield-heatmap-canvas") as HTMLCanvasElement;
    canvas.style.position = "absolute";
    canvas.style.pointerEvents = "none";
    canvas.style.zIndex = "350";
    this.canvas = canvas;
    map.getPanes().overlayPane.appendChild(canvas);
    map.on("moveend zoomend resize", this.redraw, this);
    this.redraw();
    return this;
  }

  onRemove(map: L.Map): this {
    map.off("moveend zoomend resize", this.redraw, this);
    if (this.canvas && this.canvas.parentNode) {
      this.canvas.parentNode.removeChild(this.canvas);
    }
    this.canvas = null;
    return this;
  }

  private redraw = () => {
    const map = this._map;
    const canvas = this.canvas;
    if (!map || !canvas) return;

    const size = map.getSize();
    const topLeft = map.containerPointToLayerPoint([0, 0]);
    L.DomUtil.setPosition(canvas, topLeft);
    canvas.width = size.x;
    canvas.height = size.y;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, size.x, size.y);
    if (this.points.length === 0) return;

    const radius = 26;
    for (const [lat, lon] of this.points) {
      const pt = map.latLngToContainerPoint([lat, lon]);
      if (pt.x < -radius || pt.y < -radius || pt.x > size.x + radius || pt.y > size.y + radius) {
        continue;
      }
      const grad = ctx.createRadialGradient(pt.x, pt.y, 1, pt.x, pt.y, radius);
      grad.addColorStop(0, "rgba(15, 118, 110, 0.42)");
      grad.addColorStop(0.45, "rgba(20, 184, 166, 0.22)");
      grad.addColorStop(0.75, "rgba(245, 158, 11, 0.14)");
      grad.addColorStop(1, "rgba(245, 158, 11, 0)");
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, radius, 0, Math.PI * 2);
      ctx.fill();
    }
  };
}

export function interpolateDeviceAtTime(
  hist: DeviceLocationHistory,
  targetMs: number
): { latitude: number; longitude: number; placeName: string | null; dimmed: boolean } | null {
  const pts = hist.points;
  if (!pts || pts.length === 0) return null;

  // Check if inside a known stop window first
  for (const stop of hist.stops) {
    const s = Date.parse(stop.started_at);
    const e = Date.parse(stop.ended_at);
    if (targetMs >= s && targetMs <= e) {
      return {
        latitude: stop.latitude,
        longitude: stop.longitude,
        placeName: stop.place_name || null,
        dimmed: false,
      };
    }
  }

  const times = pts.map((p) => Date.parse(p.timestamp));
  if (targetMs <= times[0]) {
    return {
      latitude: pts[0].latitude,
      longitude: pts[0].longitude,
      placeName: pts[0].place_name || null,
      dimmed: times[0] - targetMs > 15 * 60 * 1000,
    };
  }
  const lastIdx = pts.length - 1;
  if (targetMs >= times[lastIdx]) {
    return {
      latitude: pts[lastIdx].latitude,
      longitude: pts[lastIdx].longitude,
      placeName: pts[lastIdx].place_name || null,
      dimmed: targetMs - times[lastIdx] > 15 * 60 * 1000,
    };
  }

  // Binary search for bracketing segment
  let lo = 0;
  let hi = lastIdx;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= targetMs) lo = mid;
    else hi = mid;
  }

  const t0 = times[lo];
  const t1 = times[hi];
  const span = Math.max(1, t1 - t0);
  const ratio = Math.min(1, Math.max(0, (targetMs - t0) / span));
  const p0 = pts[lo];
  const p1 = pts[hi];

  return {
    latitude: p0.latitude + (p1.latitude - p0.latitude) * ratio,
    longitude: p0.longitude + (p1.longitude - p0.longitude) * ratio,
    placeName: ratio < 0.5 ? p0.place_name || null : p1.place_name || null,
    dimmed: span > 45 * 60 * 1000,
  };
}

interface LocationMapProps {
  mode?: "live" | "history";
  locations: LocationInfo[];
  places?: SavedPlace[];
  draftPlace?: DraftPlacePreview | null;
  focusPoint?: MapFocusTarget | null;
  selectedDeviceId?: string | null;
  selectedPlaceId?: string | null;
  draftDraggable?: boolean;
  fitAllSeq?: number;
  historyDevices?: DeviceLocationHistory[];
  historyViewMode?: HistoryViewMode;
  selectedStopId?: string | null;
  playbackTimestampMs?: number | null;
  deviceColorMap?: Record<string, string>;
  onMapClick?: (latitude: number, longitude: number) => void;
  onDraftDragEnd?: (latitude: number, longitude: number) => void;
  onSelectStop?: (stop: LocationHistoryStop) => void;
}

interface PillRenderItem {
  loc: LocationInfo;
  color: string;
  isDesktop: boolean;
  isSelected: boolean;
  dimmed?: boolean;
  popupHtml: string;
}

export default function LocationMap({
  mode = "live",
  locations,
  places = [],
  draftPlace = null,
  focusPoint = null,
  selectedDeviceId = null,
  selectedPlaceId = null,
  draftDraggable = false,
  fitAllSeq = 0,
  historyDevices = [],
  historyViewMode = "route",
  selectedStopId = null,
  playbackTimestampMs = null,
  deviceColorMap = {},
  onMapClick,
  onDraftDragEnd,
  onSelectStop,
}: LocationMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const placesLayerRef = useRef<L.LayerGroup | null>(null);
  const historyLayerRef = useRef<L.LayerGroup | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);
  const draftLayerRef = useRef<L.LayerGroup | null>(null);
  const accuracyLayerRef = useRef<L.LayerGroup | null>(null);
  const draftCircleRef = useRef<L.Circle | null>(null);
  const heatmapLayerRef = useRef<CanvasHeatmapLayer | null>(null);

  const hasInitialFitRef = useRef(false);
  const hasUserFocusedRef = useRef(false);
  const lastModeRef = useRef<"live" | "history">(mode);
  const lastBoundsRef = useRef<[number, number][]>([]);
  const expandedClusterKeyRef = useRef<string | null>(null);
  const lastPannedPlaybackTsRef = useRef<number | null>(null);

  const onMapClickRef = useRef(onMapClick);
  onMapClickRef.current = onMapClick;
  const onDraftDragEndRef = useRef(onDraftDragEnd);
  onDraftDragEndRef.current = onDraftDragEnd;
  const onSelectStopRef = useRef(onSelectStop);
  onSelectStopRef.current = onSelectStop;

  const renderMarkersRef = useRef<() => void>(() => {});

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const map = L.map(container).setView([51.505, -0.09], 4);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);

    const placesLayer = L.layerGroup().addTo(map);
    const historyLayer = L.layerGroup().addTo(map);
    const accuracyLayer = L.layerGroup().addTo(map);
    const markersLayer = L.layerGroup().addTo(map);
    const draftLayer = L.layerGroup().addTo(map);

    map.on("click", (e: L.LeafletMouseEvent) => {
      if (expandedClusterKeyRef.current !== null) {
        expandedClusterKeyRef.current = null;
        renderMarkersRef.current();
      }
      onMapClickRef.current?.(e.latlng.lat, e.latlng.lng);
    });

    map.on("zoomend", () => {
      expandedClusterKeyRef.current = null;
      renderMarkersRef.current();
    });

    mapRef.current = map;
    placesLayerRef.current = placesLayer;
    historyLayerRef.current = historyLayer;
    accuracyLayerRef.current = accuracyLayer;
    markersLayerRef.current = markersLayer;
    draftLayerRef.current = draftLayer;
    hasInitialFitRef.current = false;

    return () => {
      map.remove();
      mapRef.current = null;
      placesLayerRef.current = null;
      historyLayerRef.current = null;
      accuracyLayerRef.current = null;
      markersLayerRef.current = null;
      draftLayerRef.current = null;
      draftCircleRef.current = null;
      heatmapLayerRef.current = null;
    };
  }, []);

  // Helper: render device pills with screen-space collision clustering (2-3 auto-fan, 4+ group pill + spiderfy)
  const drawClusteredDevicePills = (map: L.Map, markersLayer: L.LayerGroup, items: PillRenderItem[]) => {
    markersLayer.clearLayers();
    if (items.length === 0) return;

    const projected = items.map((item) => ({
      item,
      pt: map.latLngToLayerPoint([item.loc.latitude, item.loc.longitude]),
    }));

    const visited = new Array(projected.length).fill(false);
    const clusters: typeof projected[] = [];

    for (let i = 0; i < projected.length; i++) {
      if (visited[i]) continue;
      visited[i] = true;
      const cluster = [projected[i]];
      let changed = true;
      while (changed) {
        changed = false;
        for (let j = 0; j < projected.length; j++) {
          if (visited[j]) continue;
          const collides = cluster.some(
            (c) => Math.abs(c.pt.x - projected[j].pt.x) < 78 && Math.abs(c.pt.y - projected[j].pt.y) < 30
          );
          if (collides) {
            visited[j] = true;
            cluster.push(projected[j]);
            changed = true;
          }
        }
      }
      clusters.push(cluster);
    }

    for (const cluster of clusters) {
      if (cluster.length === 1) {
        const { item } = cluster[0];
        L.marker([item.loc.latitude, item.loc.longitude], {
          icon: createDevicePillIcon(item.loc, item.isSelected, item.isDesktop, item.color, item.dimmed),
          zIndexOffset: item.isSelected ? 500 : 120,
        })
          .addTo(markersLayer)
          .bindPopup(item.popupHtml);
        continue;
      }

      const clusterKey = cluster
        .map((c) => c.item.loc.deviceId)
        .sort()
        .join("|");
      const centerX = cluster.reduce((sum, c) => sum + c.pt.x, 0) / cluster.length;
      const centerY = cluster.reduce((sum, c) => sum + c.pt.y, 0) / cluster.length;

      // 4+ co-located devices: combined group pill unless spiderfied by click
      if (cluster.length >= 4 && expandedClusterKeyRef.current !== clusterKey) {
        const centerLatLng = map.layerPointToLatLng(L.point(centerX, centerY));
        const groupMarker = L.marker(centerLatLng, {
          icon: createGroupPillIcon(cluster.map((c) => ({ loc: c.item.loc, color: c.item.color }))),
          zIndexOffset: 200,
        }).addTo(markersLayer);

        groupMarker.on("click", (e: L.LeafletMouseEvent) => {
          L.DomEvent.stopPropagation(e);
          expandedClusterKeyRef.current = clusterKey;
          drawClusteredDevicePills(map, markersLayer, items);
        });
        continue;
      }

      // 2-3 devices (auto-fan) OR expanded 4+ cluster (spiderfy) in pixel space
      const count = cluster.length;
      const radiusPx = count === 2 ? 32 : count === 3 ? 42 : 58;
      cluster.forEach((entry, idx) => {
        const { item } = entry;
        const trueLatLng: [number, number] = [item.loc.latitude, item.loc.longitude];

        // Anchor dot at true GPS coordinate
        L.circleMarker(trueLatLng, {
          radius: 4.5,
          color: "#ffffff",
          weight: 1.5,
          fillColor: item.color,
          fillOpacity: 0.95,
        }).addTo(markersLayer);

        const angle = count === 2 ? (idx === 0 ? -Math.PI / 2 : Math.PI / 2) : (2 * Math.PI * idx) / count - Math.PI / 2;
        const offsetPt = L.point(
          centerX + radiusPx * Math.cos(angle) * (count === 2 ? 0.55 : 1.15),
          centerY + radiusPx * Math.sin(angle)
        );
        const offsetLatLng = map.layerPointToLatLng(offsetPt);

        // Leader line from true GPS fix to fanned pill
        L.polyline([trueLatLng, offsetLatLng], {
          color: item.color,
          weight: 1.5,
          opacity: 0.65,
          dashArray: "3 3",
        }).addTo(markersLayer);

        L.marker(offsetLatLng, {
          icon: createDevicePillIcon(item.loc, item.isSelected, item.isDesktop, item.color, item.dimmed),
          zIndexOffset: item.isSelected ? 500 : 250 + idx,
        })
          .addTo(markersLayer)
          .bindPopup(item.popupHtml);
      });
    }
  };

  useEffect(() => {
    const map = mapRef.current;
    const placesLayer = placesLayerRef.current;
    const historyLayer = historyLayerRef.current;
    const accuracyLayer = accuracyLayerRef.current;
    const markersLayer = markersLayerRef.current;
    if (!map || !placesLayer || !historyLayer || !accuracyLayer || !markersLayer) return;

    if (lastModeRef.current !== mode) {
      lastModeRef.current = mode;
      hasInitialFitRef.current = false;
      hasUserFocusedRef.current = false;
    }

    placesLayer.clearLayers();
    historyLayer.clearLayers();
    accuracyLayer.clearLayers();
    if (heatmapLayerRef.current) {
      map.removeLayer(heatmapLayerRef.current);
      heatmapLayerRef.current = null;
    }

    const bounds: [number, number][] = [];

    // 1. Saved Places circles
    for (const place of places) {
      const point: [number, number] = [place.latitude, place.longitude];
      if (mode === "live") bounds.push(point);
      const isSelected = selectedPlaceId === place.id;
      const circle = L.circle(point, {
        radius: place.radius_meters,
        color: isSelected ? "#0d9488" : "#0f766e",
        weight: isSelected ? 3 : 2,
        fillColor: "#14b8a6",
        fillOpacity: isSelected ? 0.22 : 0.11,
      })
        .addTo(placesLayer)
        .bindPopup(`<strong>${escapeHtml(place.name)}</strong><br/>Radius: ${Math.round(place.radius_meters)}m`);
      circle.bindTooltip(`${place.name} · ${Math.round(place.radius_meters)}m`, {
        direction: "center",
        opacity: 0.9,
      });
    }

    // 2. Live vs History rendering
    let pillItems: PillRenderItem[] = [];

    if (mode === "live") {
      const valid = locations.filter((l) => l.latitude !== 0 || l.longitude !== 0);
      pillItems = valid.map((loc, idx) => {
        bounds.push([loc.latitude, loc.longitude]);
        const isDesktop = (loc.platform || "").toLowerCase() === "windows";
        const isSelected = selectedDeviceId === loc.deviceId;
        const updated = loc.updatedAt ? formatRelative(loc.updatedAt) : "No timestamp";
        const precisionText =
          loc.precision === "ip"
            ? "Approx. (IP)"
            : loc.precision === "approximate" && loc.accuracyMeters
            ? `Approx. (±${Math.round(loc.accuracyMeters)}m)`
            : loc.precision === "precise"
            ? "Precise GPS"
            : isDesktop
            ? "Approx. (IP)"
            : loc.currentPlaceName
            ? `At ${loc.currentPlaceName}`
            : "Away";
        const baseStatusLine =
          isDesktop || loc.precision === "ip"
            ? "Approx. (IP)"
            : loc.currentPlaceName
            ? `At ${loc.currentPlaceName}`
            : precisionText;
        const locationOffNote =
          !isDesktop && loc.locationServices === "off"
            ? "Location off on device"
            : !isDesktop && loc.locationServices === "no_permission"
            ? "Location permission off"
            : null;
        const statusLine = locationOffNote ? `${locationOffNote} · Last: ${baseStatusLine}` : baseStatusLine;
        const popupHtml = loc.personName
          ? `<strong>${escapeHtml(loc.personName)}</strong> <span style="color:#6b7280">(${escapeHtml(loc.name)})</span><br/>${escapeHtml(statusLine)} · ${escapeHtml(updated)}`
          : `<strong>${escapeHtml(loc.name)}</strong><br/>${escapeHtml(statusLine)} · ${escapeHtml(updated)}`;

        return {
          loc,
          color: deviceColorMap[loc.deviceId] || getDeviceColor(loc.deviceId, idx),
          isDesktop,
          isSelected,
          popupHtml,
        };
      });
    } else {
      const heatPoints: [number, number][] = [];

      historyDevices.forEach((devHist, devIdx) => {
        const color = deviceColorMap[devHist.device_id] || getDeviceColor(devHist.device_id, devIdx);
        const pts = devHist.points || [];

        for (const p of pts) {
          bounds.push([p.latitude, p.longitude]);
          heatPoints.push([p.latitude, p.longitude]);
        }

        if (historyViewMode === "route" && pts.length > 0) {
          // Split segments across >45 minute offline gaps
          let solidSegment: [number, number][] = [[pts[0].latitude, pts[0].longitude]];
          for (let i = 1; i < pts.length; i++) {
            const prev = pts[i - 1];
            const curr = pts[i];
            const gapMs = Date.parse(curr.timestamp) - Date.parse(prev.timestamp);
            const currCoord: [number, number] = [curr.latitude, curr.longitude];
            if (gapMs > 45 * 60 * 1000) {
              if (solidSegment.length > 1) {
                L.polyline(solidSegment, { color, weight: 3.5, opacity: 0.82 }).addTo(historyLayer);
              }
              L.polyline([[prev.latitude, prev.longitude], currCoord], {
                color: "#94a3b8",
                weight: 2.5,
                opacity: 0.7,
                dashArray: "6 6",
              }).addTo(historyLayer);
              solidSegment = [currCoord];
            } else {
              solidSegment.push(currCoord);
            }
          }
          if (solidSegment.length > 1) {
            L.polyline(solidSegment, { color, weight: 3.5, opacity: 0.82 }).addTo(historyLayer);
          }

          // Numbered stops & check-ins
          devHist.stops.forEach((stop, stopIdx) => {
            const isStopSelected = selectedStopId === stop.id;
            const label = stop.place_name || `Stop ${stopIdx + 1}`;
            const mins = Math.max(1, Math.round(stop.duration_seconds / 60));
            const timeStr = new Date(stop.started_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
            const notesHtml =
              stop.check_in_notes.length > 0
                ? `<br/><span style="color:#92400e;">“${escapeHtml(stop.check_in_notes[0])}”</span>`
                : "";
            const marker = L.marker([stop.latitude, stop.longitude], {
              icon: createStopPinIcon(stopIdx, color, isStopSelected, stop.has_check_in),
              zIndexOffset: isStopSelected ? 450 : 180,
            })
              .addTo(historyLayer)
              .bindPopup(
                `<strong>${escapeHtml(label)}</strong> (${escapeHtml(devHist.person_name || devHist.device_name)})<br/>${timeStr} · ${mins}m${notesHtml}`
              );
            marker.on("click", () => {
              onSelectStopRef.current?.(stop);
            });
          });
        }

        if (historyViewMode === "points") {
          const formatPointPopup = (p: LocationHistoryPoint) => {
            const t = new Date(p.timestamp).toLocaleString([], {
              month: "short",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            });
            const precLabel =
              p.precision === "approximate"
                ? `Approx.${p.accuracy_meters ? ` (±${Math.round(p.accuracy_meters)}m)` : ""}`
                : p.precision === "precise"
                ? `Precise GPS${p.accuracy_meters ? ` (±${Math.round(p.accuracy_meters)}m)` : ""}`
                : p.precision;
            return `<strong>${escapeHtml(devHist.person_name || devHist.device_name)}</strong><br/>${escapeHtml(t)} · ${escapeHtml(precLabel)}${
              p.note ? `<br/>“${escapeHtml(p.note)}”` : ""
            }`;
          };

          for (const p of pts) {
            const isApprox = p.precision === "approximate";
            const isCheckIn = p.source === "check_in";
            const cm = L.circleMarker([p.latitude, p.longitude], {
              radius: isCheckIn ? 7 : 5,
              color: isCheckIn ? "#d97706" : color,
              weight: isApprox ? 2 : 1.5,
              dashArray: isApprox ? "2 2" : undefined,
              fillColor: isApprox ? "#ffffff" : isCheckIn ? "#f59e0b" : color,
              fillOpacity: isApprox ? 0.85 : 0.9,
            })
              .addTo(historyLayer)
              .bindPopup(formatPointPopup(p));

            cm.on("click", () => {
              accuracyLayer.clearLayers();
              if (p.accuracy_meters && p.accuracy_meters > 0) {
                L.circle([p.latitude, p.longitude], {
                  radius: p.accuracy_meters,
                  color,
                  weight: 1.5,
                  dashArray: "4 4",
                  fillColor: color,
                  fillOpacity: 0.08,
                }).addTo(accuracyLayer);
              }
            });
          }
        }

        // Static history layers only; playback markers are rendered in a dedicated effect below.
      });

      if (historyViewMode === "heatmap" && heatPoints.length > 0) {
        const layer = new CanvasHeatmapLayer(heatPoints);
        layer.addTo(map);
        heatmapLayerRef.current = layer;
      }
    }

    if (mode === "live") {
      renderMarkersRef.current = () => {
        drawClusteredDevicePills(map, markersLayer, pillItems);
      };
      renderMarkersRef.current();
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
  }, [
    mode,
    locations,
    places,
    selectedDeviceId,
    selectedPlaceId,
    historyDevices,
    historyViewMode,
    selectedStopId,
    deviceColorMap,
  ]);

  useEffect(() => {
    const map = mapRef.current;
    const markersLayer = markersLayerRef.current;
    if (!map || !markersLayer || mode !== "history") return;

    if (playbackTimestampMs == null) {
      markersLayer.clearLayers();
      renderMarkersRef.current = () => {
        markersLayer.clearLayers();
      };
      return;
    }

    const pillItems: PillRenderItem[] = [];
    historyDevices.forEach((devHist, devIdx) => {
      const interp = interpolateDeviceAtTime(devHist, playbackTimestampMs);
      if (!interp) return;
      const color = deviceColorMap[devHist.device_id] || getDeviceColor(devHist.device_id, devIdx);
      const displayName = devHist.person_name || devHist.device_name;
      pillItems.push({
        loc: {
          deviceId: devHist.device_id,
          name: devHist.device_name,
          personName: devHist.person_name,
          platform: devHist.platform,
          currentPlaceName: interp.placeName,
          latitude: interp.latitude,
          longitude: interp.longitude,
          updatedAt: new Date(playbackTimestampMs).toISOString(),
        },
        color,
        isDesktop: (devHist.platform || "").toLowerCase() === "windows",
        isSelected: true,
        dimmed: interp.dimmed,
        popupHtml: `<strong>${escapeHtml(displayName)}</strong><br/>${
          interp.placeName ? `At ${escapeHtml(interp.placeName)}` : "In transit"
        }`,
      });
    });

    renderMarkersRef.current = () => {
      drawClusteredDevicePills(map, markersLayer, pillItems);
    };
    renderMarkersRef.current();
  }, [mode, historyDevices, playbackTimestampMs, deviceColorMap]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (mode !== "history" || playbackTimestampMs == null) {
      lastPannedPlaybackTsRef.current = null;
      return;
    }

    if (lastPannedPlaybackTsRef.current === playbackTimestampMs) {
      return;
    }

    let target: { latitude: number; longitude: number } | null = null;

    if (selectedDeviceId) {
      const selectedDev = historyDevices.find((d) => d.device_id === selectedDeviceId);
      if (selectedDev) {
        const interp = interpolateDeviceAtTime(selectedDev, playbackTimestampMs);
        if (interp) target = interp;
      }
    }

    if (!target) {
      const exactDev = historyDevices.find((d) =>
        d.points.some((p) => Date.parse(p.timestamp) === playbackTimestampMs)
      );
      if (exactDev) {
        const interp = interpolateDeviceAtTime(exactDev, playbackTimestampMs);
        if (interp) target = interp;
      }
    }

    if (!target) {
      let fallback: { latitude: number; longitude: number } | null = null;
      for (const dev of historyDevices) {
        const interp = interpolateDeviceAtTime(dev, playbackTimestampMs);
        if (!interp) continue;
        if (!interp.dimmed) {
          target = interp;
          break;
        }
        if (!fallback) fallback = interp;
      }
      if (!target) target = fallback;
    }

    if (target) {
      lastPannedPlaybackTsRef.current = playbackTimestampMs;
      const latLng: [number, number] = [target.latitude, target.longitude];
      if (!map.getBounds().pad(-0.18).contains(latLng)) {
        map.panTo(latLng, { animate: true, duration: 0.25 });
      }
    }
  }, [mode, playbackTimestampMs, historyDevices, selectedDeviceId]);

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
      marker.on("dragend", () => {
        const latlng = marker.getLatLng();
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
