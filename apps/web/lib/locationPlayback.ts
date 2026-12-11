export const PLAYBACK_TICK_MS = 50;
export const PLAYBACK_SEGMENTS_PER_SECOND_AT_1X = 1;
export const PLAYBACK_STATIONARY_RADIUS_METERS = 25;

export type DistanceUnit = "km" | "mi";

const METERS_PER_MILE = 1609.344;
const FEET_PER_METER = 3.28084;

export function formatDistance(meters: number, unit: DistanceUnit): string {
  const safeMeters = Number.isFinite(meters) && meters > 0 ? meters : 0;
  if (unit === "mi") {
    const miles = safeMeters / METERS_PER_MILE;
    if (miles >= 0.1) {
      return `${miles.toFixed(1)} mi`;
    }
    return `${Math.round(safeMeters * FEET_PER_METER)} ft`;
  }
  if (safeMeters >= 1000) {
    return `${(safeMeters / 1000).toFixed(1)} km`;
  }
  return `${Math.round(safeMeters)} m`;
}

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

export interface PlaybackPointInput {
  latitude: number;
  longitude: number;
  timestamp: string;
  source?: string | null;
}

export function buildPlaybackStepTimestamps(
  devices: { points: PlaybackPointInput[] }[],
  stationaryRadiusMeters: number = PLAYBACK_STATIONARY_RADIUS_METERS
): number[] {
  const timestampSet = new Set<number>();

  for (const device of devices) {
    const valid = device.points
      .map((p) => ({
        latitude: p.latitude,
        longitude: p.longitude,
        ts: Date.parse(p.timestamp),
        isCheckIn: (p.source || "").toLowerCase() === "check_in",
      }))
      .filter((p) => Number.isFinite(p.ts));

    if (valid.length === 0) continue;

    let lastKept = valid[0];
    timestampSet.add(lastKept.ts);

    for (let i = 1; i < valid.length; i++) {
      const curr = valid[i];
      const isLast = i === valid.length - 1;
      const distFromLast = haversineMeters(lastKept.latitude, lastKept.longitude, curr.latitude, curr.longitude);
      const next = !isLast ? valid[i + 1] : null;
      const nextMovesAway =
        next !== null &&
        haversineMeters(lastKept.latitude, lastKept.longitude, next.latitude, next.longitude) >= stationaryRadiusMeters;

      if (isLast || curr.isCheckIn || distFromLast >= stationaryRadiusMeters || nextMovesAway) {
        timestampSet.add(curr.ts);
        lastKept = curr;
      }
    }
  }

  return Array.from(timestampSet).sort((a, b) => a - b);
}

export function timestampAtPlaybackProgress(stepTimestamps: number[], progress: number): number {
  if (stepTimestamps.length === 0) return 0;
  const maxIndex = stepTimestamps.length - 1;
  if (maxIndex <= 0) return stepTimestamps[0];

  const clamped = Math.min(maxIndex, Math.max(0, progress));
  const idx = Math.floor(clamped);
  if (idx >= maxIndex) {
    return stepTimestamps[maxIndex];
  }
  const frac = clamped - idx;
  const t0 = stepTimestamps[idx];
  const t1 = stepTimestamps[idx + 1];
  return Math.round(t0 + (t1 - t0) * frac);
}

export function playbackProgressFromTimestamp(stepTimestamps: number[], timestampMs: number): number {
  if (stepTimestamps.length <= 1) return 0;
  const maxIndex = stepTimestamps.length - 1;
  if (timestampMs <= stepTimestamps[0]) return 0;
  if (timestampMs >= stepTimestamps[maxIndex]) return maxIndex;

  let lo = 0;
  let hi = maxIndex;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (stepTimestamps[mid] <= timestampMs) lo = mid;
    else hi = mid;
  }

  const t0 = stepTimestamps[lo];
  const t1 = stepTimestamps[lo + 1];
  const span = Math.max(1, t1 - t0);
  return lo + (timestampMs - t0) / span;
}

export function advancePlaybackProgress(
  currentProgress: number,
  maxIndex: number,
  speed: number,
  tickMs: number = PLAYBACK_TICK_MS,
  segmentsPerSecondAt1x: number = PLAYBACK_SEGMENTS_PER_SECOND_AT_1X
): { progress: number; finished: boolean } {
  if (maxIndex <= 0) {
    return { progress: 0, finished: true };
  }
  const delta = (tickMs / 1000) * segmentsPerSecondAt1x * Math.max(0.1, speed);
  const next = currentProgress + delta;
  if (next >= maxIndex) {
    return { progress: maxIndex, finished: true };
  }
  return { progress: Math.max(0, next), finished: false };
}

export function getAdjacentPlaybackIndices(
  progress: number,
  maxIndex: number
): { prevIndex: number | null; nextIndex: number | null } {
  if (maxIndex <= 0) {
    return { prevIndex: null, nextIndex: null };
  }
  const clamped = Math.min(maxIndex, Math.max(0, progress));
  const eps = 1e-6;
  const prevIndex = clamped <= eps ? null : Math.max(0, Math.ceil(clamped - eps) - 1);
  const nextIndex = clamped >= maxIndex - eps ? null : Math.min(maxIndex, Math.floor(clamped + eps) + 1);
  return { prevIndex, nextIndex };
}
