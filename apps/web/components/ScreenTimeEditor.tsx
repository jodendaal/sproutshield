"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Moon,
  PauseCircle,
  PlayCircle,
  Plus,
  Shield,
  Sliders,
  Sun,
  Trash2,
  WifiOff,
  X,
} from "lucide-react";
import { AppDailyLimit, ScheduleRoutine, ScreenTimeSettings } from "@/lib/api";
import AppCombobox from "@/components/AppCombobox";
import {
  formatFriendlyAppTarget,
  normalizeDomainHost,
  webCategories,
} from "@/lib/webFilteringPresets";

export const defaultScreenTime: ScreenTimeSettings = {
  internet_paused: false,
  pause_until: null,
  daily_limit_minutes: null,
  app_limits: [],
  schedules: [],
  allow_time_requests: true,
  time_grants: [],
};

const WEEKDAYS: { day: number; label: string }[] = [
  { day: 1, label: "Mon" },
  { day: 2, label: "Tue" },
  { day: 3, label: "Wed" },
  { day: 4, label: "Thu" },
  { day: 5, label: "Fri" },
  { day: 6, label: "Sat" },
  { day: 7, label: "Sun" },
];

const DAY_PRESETS: { label: string; days: number[] }[] = [
  { label: "Weekdays", days: [1, 2, 3, 4, 5] },
  { label: "School nights", days: [7, 1, 2, 3, 4] },
  { label: "Weekends", days: [5, 6] },
  { label: "Every day", days: [1, 2, 3, 4, 5, 6, 7] },
];

const APP_PRESETS = [
  { label: "YouTube", target: "youtube" },
  { label: "TikTok", target: "tiktok" },
  { label: "Roblox", target: "roblox" },
  { label: "Discord", target: "discord" },
  { label: "Instagram", target: "instagram" },
  { label: "Snapchat", target: "snapchat" },
  { label: "Minecraft", target: "minecraft" },
  { label: "Fortnite", target: "fortnite" },
];

const DAILY_CAP_PRESETS = [
  { label: "1h", minutes: 60 },
  { label: "1.5h", minutes: 90 },
  { label: "2h", minutes: 120 },
  { label: "3h", minutes: 180 },
  { label: "4h", minutes: 240 },
];

const APP_LIMIT_QUICK_MINUTES = [
  { label: "30m", minutes: 30 },
  { label: "45m", minutes: 45 },
  { label: "1h", minutes: 60 },
  { label: "2h", minutes: 120 },
];

function createRoutineFromPreset(presetId: string): ScheduleRoutine {
  const uid = `${presetId}-${Date.now().toString(36).slice(-4)}`;
  switch (presetId) {
    case "school":
      return {
        id: uid,
        name: "School Hours",
        enabled: true,
        days_of_week: [1, 2, 3, 4, 5],
        start_time: "08:30",
        end_time: "15:30",
        mode: "block_selected",
        blocked_apps: ["youtube", "tiktok", "roblox", "discord", "instagram", "snapchat"],
        allowed_apps: [],
        blocked_categories: ["social_media", "gaming", "video_streaming"],
        blocked_domains: [],
      };
    case "bedtime":
      return {
        id: uid,
        name: "School Night Bedtime",
        enabled: true,
        days_of_week: [7, 1, 2, 3, 4],
        start_time: "21:00",
        end_time: "07:00",
        mode: "pause_internet",
        blocked_apps: [],
        allowed_apps: [],
        blocked_categories: [],
        blocked_domains: [],
      };
    case "weekend_bedtime":
      return {
        id: uid,
        name: "Weekend Bedtime",
        enabled: true,
        days_of_week: [5, 6],
        start_time: "22:30",
        end_time: "08:00",
        mode: "pause_internet",
        blocked_apps: [],
        allowed_apps: [],
        blocked_categories: [],
        blocked_domains: [],
      };
    case "homework":
      return {
        id: uid,
        name: "Homework Focus",
        enabled: true,
        days_of_week: [1, 2, 3, 4, 5],
        start_time: "16:00",
        end_time: "17:30",
        mode: "block_selected",
        blocked_apps: ["roblox", "youtube", "tiktok"],
        allowed_apps: [],
        blocked_categories: ["gaming", "video_streaming"],
        blocked_domains: [],
      };
    default:
      return {
        id: uid,
        name: "Custom Schedule",
        enabled: true,
        days_of_week: [1, 2, 3, 4, 5],
        start_time: "19:00",
        end_time: "21:00",
        mode: "pause_internet",
        blocked_apps: [],
        allowed_apps: [],
        blocked_categories: [],
        blocked_domains: [],
      };
  }
}

function formatPauseUntil(iso?: string | null): string {
  if (!iso) return "until resumed";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "until resumed";
  return `until ${parsed.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`;
}

function formatMinutesPretty(mins: number): string {
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m === 0 ? `${h}h` : `${h}h ${m}m`;
}

function formatDaysSummary(days: number[]): string {
  const sorted = [...days].sort((a, b) => a - b);
  const key = sorted.join(",");
  if (key === "1,2,3,4,5,6,7") return "Every day";
  if (key === "1,2,3,4,5") return "Mon–Fri";
  if (key === "1,2,3,4,7") return "Sun–Thu";
  if (key === "5,6") return "Fri–Sat";
  if (key === "6,7") return "Sat–Sun";
  const labelMap = Object.fromEntries(WEEKDAYS.map((w) => [w.day, w.label]));
  return sorted.map((d) => labelMap[d] || String(d)).join(", ");
}

function isBlockSelectedIncomplete(schedule: ScheduleRoutine): boolean {
  return (
    schedule.mode === "block_selected" &&
    schedule.blocked_apps.length === 0 &&
    schedule.blocked_categories.length === 0 &&
    schedule.blocked_domains.length === 0
  );
}

