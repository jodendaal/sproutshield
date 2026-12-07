"use client";

import { useState } from "react";
import { Clock, PauseCircle, PlayCircle, Plus, Trash2, X } from "lucide-react";
import { AppDailyLimit, ScheduleRoutine, ScreenTimeSettings } from "@/lib/api";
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
        mode: "block_selected",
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

interface ScreenTimeEditorProps {
  deviceName?: string;
  screenTime: ScreenTimeSettings;
  recentApps: string[];
  pausingInternet: boolean;
  onQuickPause: (paused: boolean, durationMinutes?: number | null) => Promise<void> | void;
  onChange: (next: ScreenTimeSettings) => void;
}

export default function ScreenTimeEditor({
  deviceName,
  screenTime,
  recentApps,
  pausingInternet,
  onQuickPause,
  onChange,
}: ScreenTimeEditorProps) {
  const [appDrafts, setAppDrafts] = useState<Record<string, string>>({});
  const [domainDrafts, setDomainDrafts] = useState<Record<string, string>>({});
  const [limitTarget, setLimitTarget] = useState("");
  const [limitMinutes, setLimitMinutes] = useState("45");

  const updateSchedule = (id: string, patch: Partial<ScheduleRoutine>) => {
    onChange({
      ...screenTime,
      schedules: screenTime.schedules.map((s) => (s.id === id ? { ...s, ...patch } : s)),
    });
  };

  const removeSchedule = (id: string) => {
    onChange({
      ...screenTime,
      schedules: screenTime.schedules.filter((s) => s.id !== id),
    });
  };

  const addSchedule = (presetId: string) => {
    const routine = createRoutineFromPreset(presetId);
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

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {/* 1. Instant 1-Tap Pause Internet */}
      <div className="card">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
              <h2 style={{ margin: 0 }}>Instant Internet Pause</h2>
              <span className={`badge ${screenTime.internet_paused ? "badge-red" : "badge-green"}`}>
                {screenTime.internet_paused
                  ? `Paused (${formatPauseUntil(screenTime.pause_until)})`
                  : "Internet Active"}
              </span>
            </div>
            <p style={{ color: "var(--muted)", fontSize: "0.88rem", margin: "0.3rem 0 0" }}>
              Pause internet access on {deviceName || "this device"} immediately for dinner, family time, or homework.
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
                  className="danger"
                  disabled={pausingInternet}
                  onClick={() => onQuickPause(true, null)}
                >
                  <PauseCircle size={15} />
                  {pausingInternet ? "Pausing…" : "Pause Until Resumed"}
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {/* 2. Recurring Screen Time Schedules / Routines */}
      <div className="card">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
          <div>
            <h2 style={{ margin: 0 }}>Screen Time Schedules</h2>
            <p style={{ color: "var(--muted)", fontSize: "0.88rem", margin: "0.25rem 0 0" }}>
              Automatically pause internet or block distracting apps during school hours, homework, or bedtime.
            </p>
          </div>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", marginTop: "0.85rem", marginBottom: "1rem", alignItems: "center" }}>
          <span style={{ color: "var(--muted)", fontSize: "0.84rem" }}>Add routine:</span>
          <button type="button" className="secondary" style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }} onClick={() => addSchedule("school")}>
            <Plus size={14} /> School Hours
          </button>
          <button type="button" className="secondary" style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }} onClick={() => addSchedule("bedtime")}>
            <Plus size={14} /> School Night Bedtime
          </button>
          <button type="button" className="secondary" style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }} onClick={() => addSchedule("weekend_bedtime")}>
            <Plus size={14} /> Weekend Bedtime
          </button>
          <button type="button" className="secondary" style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }} onClick={() => addSchedule("homework")}>
            <Plus size={14} /> Homework Focus
          </button>
          <button type="button" className="secondary" style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }} onClick={() => addSchedule("custom")}>
            <Plus size={14} /> Custom
          </button>
        </div>

        {screenTime.schedules.length === 0 ? (
          <p style={{ color: "var(--muted)", marginBottom: 0, fontSize: "0.9rem" }}>
            No schedules configured yet. Pick a routine preset above to get started.
          </p>
        ) : (
          <div style={{ display: "grid", gap: "0.85rem" }}>
            {screenTime.schedules.map((schedule) => {
              const isOvernight = schedule.start_time > schedule.end_time;
              const appDraft = appDrafts[schedule.id] || "";
              const domainDraft = domainDrafts[schedule.id] || "";
              const appField = schedule.mode === "allow_only" ? "allowed_apps" : "blocked_apps";

              return (
                <div
                  key={schedule.id}
                  style={{
                    border: "1px solid var(--border)",
                    borderRadius: "0.55rem",
                    padding: "0.9rem 1rem",
                    background: "var(--bg)",
                    opacity: schedule.enabled ? 1 : 0.65,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flex: 1, minWidth: 200 }}>
                      <input
                        type="checkbox"
                        checked={schedule.enabled}
                        onChange={(e) => updateSchedule(schedule.id, { enabled: e.target.checked })}
                        aria-label={`Enable ${schedule.name}`}
                        style={{ width: "auto" }}
                      />
                      <input
                        type="text"
                        value={schedule.name}
                        onChange={(e) => updateSchedule(schedule.id, { name: e.target.value })}
                        placeholder="Schedule name"
                        style={{ fontWeight: 600, maxWidth: 260 }}
                      />
                    </div>

                    <button
                      type="button"
                      className="danger"
                      style={{ padding: "0.3rem 0.6rem", fontSize: "0.8rem" }}
                      onClick={() => removeSchedule(schedule.id)}
                    >
                      <Trash2 size={14} />
                      Remove
                    </button>
                  </div>

                  {/* Days + Time Window + Mode */}
                  <div style={{ display: "grid", gap: "0.75rem", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", marginBottom: "0.75rem" }}>
                    <div>
                      <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: "0.3rem" }}>Active days</div>
                      <div style={{ display: "flex", gap: "0.25rem", flexWrap: "wrap" }}>
                        {WEEKDAYS.map(({ day, label }) => {
                          const active = schedule.days_of_week.includes(day);
                          return (
                            <button
                              key={day}
                              type="button"
                              className={active ? "" : "secondary"}
                              onClick={() => toggleDay(schedule, day)}
                              style={{ padding: "0.25rem 0.5rem", fontSize: "0.78rem", minWidth: 38 }}
                            >
                              {label}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    <div>
                      <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: "0.3rem" }}>
                        Time window {isOvernight && <span style={{ color: "var(--primary)" }}>(overnight · ends next morning)</span>}
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
                        <input
                          type="time"
                          value={schedule.start_time}
                          onChange={(e) => updateSchedule(schedule.id, { start_time: e.target.value })}
                          style={{ width: "auto" }}
                        />
                        <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>to</span>
                        <input
                          type="time"
                          value={schedule.end_time}
                          onChange={(e) => updateSchedule(schedule.id, { end_time: e.target.value })}
                          style={{ width: "auto" }}
                        />
                      </div>
                    </div>

                    <div>
                      <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: "0.3rem" }}>Rule mode</div>
                      <select
                        value={schedule.mode}
                        onChange={(e) =>
                          updateSchedule(schedule.id, {
                            mode: e.target.value as ScheduleRoutine["mode"],
                          })
                        }
                      >
                        <option value="block_selected">Block selected apps &amp; categories</option>
                        <option value="pause_internet">Pause internet during this window</option>
                        <option value="allow_only">Allow only selected apps (focus / bedtime)</option>
                      </select>
                    </div>
                  </div>

                  {/* Mode-specific controls */}
                  {schedule.mode === "block_selected" && (
                    <div style={{ display: "grid", gap: "0.65rem", paddingTop: "0.55rem", borderTop: "1px solid var(--border)" }}>
                      <div>
                        <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: "0.3rem" }}>
                          Blocked web categories during this schedule:
                        </div>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                          {webCategories.map((cat) => {
                            const selected = schedule.blocked_categories.includes(cat.id);
                            return (
                              <button
                                key={cat.id}
                                type="button"
                                className={selected ? "" : "secondary"}
                                style={{ padding: "0.22rem 0.55rem", fontSize: "0.78rem" }}
                                onClick={() => toggleScheduleCategory(schedule, cat.id)}
                              >
                                {cat.label}
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      <div>
                        <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: "0.3rem" }}>
                          Blocked websites (optional):
                        </div>
                        <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", marginBottom: "0.35rem" }}>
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
                            Add domain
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

                  {/* Apps picker (for block_selected, allow_only, or optional extra blocked apps on pause_internet) */}
                  <div style={{ paddingTop: "0.55rem", marginTop: "0.55rem", borderTop: "1px solid var(--border)" }}>
                    <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: "0.3rem" }}>
                      {schedule.mode === "allow_only"
                        ? "Allowed apps during this schedule (calls, system & SproutShield are always allowed):"
                        : "Apps blocked during this schedule:"}
                    </div>
                    <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", marginBottom: "0.4rem" }}>
                      <input
                        type="text"
                        list="recent-apps-screentime"
                        placeholder={schedule.mode === "allow_only" ? "e.g. com.google.android.apps.classroom" : "e.g. youtube, roblox, discord"}
                        value={appDraft}
                        onChange={(e) => setAppDrafts((prev) => ({ ...prev, [schedule.id]: e.target.value }))}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            addScheduleApp(schedule, appField, appDraft);
                          }
                        }}
                        style={{ flex: 1, minWidth: 190 }}
                      />
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => addScheduleApp(schedule, appField, appDraft)}
                      >
                        Add app
                      </button>
                    </div>

                    {schedule.mode !== "allow_only" && (
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", marginBottom: "0.45rem" }}>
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
                    )}

                    {schedule[appField].length > 0 && (
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem" }}>
                        {schedule[appField].map((target) => {
                          const display = formatFriendlyAppTarget(target);
                          return (
                            <span
                              key={target}
                              className={`badge ${schedule.mode === "allow_only" ? "badge-green" : "badge-red"}`}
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
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 3. Daily Time Limits */}
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Daily Screen Time Limits</h2>
        <p style={{ color: "var(--muted)", fontSize: "0.88rem", marginTop: "0.25rem", marginBottom: "0.9rem" }}>
          Set a daily screen-time budget for {deviceName || "this device"} or cap specific apps per day (resets at midnight).
        </p>

        <div style={{ marginBottom: "1rem", paddingBottom: "1rem", borderBottom: "1px solid var(--border)" }}>
          <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer", marginBottom: "0.5rem" }}>
            <input
              type="checkbox"
              checked={screenTime.daily_limit_minutes !== null}
              onChange={(e) =>
                onChange({
                  ...screenTime,
                  daily_limit_minutes: e.target.checked ? 120 : null,
                })
              }
              style={{ width: "auto" }}
            />
            <strong>Limit total daily screen time</strong>
          </label>

          {screenTime.daily_limit_minutes !== null && (
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap", marginLeft: "1.5rem" }}>
              {DAILY_CAP_PRESETS.map((p) => (
                <button
                  key={p.minutes}
                  type="button"
                  className={screenTime.daily_limit_minutes === p.minutes ? "" : "secondary"}
                  style={{ padding: "0.25rem 0.6rem", fontSize: "0.82rem" }}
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
                <span style={{ fontSize: "0.84rem", color: "var(--muted)" }}>minutes / day</span>
              </div>
            </div>
          )}
        </div>

        <div>
          <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.45rem" }}>Per-app daily limits</div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              addOrUpdateAppLimit(limitTarget, parseInt(limitMinutes, 10));
            }}
            style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.65rem" }}
          >
            <input
              type="text"
              list="recent-apps-screentime"
              placeholder="App name (e.g. youtube, roblox, tiktok)"
              value={limitTarget}
              onChange={(e) => setLimitTarget(e.target.value)}
              style={{ flex: 1, minWidth: 200 }}
            />
            <input
              type="number"
              min={1}
              max={1440}
              value={limitMinutes}
              onChange={(e) => setLimitMinutes(e.target.value)}
              style={{ width: 90 }}
              aria-label="Daily limit in minutes"
            />
            <span style={{ alignSelf: "center", fontSize: "0.84rem", color: "var(--muted)" }}>min/day</span>
            <button type="submit">
              <Clock size={15} />
              Set limit
            </button>
          </form>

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
                      <span className="badge badge-amber">{lim.daily_minutes} min / day</span>
                    </span>
                    <button
                      type="button"
                      className="danger"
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

        <datalist id="recent-apps-screentime">
          {recentApps.map((app) => (
            <option key={app} value={app} />
          ))}
        </datalist>
      </div>
    </div>
  );
}
