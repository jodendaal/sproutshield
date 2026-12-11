"use client";

import { FastForward, Pause, Play, RotateCcw, SkipBack, SkipForward } from "lucide-react";
import { playbackProgressFromTimestamp } from "@/lib/locationPlayback";

export interface PlaybackMarkerTick {
  timestampMs: number;
  label: string;
  isCheckIn?: boolean;
}

export interface ActivePlaybackLabel {
  deviceId: string;
  name: string;
  color: string;
  place?: string | null;
}

interface LocationPlaybackBarProps {
  minTs: number;
  maxTs: number;
  currentTs: number;
  stepTimestamps: number[];
  progress: number;
  isPlaying: boolean;
  speed: number;
  ticks?: PlaybackMarkerTick[];
  activeLabels?: ActivePlaybackLabel[];
  onPlayPause: () => void;
  onSeekProgress: (progress: number) => void;
  onSpeedChange: (speed: number) => void;
  onReset: () => void;
  onStepPrev?: () => void;
  onStepNext?: () => void;
  canStepPrev?: boolean;
  canStepNext?: boolean;
}

const SPEEDS = [0.5, 1, 2, 5, 10];

function formatPlaybackTime(ts: number, spansMultipleDays: boolean): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "—";
  if (spansMultipleDays) {
    return d.toLocaleString([], {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export default function LocationPlaybackBar({
  minTs,
  maxTs,
  currentTs,
  stepTimestamps,
  progress,
  isPlaying,
  speed,
  ticks = [],
  activeLabels = [],
  onPlayPause,
  onSeekProgress,
  onSpeedChange,
  onReset,
  onStepPrev,
  onStepNext,
  canStepPrev = false,
  canStepNext = false,
}: LocationPlaybackBarProps) {
  const span = Math.max(1, maxTs - minTs);
  const spansMultipleDays = span > 24 * 60 * 60 * 1000;
  const clampedTs = Math.min(maxTs, Math.max(minTs, currentTs));
  const maxIndex = Math.max(1, stepTimestamps.length - 1);
  const clampedProgress = Math.min(maxIndex, Math.max(0, progress));
  const sliderStep = Math.max(0.005, Math.min(0.02, maxIndex / 500));

  function cycleSpeed() {
    const idx = SPEEDS.indexOf(speed);
    const next = SPEEDS[(idx + 1) % SPEEDS.length];
    onSpeedChange(next);
  }

  return (
    <div
      style={{
        position: "absolute",
        bottom: "0.75rem",
        left: "0.75rem",
        right: "0.75rem",
        zIndex: 420,
        background: "rgba(255, 255, 255, 0.94)",
        backdropFilter: "blur(10px)",
        border: "1px solid var(--border)",
        borderRadius: "0.85rem",
        padding: "0.6rem 0.85rem",
        boxShadow: "0 8px 24px rgba(15, 23, 42, 0.14)",
        display: "flex",
        flexDirection: "column",
        gap: "0.45rem",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
        {onStepPrev && (
          <button
            type="button"
            className="secondary"
            onClick={onStepPrev}
            disabled={!canStepPrev}
            title="Previous location"
            aria-label="Previous location"
            style={{
              padding: "0.35rem 0.45rem",
              fontSize: "0.76rem",
              borderRadius: "0.55rem",
              opacity: canStepPrev ? 1 : 0.45,
              cursor: canStepPrev ? "pointer" : "not-allowed",
            }}
          >
            <SkipBack size={13} />
          </button>
        )}

        <button
          type="button"
          onClick={onPlayPause}
          aria-label={isPlaying ? "Pause playback" : "Play route"}
          style={{
            padding: "0.38rem 0.7rem",
            fontSize: "0.8rem",
            display: "inline-flex",
            alignItems: "center",
            gap: "0.35rem",
            borderRadius: "0.55rem",
          }}
        >
          {isPlaying ? <Pause size={14} /> : <Play size={14} />}
          {isPlaying ? "Pause" : "Play"}
        </button>

        {onStepNext && (
          <button
            type="button"
            className="secondary"
            onClick={onStepNext}
            disabled={!canStepNext}
            title="Next location"
            aria-label="Next location"
            style={{
              padding: "0.35rem 0.45rem",
              fontSize: "0.76rem",
              borderRadius: "0.55rem",
              opacity: canStepNext ? 1 : 0.45,
              cursor: canStepNext ? "pointer" : "not-allowed",
            }}
          >
            <SkipForward size={13} />
          </button>
        )}

        <button
          type="button"
          className="secondary"
          onClick={cycleSpeed}
          title="Change playback speed"
          style={{
            padding: "0.35rem 0.55rem",
            fontSize: "0.76rem",
            fontWeight: 600,
            borderRadius: "0.55rem",
          }}
        >
          <FastForward size={13} />
          {speed}x
        </button>

        <button
          type="button"
          className="secondary"
          onClick={onReset}
          title="Reset to start"
          style={{
            padding: "0.35rem 0.45rem",
            fontSize: "0.76rem",
            borderRadius: "0.55rem",
          }}
        >
          <RotateCcw size={13} />
        </button>

        <div style={{ position: "relative", flex: 1, minWidth: 140, display: "flex", alignItems: "center" }}>
          <input
            type="range"
            min={0}
            max={maxIndex}
            step={sliderStep}
            value={clampedProgress}
            onChange={(e) => onSeekProgress(Number(e.target.value))}
            aria-label="Playback timeline"
            style={{ width: "100%", accentColor: "#0f766e", cursor: "pointer" }}
          />
          {ticks.length > 0 && (
            <div
              style={{
                position: "absolute",
                left: 6,
                right: 6,
                bottom: -2,
                height: 4,
                pointerEvents: "none",
              }}
            >
              {ticks.map((tick, i) => {
                const pct =
                  stepTimestamps.length > 1
                    ? (playbackProgressFromTimestamp(stepTimestamps, tick.timestampMs) / maxIndex) * 100
                    : ((tick.timestampMs - minTs) / span) * 100;
                if (pct < 0 || pct > 100) return null;
                return (
                  <span
                    key={`${tick.timestampMs}-${i}`}
                    title={tick.label}
                    style={{
                      position: "absolute",
                      left: `${pct}%`,
                      width: tick.isCheckIn ? 5 : 3,
                      height: tick.isCheckIn ? 5 : 4,
                      borderRadius: "50%",
                      background: tick.isCheckIn ? "#d97706" : "#0f766e",
                      transform: "translateX(-50%)",
                    }}
                  />
                );
              })}
            </div>
          )}
        </div>

        <span
          style={{
            fontSize: "0.78rem",
            fontWeight: 600,
            color: "var(--text)",
            fontVariantNumeric: "tabular-nums",
            whiteSpace: "nowrap",
          }}
        >
          {formatPlaybackTime(clampedTs, spansMultipleDays)}
        </span>
      </div>

      {activeLabels.length > 0 && (
        <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", alignItems: "center" }}>
          {activeLabels.map((item) => (
            <span
              key={item.deviceId}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "0.3rem",
                fontSize: "0.73rem",
                background: "#f8fafc",
                border: "1px solid var(--border)",
                borderRadius: "999px",
                padding: "0.15rem 0.5rem",
                color: "var(--text)",
              }}
            >
              <span
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: "50%",
                  background: item.color,
                  display: "inline-block",
                }}
              />
              <strong>{item.name}</strong>
              {item.place && <span style={{ color: "var(--muted)" }}>· {item.place}</span>}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