function formatModeSummary(schedule: ScheduleRoutine): string {
  if (schedule.mode === "pause_internet") {
    return schedule.blocked_apps.length > 0
      ? `Pauses all internet + ${schedule.blocked_apps.length} ${schedule.blocked_apps.length === 1 ? "app" : "apps"}`
      : "Pauses all internet";
  }
  if (schedule.mode === "allow_only") {
    return schedule.allowed_apps.length > 0
      ? `Allow-only (${schedule.allowed_apps.length} ${schedule.allowed_apps.length === 1 ? "app" : "apps"} allowed)`
      : "Strict focus (all other apps blocked)";
  }
  const parts: string[] = [];
  if (schedule.blocked_apps.length > 0) {
    parts.push(`${schedule.blocked_apps.length} ${schedule.blocked_apps.length === 1 ? "app" : "apps"}`);
  }
  if (schedule.blocked_categories.length > 0) {
    parts.push(`${schedule.blocked_categories.length} ${schedule.blocked_categories.length === 1 ? "category" : "categories"}`);
  }
  if (schedule.blocked_domains.length > 0) {
    parts.push(`${schedule.blocked_domains.length} ${schedule.blocked_domains.length === 1 ? "site" : "sites"}`);
  }
  return parts.length > 0 ? `Blocks ${parts.join(" & ")}` : "No distractions selected yet";
}

interface ScreenTimeEditorProps {
  deviceName?: string;
  screenTime: ScreenTimeSettings;
  recentApps: string[];
  pausingInternet: boolean;
  onQuickPause: (paused: boolean, durationMinutes?: number | null) => Promise<void> | void;
  onGrantBonusTime?: (minutes: number, scope?: "device" | "app" | "schedule", target?: string | null) => Promise<void> | void;
  onRevokeBonusTime?: (grantId: string) => Promise<void> | void;
  grantingBonusTime?: boolean;
  onChange: (next: ScreenTimeSettings) => void;
}

