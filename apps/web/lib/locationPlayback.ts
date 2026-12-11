export const PLAYBACK_TICK_MS = 50;
export const PLAYBACK_SEGMENTS_PER_SECOND_AT_1X = 1;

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