export default function ScreenTimeEditor({
  deviceName,
  screenTime,
  recentApps,
  pausingInternet,
  onQuickPause,
  onGrantBonusTime,
  onRevokeBonusTime,
  grantingBonusTime = false,
  onChange,
}: ScreenTimeEditorProps) {
  const [appDrafts, setAppDrafts] = useState<Record<string, string>>({});
  const [domainDrafts, setDomainDrafts] = useState<Record<string, string>>({});
  const [limitTarget, setLimitTarget] = useState("");
  const [limitMinutes, setLimitMinutes] = useState("45");
  const [bonusTarget, setBonusTarget] = useState<string>("__device__");
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => {
    const initial = new Set<string>();
    if (screenTime.schedules.length === 1) {
      initial.add(screenTime.schedules[0].id);
    } else {
      for (const s of screenTime.schedules) {
        if (isBlockSelectedIncomplete(s)) initial.add(s.id);
      }
    }
    return initial;
  });

  useEffect(() => {
    setExpandedIds((prev) => {
      let changed = false;
      const next = new Set(prev);
      for (const s of screenTime.schedules) {
        if (isBlockSelectedIncomplete(s) && !next.has(s.id)) {
          next.add(s.id);
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [screenTime.schedules]);

  const toggleExpanded = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const updateSchedule = (id: string, patch: Partial<ScheduleRoutine>) => {
    onChange({
      ...screenTime,
      schedules: screenTime.schedules.map((s) => (s.id === id ? { ...s, ...patch } : s)),
    });
  };

  const removeSchedule = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
    onChange({
      ...screenTime,
      schedules: screenTime.schedules.filter((s) => s.id !== id),
    });
  };

  const addSchedule = (presetId: string) => {
    const routine = createRoutineFromPreset(presetId);
    setExpandedIds((prev) => {
      const next = new Set(prev);
      next.add(routine.id);
      return next;
    });
    onChange({
      ...screenTime,
      schedules: [...screenTime.schedules, routine],
    });
  };

  const toggleDay = (schedule: ScheduleRoutine, day: number) => {
    const exists = schedule.days_of_week.includes(day);
    if (exists && schedule.days_of_week.length <= 1) return;
    const nextDays = exists
      ? schedule.days_of_week.filter((d) => d !== day)
      : [...schedule.days_of_week, day].sort((a, b) => a - b);
    updateSchedule(schedule.id, { days_of_week: nextDays });
  };

  const toggleScheduleCategory = (schedule: ScheduleRoutine, catId: string) => {
    const exists = schedule.blocked_categories.includes(catId);
    const nextCats = exists
      ? schedule.blocked_categories.filter((c) => c !== catId)
      : [...schedule.blocked_categories, catId];
    updateSchedule(schedule.id, { blocked_categories: nextCats });
  };

  const addScheduleApp = (schedule: ScheduleRoutine, field: "blocked_apps" | "allowed_apps", rawTarget: string) => {
    const trimmed = rawTarget.trim();
    if (!trimmed) return;
    const list = schedule[field];
    if (list.some((item) => item.toLowerCase() === trimmed.toLowerCase())) return;
    updateSchedule(schedule.id, { [field]: [...list, trimmed] });
    setAppDrafts((prev) => ({ ...prev, [schedule.id]: "" }));
  };

  const removeScheduleApp = (schedule: ScheduleRoutine, field: "blocked_apps" | "allowed_apps", target: string) => {
    updateSchedule(schedule.id, {
      [field]: schedule[field].filter((item) => item !== target),
    });
  };

  const addScheduleDomain = (schedule: ScheduleRoutine, rawHost: string) => {
    const host = normalizeDomainHost(rawHost);
    if (!host || !host.includes(".")) return;
    if (schedule.blocked_domains.includes(host)) return;
    updateSchedule(schedule.id, { blocked_domains: [...schedule.blocked_domains, host] });
    setDomainDrafts((prev) => ({ ...prev, [schedule.id]: "" }));
  };

  const removeScheduleDomain = (schedule: ScheduleRoutine, host: string) => {
    updateSchedule(schedule.id, {
      blocked_domains: schedule.blocked_domains.filter((d) => d !== host),
    });
  };

  const addOrUpdateAppLimit = (rawTarget: string, minutesVal: number) => {
    const trimmed = rawTarget.trim();
    if (!trimmed || Number.isNaN(minutesVal) || minutesVal < 1) return;
    const clamped = Math.min(1440, Math.max(1, Math.round(minutesVal)));
    const next: AppDailyLimit[] = [
      ...screenTime.app_limits.filter((l) => l.target.toLowerCase() !== trimmed.toLowerCase()),
      { target: trimmed, daily_minutes: clamped },
    ];
    onChange({ ...screenTime, app_limits: next });
    setLimitTarget("");
  };

  const removeAppLimit = (target: string) => {
    onChange({
      ...screenTime,
      app_limits: screenTime.app_limits.filter((l) => l.target !== target),
    });
  };

  const staticPresetTargets = new Set(APP_PRESETS.slice(0, 6).map((p) => p.target.toLowerCase()));
  const recentAppOptions = useMemo(
    () =>
      recentApps.map((app) => {
        const display = formatFriendlyAppTarget(app);
        return {
          value: app,
          label: display.label,
          subtitle: display.technical || undefined,
        };
      }),
    [recentApps]
  );
  const unusedRecentApps = recentApps
    .filter(
      (app) =>
        !staticPresetTargets.has(app.toLowerCase()) &&
        !screenTime.app_limits.some((l) => l.target.toLowerCase() === app.toLowerCase())
    )
    .slice(0, 6);

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {/* 1. Instant 1-Tap Pause Internet */}
      <div
        className="card"
        style={
          screenTime.internet_paused
            ? { background: "#fef2f2", borderColor: "#fecaca" }
            : undefined
        }
      >
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.85rem" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flexWrap: "wrap" }}>
              <h2 style={{ margin: 0 }}>Instant Internet Pause</h2>
              <span className={`badge ${screenTime.internet_paused ? "badge-red" : "badge-green"}`}>
                {screenTime.internet_paused
                  ? `Paused (${formatPauseUntil(screenTime.pause_until)})`
                  : "Internet Active"}
              </span>
            </div>
            <p style={{ color: "var(--muted)", fontSize: "0.88rem", margin: "0.3rem 0 0" }}>
              Pause all internet access on {deviceName || "this device"} immediately for dinner, family time, or homework.
              {" "}
              <span style={{ fontSize: "0.82rem" }}>Applies right away — no need to click Save below.</span>
            </p>
          </div>

          <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
            {screenTime.internet_paused ? (
              <button
                type="button"
                disabled={pausingInternet}
                onClick={() => onQuickPause(false)}
              >
                <PlayCircle size={16} />
                {pausingInternet ? "Resuming…" : "Resume Internet"}
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="secondary"
                  disabled={pausingInternet}
                  onClick={() => onQuickPause(true, 30)}
                >
                  <PauseCircle size={15} />
                  Pause 30m
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={pausingInternet}
                  onClick={() => onQuickPause(true, 60)}
                >
                  <PauseCircle size={15} />
                  Pause 1h
                </button>
                <button
                  type="button"
                  className="ghost-danger"
                  disabled={pausingInternet}
                  onClick={() => onQuickPause(true, null)}
                >
                  <PauseCircle size={15} />
                  {pausingInternet ? "Pausing…" : "Pause until resumed"}
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {/* 1b. Bonus Time & Request More Time */}
      <div className="card">
        <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", flexWrap: "wrap", gap: "0.85rem" }}>
          <div style={{ flex: "1 1 280px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flexWrap: "wrap" }}>
              <h2 style={{ margin: 0 }}>Extra Time &amp; Child Requests</h2>
              <span className={`badge ${screenTime.allow_time_requests !== false ? "badge-green" : "badge-muted"}`}>
                {screenTime.allow_time_requests !== false ? "Requests On" : "Requests Off"}
              </span>
            </div>
            <p style={{ color: "var(--muted)", fontSize: "0.88rem", margin: "0.3rem 0 0" }}>
              Grant temporary bonus minutes for today without changing permanent limits, and choose whether{" "}
              {deviceName || "this device"} can send &ldquo;Request more time&rdquo; prompts.
            </p>
            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: "0.55rem",
                marginTop: "0.75rem",
                fontSize: "0.88rem",
                fontWeight: 500,
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                style={{ width: 16, height: 16, margin: 0, flexShrink: 0 }}
                checked={screenTime.allow_time_requests !== false}
                onChange={(e) =>
                  onChange({
                    ...screenTime,
                    allow_time_requests: e.target.checked,
                  })
                }
              />
              <span>Allow child to request more time <span style={{ color: "var(--muted)", fontWeight: 400 }}>(on by default; uncheck for strict limits)</span></span>
            </label>
          </div>

          {onGrantBonusTime && (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem", alignItems: "flex-end" }}>
              {screenTime.app_limits.length > 0 && (
                <select
                  aria-label="Bonus time target"
                  value={bonusTarget}
                  onChange={(e) => setBonusTarget(e.target.value)}
                  style={{ width: "auto", minWidth: 180, padding: "0.35rem 0.6rem", fontSize: "0.84rem" }}
                >
                  <option value="__device__">Whole device</option>
                  {screenTime.app_limits.map((l) => (
                    <option key={l.target} value={l.target}>
                      App: {formatFriendlyAppTarget(l.target).label}
                    </option>
                  ))}
                </select>
              )}
              <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", alignItems: "center" }}>
                {[15, 30, 60].map((mins) => (
                  <button
                    key={mins}
                    type="button"
                    className="secondary"
                    disabled={grantingBonusTime}
                    onClick={() =>
                      onGrantBonusTime(
                        mins,
                        bonusTarget === "__device__" ? "device" : "app",
                        bonusTarget === "__device__" ? null : bonusTarget
                      )
                    }
                  >
                    <Plus size={14} />
                    {mins === 60 ? "1h" : `${mins}m`} today
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {(screenTime.time_grants || []).length > 0 && (
          <div style={{ marginTop: "0.85rem", display: "grid", gap: "0.45rem" }}>
            <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--muted)" }}>
              Active temporary grants
            </div>
            {(screenTime.time_grants || []).map((grant) => (
              <div
                key={grant.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "0.6rem",
                  padding: "0.5rem 0.7rem",
                  borderRadius: "0.45rem",
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  fontSize: "0.85rem",
                }}
              >
                <div>
                  <strong>+{grant.bonus_minutes}m</strong>{" "}
                  <span>
                    {grant.scope === "app" && grant.target
                      ? `for ${formatFriendlyAppTarget(grant.target).label}`
                      : grant.scope === "schedule"
                        ? grant.target
                          ? `bypass for "${grant.target}"`
                          : "schedule bypass"
                        : "daily screen time"}
                  </span>
                  {grant.note && (
                    <span style={{ color: "var(--muted)" }}> — {grant.note}</span>
                  )}
                </div>
                {onRevokeBonusTime && (
                  <button
                    type="button"
                    className="ghost-danger"
                    style={{ padding: "0.25rem 0.5rem", fontSize: "0.8rem" }}
                    disabled={grantingBonusTime}
                    onClick={() => onRevokeBonusTime(grant.id)}
                  >
                    <X size={13} />
                    Revoke
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 2. Recurring Screen Time Schedules / Routines */}
      <div className="card">
        <div>
          <h2 style={{ margin: 0 }}>Screen Time Schedules</h2>
          <p style={{ color: "var(--muted)", fontSize: "0.88rem", margin: "0.25rem 0 0" }}>
            Automatically pause internet or block distracting apps during bedtime, school hours, or homework.
          </p>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", marginTop: "0.9rem", marginBottom: "1rem", alignItems: "center" }}>
          <span style={{ color: "var(--muted)", fontSize: "0.84rem", fontWeight: 500 }}>Quick add:</span>
          <button type="button" className="secondary" style={{ padding: "0.35rem 0.7rem", fontSize: "0.83rem" }} onClick={() => addSchedule("bedtime")}>
            <Moon size={14} /> School Night Bedtime
          </button>
          <button type="button" className="secondary" style={{ padding: "0.35rem 0.7rem", fontSize: "0.83rem" }} onClick={() => addSchedule("weekend_bedtime")}>
            <Moon size={14} /> Weekend Bedtime
          </button>
          <button type="button" className="secondary" style={{ padding: "0.35rem 0.7rem", fontSize: "0.83rem" }} onClick={() => addSchedule("school")}>
            <Sun size={14} /> School Hours
          </button>
          <button type="button" className="secondary" style={{ padding: "0.35rem 0.7rem", fontSize: "0.83rem" }} onClick={() => addSchedule("homework")}>
            <BookOpen size={14} /> Homework Focus
          </button>
          <button type="button" className="secondary" style={{ padding: "0.35rem 0.7rem", fontSize: "0.83rem" }} onClick={() => addSchedule("custom")}>
            <Plus size={14} /> Custom Schedule
          </button>
        </div>

        {screenTime.schedules.length === 0 ? (
          <div
            style={{
              border: "1px dashed var(--border)",
              borderRadius: "0.6rem",
              padding: "1.1rem",
              textAlign: "center",
              background: "var(--bg)",
              color: "var(--muted)",
              fontSize: "0.9rem",
            }}
          >
            No schedules configured yet. Pick a routine preset above to create your first bedtime or study schedule.
          </div>
        ) : (
          <div style={{ display: "grid", gap: "0.75rem" }}>
            {screenTime.schedules.map((schedule) => {
              const isOvernight = schedule.start_time > schedule.end_time;
              const isExpanded = expandedIds.has(schedule.id);
              const incomplete = isBlockSelectedIncomplete(schedule);
              const appDraft = appDrafts[schedule.id] || "";
              const domainDraft = domainDrafts[schedule.id] || "";
              const appField = schedule.mode === "allow_only" ? "allowed_apps" : "blocked_apps";

              return (
                <div
                  key={schedule.id}
                  className={`schedule-card ${schedule.enabled ? "" : "disabled"}`}
                >
                  {/* Collapsible Summary Header */}
                  <div className="schedule-card-header">
                    <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flex: 1, minWidth: 220 }}>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={schedule.enabled}
                        aria-label={`Toggle ${schedule.name}`}
                        className={`toggle-switch ${schedule.enabled ? "on" : ""}`}
                        onClick={() => updateSchedule(schedule.id, { enabled: !schedule.enabled })}
                      >
                        <span className="toggle-switch-knob" />
                      </button>

                      <div
                        style={{ minWidth: 0, cursor: "pointer", flex: 1 }}
                        onClick={() => toggleExpanded(schedule.id)}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                          <strong style={{ fontSize: "0.96rem" }}>{schedule.name || "Untitled Schedule"}</strong>
                          {!schedule.enabled && <span className="badge badge-amber">Paused</span>}
                          {schedule.enabled && incomplete && (
                            <span className="badge badge-amber">Choose at least 1 app, category, or site</span>
                          )}
                        </div>
                        <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: "0.15rem" }}>
                          {formatDaysSummary(schedule.days_of_week)} · {schedule.start_time}–{schedule.end_time}
                          {isOvernight ? " (overnight)" : ""} · {formatModeSummary(schedule)}
                        </div>
                      </div>
                    </div>

                    <div style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
                      <button
                        type="button"
                        className="secondary"
                        style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem" }}
                        onClick={() => toggleExpanded(schedule.id)}
                      >
                        {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                        {isExpanded ? "Done" : "Edit"}
                      </button>
                      <button
                        type="button"
                        className="ghost-danger"
                        style={{ padding: "0.35rem 0.55rem", fontSize: "0.82rem" }}
                        aria-label={`Remove ${schedule.name}`}
                        onClick={() => removeSchedule(schedule.id)}
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </div>

                  {/* Expanded Body */}
                  {isExpanded && (
                    <div
                      style={{
                        borderTop: "1px solid var(--border)",
                        background: "var(--bg)",
                        padding: "1rem",
                        display: "grid",
                        gap: "1rem",
                      }}
                    >
                      {/* Step 1: Name, Days, Time */}
                      <div style={{ display: "grid", gap: "0.85rem", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
                        <div>
                          <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.35rem" }}>
                            1. Schedule name
                          </div>
                          <input
                            type="text"
                            value={schedule.name}
                            onChange={(e) => updateSchedule(schedule.id, { name: e.target.value })}
                            placeholder="e.g. School Night Bedtime"
                            style={{ fontWeight: 600, background: "white" }}
                          />
                        </div>

                        <div>
                          <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.35rem" }}>
                            2. Time window{" "}
                            {isOvernight && (
                              <span style={{ color: "var(--primary)", fontWeight: 500 }}>· ends next morning</span>
                            )}
                          </div>
                          <div style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
                            <input
                              type="time"
                              value={schedule.start_time}
                              onChange={(e) => updateSchedule(schedule.id, { start_time: e.target.value })}
                              style={{ width: "auto", background: "white" }}
                            />
                            <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>to</span>
                            <input
                              type="time"
                              value={schedule.end_time}
                              onChange={(e) => updateSchedule(schedule.id, { end_time: e.target.value })}
                              style={{ width: "auto", background: "white" }}
                            />
                          </div>
                        </div>
                      </div>

                      <div>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.4rem", marginBottom: "0.35rem" }}>
                          <span style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--muted)" }}>
                            3. Active days
                          </span>
                          <div style={{ display: "flex", gap: "0.3rem", flexWrap: "wrap" }}>
                            {DAY_PRESETS.map((preset) => {
                              const same =
                                preset.days.length === schedule.days_of_week.length &&
                                preset.days.every((d) => schedule.days_of_week.includes(d));
                              return (
                                <button
                                  key={preset.label}
                                  type="button"
                                  className="secondary"
                                  onClick={() => updateSchedule(schedule.id, { days_of_week: [...preset.days].sort((a, b) => a - b) })}
                                  style={{
                                    padding: "0.15rem 0.45rem",
                                    fontSize: "0.74rem",
                                    borderColor: same ? "var(--primary)" : undefined,
                                    color: same ? "var(--primary)" : undefined,
                                  }}
                                >
                                  {preset.label}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: "0.3rem", flexWrap: "wrap" }}>
                          {WEEKDAYS.map(({ day, label }) => {
                            const active = schedule.days_of_week.includes(day);
                            return (
                              <button
                                key={day}
                                type="button"
                                className={active ? "" : "secondary"}
                                onClick={() => toggleDay(schedule, day)}
                                style={{ padding: "0.3rem 0.6rem", fontSize: "0.8rem", minWidth: 42 }}
                              >
                                {label}
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      {/* Step 4: Rule Mode Cards */}
                      <div>
                        <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.4rem" }}>
                          4. What happens during this schedule?
                        </div>
                        <div className="schedule-mode-grid">
                          <button
                            type="button"
                            className={`schedule-mode-card ${schedule.mode === "pause_internet" ? "active" : ""}`}
                            onClick={() => updateSchedule(schedule.id, { mode: "pause_internet" })}
                          >
                            <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", fontWeight: 600, fontSize: "0.88rem" }}>
                              <WifiOff size={15} color={schedule.mode === "pause_internet" ? "#0f766e" : "#475569"} />
                              Pause all internet
                            </div>
                            <span style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.35 }}>
                              Turns off all web &amp; online apps automatically. No apps need to be selected.
                            </span>
                          </button>

                          <button
                            type="button"
                            className={`schedule-mode-card ${schedule.mode === "block_selected" ? "active" : ""}`}
                            onClick={() => updateSchedule(schedule.id, { mode: "block_selected" })}
                          >
                            <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", fontWeight: 600, fontSize: "0.88rem" }}>
                              <Sliders size={15} color={schedule.mode === "block_selected" ? "#0f766e" : "#475569"} />
                              Block selected distractions
                            </div>
                            <span style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.35 }}>
                              Keeps internet on for study, blocking only the apps, categories, or sites you choose.
                            </span>
                          </button>

                          <button
                            type="button"
                            className={`schedule-mode-card ${schedule.mode === "allow_only" ? "active" : ""}`}
                            onClick={() => updateSchedule(schedule.id, { mode: "allow_only" })}
                          >
                            <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", fontWeight: 600, fontSize: "0.88rem" }}>
                              <Shield size={15} color={schedule.mode === "allow_only" ? "#0f766e" : "#475569"} />
                              Strict focus (Allow-only)
                            </div>
                            <span style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.35 }}>
                              Blocks all interactive apps except the approved apps you list (system tools stay allowed).
                            </span>
                          </button>
                        </div>
                      </div>

                      {/* Step 5: Mode-specific target rules */}
                      {schedule.mode === "pause_internet" && (
                        <div
                          style={{
                            border: "1px solid #a7f3d0",
                            background: "#ecfdf5",
                            borderRadius: "0.55rem",
                            padding: "0.75rem 0.9rem",
                            display: "grid",
                            gap: "0.55rem",
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", color: "#065f46", fontSize: "0.86rem", fontWeight: 500 }}>
                            <CheckCircle2 size={16} />
                            <span>
                              All internet access is paused automatically during this window — no apps or websites need to be selected.
                            </span>
                          </div>

                          <details open={schedule.blocked_apps.length > 0}>
                            <summary style={{ cursor: "pointer", fontSize: "0.82rem", fontWeight: 600, color: "#047857" }}>
                              Optional: also close offline apps or games during this break
                              {schedule.blocked_apps.length > 0 ? ` (${schedule.blocked_apps.length} selected)` : ""}
                            </summary>

                            <div style={{ marginTop: "0.55rem" }}>
                              <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", marginBottom: "0.4rem", alignItems: "center" }}>
                                <AppCombobox
                                  value={appDraft}
                                  onChange={(next) => setAppDrafts((prev) => ({ ...prev, [schedule.id]: next }))}
                                  onSelectOption={(opt) => addScheduleApp(schedule, "blocked_apps", opt.value)}
                                  onSubmitValue={(val) => addScheduleApp(schedule, "blocked_apps", val)}
                                  options={recentAppOptions}
                                  actionLabel="Add"
                                  placeholder="e.g. minecraft, roblox, steam"
                                  style={{ minWidth: 190 }}
                                  inputStyle={{ background: "white" }}
                                />
                                <button
                                  type="button"
                                  className="secondary"
                                  onClick={() => addScheduleApp(schedule, "blocked_apps", appDraft)}
                                >
                                  Add app
                                </button>
                              </div>
                              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", marginBottom: schedule.blocked_apps.length > 0 ? "0.45rem" : 0 }}>
                                {APP_PRESETS.map((preset) => {
                                  const exists = schedule.blocked_apps.some((a) => a.toLowerCase() === preset.target);
                                  return (
                                    <button
                                      key={preset.target}
                                      type="button"
                                      className="secondary"
                                      disabled={exists}
                                      onClick={() => addScheduleApp(schedule, "blocked_apps", preset.target)}
                                      style={{ padding: "0.18rem 0.5rem", fontSize: "0.76rem" }}
                                    >
                                      + {preset.label}
                                    </button>
                                  );
                                })}
                              </div>
                              {schedule.blocked_apps.length > 0 && (
                                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                                  {schedule.blocked_apps.map((target) => {
                                    const display = formatFriendlyAppTarget(target);
                                    return (
                                      <span
                                        key={target}
                                        className="badge badge-red"
                                        style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem" }}
                                      >
                                        {display.label}
                                        <button
                                          type="button"
                                          aria-label={`Remove ${target}`}
                                          onClick={() => removeScheduleApp(schedule, "blocked_apps", target)}
                                          style={{ background: "transparent", color: "inherit", padding: 0, lineHeight: 1 }}
                                        >
                                          <X size={12} />
                                        </button>
                                      </span>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          </details>
                        </div>
                      )}

                      {schedule.mode === "block_selected" && (
                        <div
                          style={{
                            border: "1px solid var(--border)",
                            background: "white",
                            borderRadius: "0.55rem",
                            padding: "0.85rem",
                            display: "grid",
                            gap: "0.85rem",
                          }}
                        >
                          {incomplete && (
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "0.45rem",
                                padding: "0.55rem 0.75rem",
                                borderRadius: "0.45rem",
                                background: "#fffbeb",
                                border: "1px solid #fde68a",
                                color: "#92400e",
                                fontSize: "0.84rem",
                              }}
                            >
                              <AlertTriangle size={16} />
                              <span>
                                Select at least one app, web category, or website below — otherwise this schedule won&apos;t block anything (or choose <strong>Pause all internet</strong> above).
                              </span>
                            </div>
                          )}

                          <div>
                            <div style={{ fontSize: "0.82rem", fontWeight: 600, marginBottom: "0.35rem" }}>
                              Apps to block
                            </div>
                            <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", marginBottom: "0.4rem", alignItems: "center" }}>
                              <AppCombobox
                                value={appDraft}
                                onChange={(next) => setAppDrafts((prev) => ({ ...prev, [schedule.id]: next }))}
                                onSelectOption={(opt) => addScheduleApp(schedule, "blocked_apps", opt.value)}
                                onSubmitValue={(val) => addScheduleApp(schedule, "blocked_apps", val)}
                                options={recentAppOptions}
                                actionLabel="Add"
                                placeholder="Type app name (e.g. youtube, roblox, discord)"
                                style={{ minWidth: 190 }}
                              />
                              <button
                                type="button"
                                className="secondary"
                                onClick={() => addScheduleApp(schedule, "blocked_apps", appDraft)}
                              >
                                Add app
                              </button>
                            </div>
                            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", marginBottom: schedule.blocked_apps.length > 0 ? "0.45rem" : 0 }}>
                              {APP_PRESETS.map((preset) => {
                                const exists = schedule.blocked_apps.some((a) => a.toLowerCase() === preset.target);
                                return (
                                  <button
                                    key={preset.target}
                                    type="button"
                                    className="secondary"
                                    disabled={exists}
                                    onClick={() => addScheduleApp(schedule, "blocked_apps", preset.target)}
                                    style={{ padding: "0.2rem 0.52rem", fontSize: "0.78rem" }}
                                  >
                                    + {preset.label}
                                  </button>
                                );
                              })}
                            </div>
                            {schedule.blocked_apps.length > 0 && (
                              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                                {schedule.blocked_apps.map((target) => {
                                  const display = formatFriendlyAppTarget(target);
                                  return (
                                    <span
                                      key={target}
                                      className="badge badge-red"
                                      style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem" }}
                                    >
                                      {display.label}
                                      <button
                                        type="button"
                                        aria-label={`Remove ${target}`}
                                        onClick={() => removeScheduleApp(schedule, "blocked_apps", target)}
                                        style={{ background: "transparent", color: "inherit", padding: 0, lineHeight: 1 }}
                                      >
                                        <X size={12} />
                                      </button>
                                    </span>
                                  );
                                })}
                              </div>
                            )}
                          </div>

                          <div>
                            <div style={{ fontSize: "0.82rem", fontWeight: 600, marginBottom: "0.35rem" }}>
                              Web categories to block
                            </div>
                            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                              {webCategories.map((cat) => {
                                const selected = schedule.blocked_categories.includes(cat.id);
                                return (
                                  <button
                                    key={cat.id}
                                    type="button"
                                    className={selected ? "" : "secondary"}
                                    style={{ padding: "0.24rem 0.58rem", fontSize: "0.78rem" }}
                                    onClick={() => toggleScheduleCategory(schedule, cat.id)}
                                  >
                                    {selected ? "✓ " : ""}
                                    {cat.label}
                                  </button>
                                );
                              })}
                            </div>
                          </div>

                          <div>
                            <div style={{ fontSize: "0.82rem", fontWeight: 600, marginBottom: "0.35rem" }}>
                              Extra blocked websites <span style={{ fontWeight: 400, color: "var(--muted)" }}>(optional)</span>
                            </div>
                            <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", marginBottom: schedule.blocked_domains.length > 0 ? "0.4rem" : 0 }}>
                              <input
                                type="text"
                                placeholder="e.g. youtube.com or twitch.tv"
                                value={domainDraft}
                                onChange={(e) => setDomainDrafts((prev) => ({ ...prev, [schedule.id]: e.target.value }))}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") {
                                    e.preventDefault();
                                    addScheduleDomain(schedule, domainDraft);
                                  }
                                }}
                                style={{ flex: 1, minWidth: 180 }}
                              />
                              <button
                                type="button"
                                className="secondary"
                                onClick={() => addScheduleDomain(schedule, domainDraft)}
                              >
                                Add website
                              </button>
                            </div>
                            {schedule.blocked_domains.length > 0 && (
                              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                                {schedule.blocked_domains.map((host) => (
                                  <span key={host} className="badge badge-red" style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem" }}>
                                    {host}
                                    <button
                                      type="button"
                                      aria-label={`Remove ${host}`}
                                      onClick={() => removeScheduleDomain(schedule, host)}
                                      style={{ background: "transparent", color: "inherit", padding: 0, lineHeight: 1 }}
                                    >
                                      <X size={12} />
                                    </button>
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        </div>
                      )}

                      {schedule.mode === "allow_only" && (
                        <div
                          style={{
                            border: "1px solid var(--border)",
                            background: "white",
                            borderRadius: "0.55rem",
                            padding: "0.85rem",
                            display: "grid",
                            gap: "0.55rem",
                          }}
                        >
                          <div style={{ fontSize: "0.84rem", color: "var(--muted)" }}>
                            <strong>Allowed apps (optional):</strong> Phone calls, OS system tools, and SproutShield always stay allowed. Leave empty to block all other apps, or add approved study apps below.
                          </div>
                          <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", alignItems: "center" }}>
                            <AppCombobox
                              value={appDraft}
                              onChange={(next) => setAppDrafts((prev) => ({ ...prev, [schedule.id]: next }))}
                              onSelectOption={(opt) => addScheduleApp(schedule, appField, opt.value)}
                              onSubmitValue={(val) => addScheduleApp(schedule, appField, val)}
                              options={recentAppOptions}
                              actionLabel="Allow"
                              placeholder="e.g. com.google.android.apps.classroom or winword"
                              style={{ minWidth: 190 }}
                            />
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => addScheduleApp(schedule, appField, appDraft)}
                            >
                              Allow app
                            </button>
                          </div>
                          {schedule.allowed_apps.length > 0 && (
                            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                              {schedule.allowed_apps.map((target) => {
                                const display = formatFriendlyAppTarget(target);
                                return (
                                  <span
                                    key={target}
                                    className="badge badge-green"
                                    style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem" }}
                                  >
                                    {display.label}
                                    <button
                                      type="button"
                                      aria-label={`Remove ${target}`}
                                      onClick={() => removeScheduleApp(schedule, appField, target)}
                                      style={{ background: "transparent", color: "inherit", padding: 0, lineHeight: 1 }}
                                    >
                                      <X size={12} />
                                    </button>
                                  </span>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 3. Daily Time Limits */}
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Daily Screen Time Limits</h2>
        <p style={{ color: "var(--muted)", fontSize: "0.88rem", marginTop: "0.25rem", marginBottom: "1rem" }}>
          Set a total daily budget for {deviceName || "this device"} or cap specific apps per day (resets at midnight).
        </p>

        {/* Total daily limit */}
        <div style={{ marginBottom: "1.1rem", paddingBottom: "1.1rem", borderBottom: "1px solid var(--border)" }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.7rem" }}>
              <button
                type="button"
                role="switch"
                aria-checked={screenTime.daily_limit_minutes !== null}
                aria-label="Limit total daily screen time"
                className={`toggle-switch ${screenTime.daily_limit_minutes !== null ? "on" : ""}`}
                onClick={() =>
                  onChange({
                    ...screenTime,
                    daily_limit_minutes: screenTime.daily_limit_minutes !== null ? null : 120,
                  })
                }
              >
                <span className="toggle-switch-knob" />
              </button>
              <div>
                <strong>Total daily device limit</strong>
                <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                  {screenTime.daily_limit_minutes !== null
                    ? `Blocks apps once total screen time reaches ${formatMinutesPretty(screenTime.daily_limit_minutes)} / day`
                    : "Off — no overall daily cap"}
                </div>
              </div>
            </div>
            {screenTime.daily_limit_minutes !== null && (
              <span className="badge badge-green">{formatMinutesPretty(screenTime.daily_limit_minutes)} / day</span>
            )}
          </div>

          {screenTime.daily_limit_minutes !== null && (
            <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap", marginTop: "0.75rem", paddingLeft: "3.2rem" }}>
              {DAILY_CAP_PRESETS.map((p) => (
                <button
                  key={p.minutes}
                  type="button"
                  className={screenTime.daily_limit_minutes === p.minutes ? "" : "secondary"}
                  style={{ padding: "0.28rem 0.65rem", fontSize: "0.82rem" }}
                  onClick={() => onChange({ ...screenTime, daily_limit_minutes: p.minutes })}
                >
                  {p.label}
                </button>
              ))}
              <div style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
                <input
                  type="number"
                  min={5}
                  max={1440}
                  value={screenTime.daily_limit_minutes}
                  onChange={(e) => {
                    const v = parseInt(e.target.value, 10);
                    if (!Number.isNaN(v)) {
                      onChange({ ...screenTime, daily_limit_minutes: Math.min(1440, Math.max(5, v)) });
                    }
                  }}
                  style={{ width: 84 }}
                />
                <span style={{ fontSize: "0.84rem", color: "var(--muted)" }}>min / day</span>
              </div>
            </div>
          )}
        </div>

        {/* Per-app daily limits */}
        <div>
          <div style={{ fontWeight: 600, fontSize: "0.92rem", marginBottom: "0.2rem" }}>Per-app daily limits</div>
          <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginBottom: "0.65rem" }}>
            Optional — limit specific apps like YouTube or Roblox even if total screen time hasn&apos;t run out.
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              addOrUpdateAppLimit(limitTarget, parseInt(limitMinutes, 10));
            }}
            style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center", marginBottom: "0.55rem" }}
          >
            <AppCombobox
              value={limitTarget}
              onChange={setLimitTarget}
              options={recentAppOptions}
              placeholder="Pick or type app name (e.g. youtube, roblox)"
              style={{ minWidth: 200 }}
            />
            <div style={{ display: "flex", gap: "0.25rem", alignItems: "center" }}>
              {APP_LIMIT_QUICK_MINUTES.map((q) => (
                <button
                  key={q.minutes}
                  type="button"
                  className={String(q.minutes) === limitMinutes ? "" : "secondary"}
                  style={{ padding: "0.3rem 0.55rem", fontSize: "0.78rem" }}
                  onClick={() => setLimitMinutes(String(q.minutes))}
                >
                  {q.label}
                </button>
              ))}
              <input
                type="number"
                min={1}
                max={1440}
                value={limitMinutes}
                onChange={(e) => setLimitMinutes(e.target.value)}
                style={{ width: 76 }}
                aria-label="Daily limit in minutes"
              />
              <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>min</span>
            </div>
            <button type="submit">
              <Clock size={15} />
              Set limit
            </button>
          </form>

          {/* 1-click app suggestions */}
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", marginBottom: "0.75rem" }}>
            {APP_PRESETS.slice(0, 6).map((preset) => (
              <button
                key={preset.target}
                type="button"
                className="secondary"
                onClick={() => setLimitTarget(preset.target)}
                style={{ padding: "0.18rem 0.5rem", fontSize: "0.76rem" }}
              >
                {preset.label}
              </button>
            ))}
            {unusedRecentApps.map((app) => (
              <button
                key={app}
                type="button"
                className="secondary"
                onClick={() => setLimitTarget(app)}
                style={{ padding: "0.18rem 0.5rem", fontSize: "0.76rem" }}
              >
                {formatFriendlyAppTarget(app).label}
              </button>
            ))}
          </div>

          {screenTime.app_limits.length === 0 ? (
            <p style={{ color: "var(--muted)", fontSize: "0.86rem", marginBottom: 0 }}>
              No per-app daily limits set.
            </p>
          ) : (
            <ul className="list">
              {screenTime.app_limits.map((lim) => {
                const display = formatFriendlyAppTarget(lim.target);
                return (
                  <li key={lim.target}>
                    <span>
                      <strong>{display.label}</strong>
                      {display.technical && (
                        <span style={{ color: "var(--muted)", fontSize: "0.8rem", marginLeft: "0.35rem" }}>
                          ({display.technical})
                        </span>
                      )}{" "}
                      <span className="badge badge-amber">{formatMinutesPretty(lim.daily_minutes)} / day</span>
                    </span>
                    <button
                      type="button"
                      className="ghost-danger"
                      style={{ padding: "0.3rem 0.6rem", fontSize: "0.82rem" }}
                      onClick={() => removeAppLimit(lim.target)}
                    >
                      <X size={14} />
                      Remove
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
