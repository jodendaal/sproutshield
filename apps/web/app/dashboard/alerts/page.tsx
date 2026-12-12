"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle, X, Ban, Trash2, SlidersHorizontal, MapPin } from "lucide-react";
import { api, Alert, Family, PolicyRule } from "@/lib/api";
import ParentGuidanceCard from "@/components/ParentGuidanceCard";
import PushNotificationsCard from "@/components/PushNotificationsCard";
import { formatAlertSummary, getAppDisplayName } from "@/lib/apps";
import { formatCategory, formatRelative, parseUtcDate } from "@/lib/format";

const PAGE_SIZE_OPTIONS = [10, 25, 50, 100];
const POLICY_BLOCK_CATEGORIES = new Set(["app_blocked", "web_blocked", "screen_time"]);
const INFORMATIONAL_CATEGORIES = new Set(["geofence", "check_in"]);

function isPolicyBlockCategory(category: string): boolean {
  return POLICY_BLOCK_CATEGORIES.has((category || "").trim().toLowerCase());
}

function isInformationalCategory(category: string): boolean {
  return INFORMATIONAL_CATEGORIES.has((category || "").trim().toLowerCase());
}

function isNonActionableCategory(category: string): boolean {
  return isPolicyBlockCategory(category) || isInformationalCategory(category);
}

interface AlertGroup {
  id: string;
  category: string;
  severity: string;
  summary: string;
  appName: string | null;
  confidence: number | null;
  deviceId: string;
  firstAt: string;
  lastAt: string;
  count: number;
  reviewed: boolean;
  llmTriaged: boolean;
  localOverride: boolean;
  alerts: Alert[];
}

function formatConfidence(value: number | null): string {
  if (value == null) return "—";
  return `${Math.round(value * 100)}%`;
}

function groupAlerts(alerts: Alert[]): AlertGroup[] {
  if (alerts.length === 0) return [];
  const sorted = [...alerts].sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime());
  const byKey = new Map<string, AlertGroup>();

  for (const alert of sorted) {
    const dt = parseUtcDate(alert.created_at);
    const dayKey = `${dt.getFullYear()}-${dt.getMonth() + 1}-${dt.getDate()}`;
    const key = `${alert.device_id}|${alert.category.toLowerCase()}|${alert.summary.trim().toLowerCase()}|${dayKey}`;
    const existing = byKey.get(key);

    if (!existing) {
      byKey.set(key, {
        id: alert.id,
        category: alert.category,
        severity: alert.severity,
        summary: alert.summary,
        appName: alert.app_name || null,
        confidence: alert.confidence,
        deviceId: alert.device_id,
        firstAt: alert.created_at,
        lastAt: alert.created_at,
        count: 1,
        reviewed: Boolean(alert.acknowledged_at) || isNonActionableCategory(alert.category),
        llmTriaged: Boolean(alert.llm_triaged),
        localOverride: Boolean(alert.local_override),
        alerts: [alert],
      });
    } else {
      existing.alerts.push(alert);
      existing.lastAt = alert.created_at;
      existing.count += 1;
      existing.reviewed = existing.reviewed && (Boolean(alert.acknowledged_at) || isNonActionableCategory(alert.category));
      existing.llmTriaged = existing.llmTriaged || Boolean(alert.llm_triaged);
      existing.localOverride = existing.localOverride || Boolean(alert.local_override);
      if (!existing.appName && alert.app_name) existing.appName = alert.app_name;
      if (alert.confidence != null) {
        existing.confidence =
          existing.confidence == null ? alert.confidence : Math.max(existing.confidence, alert.confidence);
      }
    }
  }

  return Array.from(byKey.values()).sort(
    (a, b) => parseUtcDate(b.lastAt).getTime() - parseUtcDate(a.lastAt).getTime()
  );
}

export default function AlertsPage() {
  const router = useRouter();
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [family, setFamily] = useState<Family | null>(null);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(25);

  const [q, setQ] = useState("");
  const [reviewFilter, setReviewFilter] = useState<"unreviewed" | "location" | "blocked" | "all">("unreviewed");
  const [severity, setSeverity] = useState<string>("all");
  const [deviceFilter, setDeviceFilter] = useState<string>("all");
  const [showMoreFilters, setShowMoreFilters] = useState(false);
  const [showFilterSheet, setShowFilterSheet] = useState(false);
  const [confidenceMin, setConfidenceMin] = useState("");
  const [confidenceMax, setConfidenceMax] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [sortMode, setSortMode] = useState<"newest" | "oldest" | "severity">("newest");

  const [selectedGroup, setSelectedGroup] = useState<AlertGroup | null>(null);
  const [selectedGroups, setSelectedGroups] = useState<AlertGroup[]>([]);
  const [acknowledging, setAcknowledging] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [familyId, setFamilyId] = useState<string | null>(null);

  useEffect(() => {
    if (!showFilterSheet) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setShowFilterSheet(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [showFilterSheet]);

  useEffect(() => {
    let cancelled = false;
    async function resolveFamily() {
      try {
        let id = localStorage.getItem("sproutshield_family_id");
        if (!id) {
          const families: Family[] = await api.listFamilies();
          if (families.length > 0) {
            id = families[0].id;
            localStorage.setItem("sproutshield_family_id", id);
          }
        }
        if (!cancelled) {
          setFamilyId(id);
          if (!id) setLoading(false);
        }
      } catch (err: any) {
        if (!cancelled) {
          setError(err.message);
          setLoading(false);
        }
      }
    }
    resolveFamily();
    return () => {
      cancelled = true;
    };
  }, []);

  const deviceNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    family?.devices.forEach((d) => (map[d.id] = d.name));
    return map;
  }, [family]);

  const devicePersonMap = useMemo(() => {
    const memberByUserId = new Map((family?.members || []).map((m) => [m.user_id, m.name]));
    const map: Record<string, string> = {};
    family?.devices.forEach((d) => {
      if (d.child_user_id) {
        const person = memberByUserId.get(d.child_user_id);
        if (person) map[d.id] = person;
      }
    });
    return map;
  }, [family]);

  function formatDeviceWithPerson(deviceId: string): string {
    const deviceName = deviceNameMap[deviceId] || deviceId.slice(0, 8);
    const person = devicePersonMap[deviceId];
    return person ? `${person} (${deviceName})` : deviceName;
  }

  const hasFilters = q || severity !== "all" || deviceFilter !== "all" || confidenceMin || confidenceMax || fromDate || toDate;
  const activeBucket =
    reviewFilter === "unreviewed"
      ? "safety"
      : reviewFilter === "location"
      ? "location"
      : reviewFilter === "blocked"
      ? "blocked"
      : "all";

  useEffect(() => {
    async function load() {
      if (!familyId) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setError("");
      try {
        const [result, fam] = await Promise.all([
          api.listAlerts(familyId, {
            skip: 0,
            limit: 200,
            q: q || undefined,
            severity: severity === "all" ? undefined : severity,
            device_id: deviceFilter === "all" ? undefined : deviceFilter,
            unacknowledged_only: reviewFilter === "unreviewed" ? true : undefined,
            bucket: activeBucket,
            confidence_min: confidenceMin ? parseFloat(confidenceMin) / 100 : undefined,
            confidence_max: confidenceMax ? parseFloat(confidenceMax) / 100 : undefined,
            from_date: fromDate || undefined,
            to_date: toDate ? `${toDate}T23:59:59Z` : undefined,
            sort_by: "created_at",
            sort_order: "desc",
          }),
          api.getFamily(familyId),
        ]);
        setAlerts(result.items);
        setTotal(result.total);
        setFamily(fam);
      } catch (err: any) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [familyId, q, reviewFilter, severity, deviceFilter, confidenceMin, confidenceMax, fromDate, toDate]);

  const groupedAlerts = useMemo(() => groupAlerts(alerts), [alerts]);
  const sortedGroups = useMemo(() => {
    const rank: Record<string, number> = { high: 0, review: 1, medium: 2, low: 3 };
    const list = [...groupedAlerts];
    if (sortMode === "oldest") {
      list.sort((a, b) => parseUtcDate(a.firstAt).getTime() - parseUtcDate(b.firstAt).getTime());
    } else if (sortMode === "severity") {
      list.sort(
        (a, b) =>
          (rank[a.severity] ?? 9) - (rank[b.severity] ?? 9) ||
          parseUtcDate(b.firstAt).getTime() - parseUtcDate(a.firstAt).getTime()
      );
    }
    return list;
  }, [groupedAlerts, sortMode]);
  const pagedGroups = useMemo(
    () => sortedGroups.slice(page * pageSize, (page + 1) * pageSize),
    [sortedGroups, page, pageSize]
  );

  function formatGroupTime(group: AlertGroup): string {
    if (group.count === 1) return formatRelative(group.firstAt);
    const first = parseUtcDate(group.firstAt);
    const last = parseUtcDate(group.lastAt);
    const opts: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit" };
    return `${first.toLocaleDateString()} ${first.toLocaleTimeString(undefined, opts)}–${last.toLocaleTimeString(undefined, opts)}`;
  }

  async function refreshAlerts() {
    if (!familyId) return;
    const result = await api.listAlerts(familyId, {
      skip: 0,
      limit: 200,
      q: q || undefined,
      severity: severity === "all" ? undefined : severity,
      device_id: deviceFilter === "all" ? undefined : deviceFilter,
      unacknowledged_only: reviewFilter === "unreviewed" ? true : undefined,
      bucket: activeBucket,
      confidence_min: confidenceMin ? parseFloat(confidenceMin) / 100 : undefined,
      confidence_max: confidenceMax ? parseFloat(confidenceMax) / 100 : undefined,
      from_date: fromDate || undefined,
      to_date: toDate ? `${toDate}T23:59:59Z` : undefined,
      sort_by: "created_at",
      sort_order: "desc",
    });
    setAlerts(result.items);
    setTotal(result.total);
    setSelectedGroups([]);
    window.dispatchEvent(new Event("sproutshield:alerts-updated"));
  }

  async function acknowledgeGroup(group: AlertGroup) {
    if (!familyId) return;
    setAcknowledging(true);
    try {
      await api.bulkAcknowledgeAlerts(familyId, group.alerts.map((a) => a.id));
      await refreshAlerts();
      setSelectedGroup(null);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setAcknowledging(false);
    }
  }

  async function handleBulkAcknowledge(all: boolean) {
    if (!familyId) return;
    const ids = all ? undefined : selectedGroups.flatMap((g) => g.alerts.map((a) => a.id));
    if (!all && (!ids || ids.length === 0)) return;
    setBulkBusy(true);
    setError("");
    try {
      await api.bulkAcknowledgeAlerts(familyId, ids);
      setPage(0);
      await refreshAlerts();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBulkBusy(false);
    }
  }

  async function handleBulkDelete(all: boolean) {
    if (!familyId) return;
    const ids = all ? undefined : selectedGroups.flatMap((g) => g.alerts.map((a) => a.id));
    if (!all && (!ids || ids.length === 0)) return;
    const msg = all
      ? "Delete ALL alerts for this family? This cannot be undone."
      : `Delete ${ids!.length} selected alert${ids!.length === 1 ? "" : "s"}? This cannot be undone.`;
    if (!confirm(msg)) return;
    setBulkBusy(true);
    setError("");
    try {
      await api.bulkDeleteAlerts(familyId, ids, all);
      setSelectedGroup(null);
      setPage(0);
      await refreshAlerts();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBulkBusy(false);
    }
  }


  const [blockingApp, setBlockingApp] = useState<string | null>(null);

  async function blockAppAndSave(group: AlertGroup) {
    if (!group.appName) return;
    setBlockingApp(group.appName);
    setError("");
    try {
      const policy = await api.getDevicePolicy(group.deviceId);
      const target = group.appName;
      const existing = (policy.rules || []).some(
        (r: PolicyRule) => r.type === "app" && r.action === "block" && r.target === target
      );
      if (!existing) {
        await api.updateDevicePolicy(group.deviceId, {
          ...policy,
          rules: [...(policy.rules || []), { type: "app", action: "block", target, details: {} }],
        });
      }
      router.push(`/dashboard/devices/${group.deviceId}/policy`);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBlockingApp(null);
    }
  }


  const totalPages = Math.max(1, Math.ceil(groupedAlerts.length / pageSize));

  const activeFilterCount =
    (q.trim() ? 1 : 0) +
    (severity !== "all" ? 1 : 0) +
    (deviceFilter !== "all" ? 1 : 0) +
    (sortMode !== "newest" ? 1 : 0) +
    (confidenceMin ? 1 : 0) +
    (confidenceMax ? 1 : 0) +
    (fromDate ? 1 : 0) +
    (toDate ? 1 : 0);

  function clearFilters() {
    setQ("");
    setSeverity("all");
    setDeviceFilter("all");
    setSortMode("newest");
    setConfidenceMin("");
    setConfidenceMax("");
    setFromDate("");
    setToDate("");
    setPage(0);
  }

  return (
    <div className="container">
      <div className="alerts-header">
        <div>
          <h1 style={{ margin: 0 }}>Alerts</h1>
          <p className="alerts-header-subtitle" style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
            Click any alert to inspect details, acknowledge it, or adjust device rules.
          </p>
        </div>
        <button
          type="button"
          className="secondary alerts-mobile-filter-btn"
          onClick={() => setShowFilterSheet(true)}
          aria-label="Open alert filters"
        >
          <SlidersHorizontal size={15} />
          Filters
          {activeFilterCount > 0 && (
            <span className="alerts-filter-count">{activeFilterCount}</span>
          )}
        </button>
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}

      <PushNotificationsCard />

      <div className="card alerts-filter-card" style={{ marginBottom: "1rem", padding: "0.85rem 1rem" }}>
        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "center" }}>
          {/* Segmented review status control */}
          <div
            role="group"
            aria-label="Review status filter"
            className="alerts-tabs"
          >
            {[
              { value: "unreviewed" as const, label: "Needs review" },
              { value: "location" as const, label: "Location & check-ins" },
              { value: "blocked" as const, label: "Blocked activity" },
              { value: "all" as const, label: "All alerts" },
            ].map((opt) => {
              const active = reviewFilter === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => { setReviewFilter(opt.value); setPage(0); }}
                  style={{
                    padding: "0.35rem 0.7rem",
                    fontSize: "0.85rem",
                    borderRadius: "0.375rem",
                    background: active ? "#ffffff" : "transparent",
                    color: active ? "var(--text)" : "var(--muted)",
                    fontWeight: active ? 600 : 500,
                    boxShadow: active ? "0 1px 2px rgba(0,0,0,0.08)" : "none",
                  }}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

          <div className="alerts-desktop-filters">
            <select
            aria-label="Filter by severity"
            value={severity}
            onChange={(e) => { setSeverity(e.target.value); setPage(0); }}
            className="input"
            style={{ width: "auto", minWidth: 135, padding: "0.4rem 0.65rem", fontSize: "0.875rem" }}
          >
            <option value="all">All severities</option>
            <option value="high">High</option>
            <option value="review">Review</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>

          <select
            aria-label="Filter alerts by device"
            value={deviceFilter}
            onChange={(e) => { setDeviceFilter(e.target.value); setPage(0); }}
            className="input"
            style={{ width: "auto", minWidth: 145, padding: "0.4rem 0.65rem", fontSize: "0.875rem" }}
          >
            <option value="all">All devices</option>
            {family?.devices.map((d) => (
              <option key={d.id} value={d.id}>
                {devicePersonMap[d.id] ? `${d.name} (${devicePersonMap[d.id]})` : d.name}
              </option>
            ))}
          </select>

          <input
            id="alert-search"
            type="text"
            placeholder="Search alerts…"
            value={q}
            onChange={(e) => { setQ(e.target.value); setPage(0); }}
            className="input"
            style={{ flex: "1 1 180px", minWidth: 160, maxWidth: 280, padding: "0.4rem 0.65rem", fontSize: "0.875rem" }}
          />

          <select
            aria-label="Sort alerts"
            value={sortMode}
            onChange={(e) => { setSortMode(e.target.value as "newest" | "oldest" | "severity"); setPage(0); }}
            className="input"
            style={{ width: "auto", minWidth: 150, padding: "0.4rem 0.65rem", fontSize: "0.875rem" }}
          >
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
            <option value="severity">Most severe first</option>
          </select>
          <button
            type="button"
            className="secondary"
            onClick={() => setShowMoreFilters((v) => !v)}
            style={{ marginLeft: "auto", padding: "0.4rem 0.75rem", fontSize: "0.85rem", color: "var(--muted)" }}
          >
            <SlidersHorizontal size={14} />
            {showMoreFilters ? "Hide filters" : "More filters"}
          </button>

          {hasFilters && (
            <button
              type="button"
              className="secondary"
              onClick={clearFilters}
              style={{ padding: "0.4rem 0.7rem", fontSize: "0.85rem" }}
            >
              Clear
            </button>
          )}
          </div>
        </div>

        {showMoreFilters && (
          <div
            className="alerts-desktop-more-filters"
            style={{
              display: "flex",
              gap: "0.75rem",
              flexWrap: "wrap",
              alignItems: "flex-end",
              marginTop: "0.75rem",
              paddingTop: "0.75rem",
              borderTop: "1px solid var(--border)",
            }}
          >
            <div style={{ flex: "0 1 110px", minWidth: 90 }}>
              <label htmlFor="conf-min" style={{ fontSize: "0.8rem" }}>Min conf %</label>
              <input
                id="conf-min"
                type="number"
                min={0}
                max={100}
                placeholder="0"
                value={confidenceMin}
                onChange={(e) => { setConfidenceMin(e.target.value); setPage(0); }}
                className="input"
              />
            </div>
            <div style={{ flex: "0 1 110px", minWidth: 90 }}>
              <label htmlFor="conf-max" style={{ fontSize: "0.8rem" }}>Max conf %</label>
              <input
                id="conf-max"
                type="number"
                min={0}
                max={100}
                placeholder="100"
                value={confidenceMax}
                onChange={(e) => { setConfidenceMax(e.target.value); setPage(0); }}
                className="input"
              />
            </div>
            <div style={{ flex: "0 1 165px", minWidth: 140 }}>
              <label htmlFor="from-date" style={{ fontSize: "0.8rem" }}>From</label>
              <input
                id="from-date"
                type="date"
                value={fromDate}
                onChange={(e) => { setFromDate(e.target.value); setPage(0); }}
                className="input"
              />
            </div>
            <div style={{ flex: "0 1 165px", minWidth: 140 }}>
              <label htmlFor="to-date" style={{ fontSize: "0.8rem" }}>To</label>
              <input
                id="to-date"
                type="date"
                value={toDate}
                onChange={(e) => { setToDate(e.target.value); setPage(0); }}
                className="input"
              />
            </div>
          </div>
        )}
      </div>

      {activeFilterCount > 0 && (
        <div className="alerts-active-chips">
          {q.trim() && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setQ(""); setPage(0); }}>
              Search: &ldquo;{q.trim()}&rdquo;
              <X size={12} />
            </button>
          )}
          {severity !== "all" && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setSeverity("all"); setPage(0); }}>
              Severity: {severity}
              <X size={12} />
            </button>
          )}
          {deviceFilter !== "all" && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setDeviceFilter("all"); setPage(0); }}>
              Device: {deviceNameMap[deviceFilter] || deviceFilter.slice(0, 8)}
              <X size={12} />
            </button>
          )}
          {sortMode !== "newest" && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setSortMode("newest"); setPage(0); }}>
              Sort: {sortMode === "oldest" ? "Oldest first" : "Most severe"}
              <X size={12} />
            </button>
          )}
          {confidenceMin && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setConfidenceMin(""); setPage(0); }}>
              Min conf: {confidenceMin}%
              <X size={12} />
            </button>
          )}
          {confidenceMax && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setConfidenceMax(""); setPage(0); }}>
              Max conf: {confidenceMax}%
              <X size={12} />
            </button>
          )}
          {fromDate && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setFromDate(""); setPage(0); }}>
              From: {fromDate}
              <X size={12} />
            </button>
          )}
          {toDate && (
            <button type="button" className="alerts-filter-chip" onClick={() => { setToDate(""); setPage(0); }}>
              To: {toDate}
              <X size={12} />
            </button>
          )}
          {activeFilterCount >= 2 && (
            <button
              type="button"
              className="secondary"
              onClick={clearFilters}
              style={{ padding: "0.25rem 0.55rem", fontSize: "0.78rem", borderRadius: "9999px" }}
            >
              Clear all
            </button>
          )}
        </div>
      )}

      <div className="card">
        {groupedAlerts.length > 0 && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: "0.5rem",
              marginBottom: "0.75rem",
            }}
          >
            <span style={{ color: "var(--muted)", fontSize: "0.875rem" }}>
              {selectedGroups.length > 0
                ? `${selectedGroups.length} alert${selectedGroups.length === 1 ? "" : "s"} selected`
                : "Tap an alert for details. Checkboxes pick several at once."}
            </span>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              {selectedGroups.length > 0 ? (
                <>
                  {reviewFilter !== "location" && reviewFilter !== "blocked" && (
                    <button
                      type="button"
                      disabled={bulkBusy}
                      onClick={() => handleBulkAcknowledge(false)}
                      style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
                    >
                      <CheckCircle size={14} />
                      Mark selected reviewed
                    </button>
                  )}
                  <button
                    type="button"
                    className="secondary"
                    disabled={bulkBusy}
                    onClick={() => handleBulkDelete(false)}
                    style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem", color: "var(--danger)" }}
                  >
                    <Trash2 size={14} />
                    Delete selected
                  </button>
                </>
              ) : (
                <>
                  {reviewFilter !== "location" && reviewFilter !== "blocked" && (
                    <button
                      type="button"
                      className="secondary"
                      disabled={bulkBusy}
                      onClick={() => handleBulkAcknowledge(true)}
                      style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
                    >
                      <CheckCircle size={14} />
                      Mark all reviewed
                    </button>
                  )}
                  <button
                    type="button"
                    className="secondary"
                    disabled={bulkBusy}
                    onClick={() => handleBulkDelete(true)}
                    style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem", color: "var(--danger)" }}
                  >
                    <Trash2 size={14} />
                    Delete all
                  </button>
                </>
              )}
            </div>
          </div>
        )}
        {loading && alerts.length === 0 ? (
          <p>Loading…</p>
        ) : groupedAlerts.length === 0 ? (
          <p style={{ color: "var(--muted)" }}>
            {hasFilters
              ? "No alerts match the current filters."
              : reviewFilter === "location"
              ? "No location arrivals, departures, or check-ins recorded yet."
              : reviewFilter === "blocked"
              ? "No blocked apps or websites recorded yet."
              : "No safety alerts need your attention right now."}
          </p>
        ) : (
          <ul className="list">
            {pagedGroups.map((group) => {
              const isSelected = selectedGroups.some((g) => g.id === group.id);
              return (
                <li
                  key={group.id}
                  style={{
                    display: "flex",
                    alignItems: "flex-start",
                    gap: "0.75rem",
                    cursor: "pointer",
                  }}
                  onClick={() => setSelectedGroup(group)}
                >
                  <input
                    type="checkbox"
                    checked={isSelected}
                    aria-label={`Select alert ${group.summary}`}
                    onClick={(e) => e.stopPropagation()}
                    onChange={() =>
                      setSelectedGroups((prev) =>
                        prev.some((g) => g.id === group.id)
                          ? prev.filter((g) => g.id !== group.id)
                          : [...prev, group]
                      )
                    }
                    style={{ width: "auto", marginTop: "0.25rem" }}
                  />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", flexWrap: "wrap" }}>
                      {isInformationalCategory(group.category) ? (
                        <span
                          className="badge"
                          style={{
                            background: "#eff6ff",
                            color: "#1d4ed8",
                          }}
                        >
                          Info
                        </span>
                      ) : (
                        <span
                          className={`badge ${
                            group.severity === "high"
                              ? "badge-red"
                              : group.severity === "medium"
                              ? "badge-amber"
                              : "badge-green"
                          }`}
                        >
                          {group.severity}
                        </span>
                      )}
                      <strong>{formatCategory(group.category)}</strong>
                      {group.llmTriaged && (
                        <span
                          className="badge"
                          style={{
                            background: group.localOverride ? "#fff7ed" : "#ede9fe",
                            color: group.localOverride ? "#9a3412" : "#5b21b6",
                          }}
                        >
                          {group.localOverride ? "AI (override)" : "AI"}
                        </span>
                      )}
                      {isPolicyBlockCategory(group.category) ? (
                        <span
                          className="badge"
                          style={{
                            marginLeft: "auto",
                            background: "#f1f5f9",
                            color: "#475569",
                          }}
                        >
                          Logged
                        </span>
                      ) : isInformationalCategory(group.category) ? (
                        <span
                          className="badge"
                          style={{
                            marginLeft: "auto",
                            background: "#f1f5f9",
                            color: "#475569",
                          }}
                        >
                          Update
                        </span>
                      ) : (
                        <span
                          className={`badge ${group.reviewed ? "badge-green" : "badge-amber"}`}
                          style={{ marginLeft: "auto" }}
                        >
                          {group.reviewed ? "Reviewed" : "Needs review"}
                        </span>
                      )}
                    </div>
                    <div style={{ fontSize: "0.9rem", marginTop: "0.25rem" }}>{formatAlertSummary(group.summary)}</div>
                    <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: "0.25rem" }}>
                      {group.appName ? `${getAppDisplayName(group.appName)} · ` : ""}
                      {formatDeviceWithPerson(group.deviceId)} · {formatGroupTime(group)}
                      {group.count > 1 ? ` · ${group.count}×` : ""}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div
        className="card"
        style={{ marginTop: "1rem", display: "flex", gap: "0.75rem", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}
      >
        <div>
          Page <strong>{page + 1}</strong> of <strong>{totalPages}</strong> — {groupedAlerts.length} group{groupedAlerts.length === 1 ? "" : "s"} ({total} alert{total === 1 ? "" : "s"})
        </div>
        <div style={{ display: "flex", gap: "0.4rem", alignItems: "center", flexWrap: "wrap" }}>
          <button className="secondary" style={{ padding: "0.35rem 0.65rem", fontSize: "0.85rem" }} onClick={() => setPage(0)} disabled={page === 0}>First</button>
          <button className="secondary" style={{ padding: "0.35rem 0.65rem", fontSize: "0.85rem" }} onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0}>Previous</button>
          <button className="secondary" style={{ padding: "0.35rem 0.65rem", fontSize: "0.85rem" }} onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))} disabled={page >= totalPages - 1}>Next</button>
          <button className="secondary" style={{ padding: "0.35rem 0.65rem", fontSize: "0.85rem" }} onClick={() => setPage(totalPages - 1)} disabled={page >= totalPages - 1}>Last</button>
          <select
            value={pageSize}
            onChange={(e) => { setPageSize(parseInt(e.target.value, 10)); setPage(0); }}
            className="input"
            style={{ width: "auto", padding: "0.35rem 0.6rem", fontSize: "0.85rem" }}
          >
            {PAGE_SIZE_OPTIONS.map((s) => (
              <option key={s} value={s}>{s} / page</option>
            ))}
          </select>
        </div>
      </div>

      {selectedGroup && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            backgroundColor: "rgba(0,0,0,0.4)",
            display: "flex",
            justifyContent: "flex-end",
            zIndex: 50,
          }}
          onClick={(e) => {
            if (e.target === e.currentTarget) setSelectedGroup(null);
          }}
          role="dialog"
          aria-modal="true"
        >
          <div
            className="card"
            style={{
              width: "100%",
              maxWidth: 420,
              height: "100%",
              borderRadius: 0,
              overflowY: "auto",
              display: "flex",
              flexDirection: "column",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "1rem" }}>
              <div>
                <h2 style={{ margin: 0 }}>Alert details</h2>
                <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.85rem" }}>
                  {parseUtcDate(selectedGroup.firstAt).toLocaleString()}
                </p>
              </div>
              <button
                onClick={() => setSelectedGroup(null)}
                aria-label="Close"
                className="secondary"
                style={{ padding: "0.25rem 0.5rem" }}
              >
                <X size={16} />
              </button>
            </div>

            <div style={{ marginBottom: "1rem" }}>
              <span
                className="badge"
                style={{
                  background: isInformationalCategory(selectedGroup.category)
                    ? "#eff6ff"
                    : selectedGroup.severity === "high"
                    ? "#fee2e2"
                    : selectedGroup.severity === "medium"
                    ? "#fef3c7"
                    : "#dcfce7",
                  color: isInformationalCategory(selectedGroup.category)
                    ? "#1d4ed8"
                    : selectedGroup.severity === "high"
                    ? "#991b1b"
                    : selectedGroup.severity === "medium"
                    ? "#92400e"
                    : "#166534",
                }}
              >
                {isInformationalCategory(selectedGroup.category) ? "INFO" : selectedGroup.severity.toUpperCase()}
              </span>
              <span style={{ marginLeft: "0.5rem", fontWeight: 600 }}>{formatCategory(selectedGroup.category)}</span>
              {selectedGroup.llmTriaged && (
                <span
                  className="badge"
                  style={{ marginLeft: "0.5rem", background: selectedGroup.localOverride ? "#fff7ed" : "#ede9fe", color: selectedGroup.localOverride ? "#9a3412" : "#5b21b6" }}
                >
                  {selectedGroup.localOverride ? "AI triaged (override)" : "AI triaged"}
                </span>
              )}
            </div>

            <p style={{ fontSize: "1rem", marginBottom: "1rem" }}>{formatAlertSummary(selectedGroup.summary)}</p>

            <div style={{ color: "var(--muted)", fontSize: "0.9rem", marginBottom: "1rem" }}>
              <div>
                Status:{" "}
                <strong>
                  {isInformationalCategory(selectedGroup.category)
                    ? "Informational (no review needed)"
                    : isPolicyBlockCategory(selectedGroup.category)
                    ? "Logged (policy block)"
                    : selectedGroup.reviewed
                    ? "Reviewed"
                    : "Needs review"}
                </strong>
              </div>
              {selectedGroup.appName && (
                <div>App: <strong>{getAppDisplayName(selectedGroup.appName)}</strong></div>
              )}
              {devicePersonMap[selectedGroup.deviceId] && (
                <div>Person: <strong>{devicePersonMap[selectedGroup.deviceId]}</strong></div>
              )}
              <div>Device: {deviceNameMap[selectedGroup.deviceId] || selectedGroup.deviceId.slice(0, 8)}</div>
              <div>Occurrences: {selectedGroup.count}</div>
              <details style={{ marginTop: "0.5rem" }}>
                <summary style={{ cursor: "pointer", fontSize: "0.85rem" }}>Technical details</summary>
                <div style={{ marginTop: "0.4rem", fontSize: "0.85rem" }}>
                  <div>
                    Detection:{" "}
                    <strong>
                      {selectedGroup.llmTriaged
                        ? selectedGroup.localOverride
                          ? "AI triaged, local override"
                          : "AI triaged"
                        : ["accessibility", "tamper", "app_blocked", "web_blocked", "manual_test", "geofence", "check_in", "screen_time"].includes(
                            selectedGroup.category.toLowerCase()
                          )
                        ? "System event"
                        : "On-device ML"}
                    </strong>
                  </div>
                  <div>Confidence: {formatConfidence(selectedGroup.confidence)}</div>
                </div>
              </details>
            </div>

            <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem", flexWrap: "wrap" }}>
              {!isNonActionableCategory(selectedGroup.category) && (
                <button
                  onClick={() => acknowledgeGroup(selectedGroup)}
                  disabled={acknowledging || selectedGroup.reviewed}
                >
                  <CheckCircle size={16} />
                  {selectedGroup.reviewed ? "Reviewed" : acknowledging ? "Saving…" : "Mark as reviewed"}
                </button>
              )}
              {isInformationalCategory(selectedGroup.category) && (
                <button
                  className="secondary"
                  onClick={() => router.push("/dashboard/location")}
                >
                  <MapPin size={16} />
                  View on Location map
                </button>
              )}
              {selectedGroup.appName && (
                <button
                  className="secondary"
                  onClick={() => blockAppAndSave(selectedGroup)}
                  disabled={blockingApp === selectedGroup.appName}
                >
                  <Ban size={16} />
                  {blockingApp === selectedGroup.appName ? "Blocking…" : "Block app"}
                </button>
              )}
            </div>

            <ParentGuidanceCard category={selectedGroup.category} />

            <h3 style={{ fontSize: "0.9rem", color: "var(--muted)", marginTop: "1rem" }}>Individual alerts</h3>
            <ul className="list" style={{ flex: 1 }}>
              {selectedGroup.alerts.map((alert) => (
                <li key={alert.id} style={{ display: "block", padding: "0.5rem 0" }}>
                  <div style={{ fontSize: "0.85rem", color: "var(--muted)" }} title={parseUtcDate(alert.created_at).toLocaleString()}>
                    {formatRelative(alert.created_at)}
                  </div>
                  <div style={{ fontSize: "0.9rem" }}>{formatAlertSummary(alert.summary)}</div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {showFilterSheet && (
        <div
          className="filter-sheet-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowFilterSheet(false);
          }}
        >
          <div
            className="filter-sheet"
            role="dialog"
            aria-modal="true"
            aria-label="Filter alerts"
          >
            <div className="filter-sheet-handle" />
            <div className="filter-sheet-header">
              <strong style={{ fontSize: "1rem" }}>Filters</strong>
              <button
                type="button"
                className="secondary"
                aria-label="Close filters"
                onClick={() => setShowFilterSheet(false)}
                style={{ padding: "0.3rem", border: "none" }}
              >
                <X size={18} />
              </button>
            </div>
            <div className="filter-sheet-body">
              <div>
                <label htmlFor="mobile-alert-search">Search</label>
                <input
                  id="mobile-alert-search"
                  type="text"
                  placeholder="Search alerts…"
                  value={q}
                  onChange={(e) => { setQ(e.target.value); setPage(0); }}
                  className="input"
                />
              </div>

              <div className="filter-sheet-grid">
                <div>
                  <label htmlFor="mobile-alert-severity">Severity</label>
                  <select
                    id="mobile-alert-severity"
                    value={severity}
                    onChange={(e) => { setSeverity(e.target.value); setPage(0); }}
                    className="input"
                  >
                    <option value="all">All severities</option>
                    <option value="high">High</option>
                    <option value="review">Review</option>
                    <option value="medium">Medium</option>
                    <option value="low">Low</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="mobile-alert-sort">Sort by</label>
                  <select
                    id="mobile-alert-sort"
                    value={sortMode}
                    onChange={(e) => { setSortMode(e.target.value as "newest" | "oldest" | "severity"); setPage(0); }}
                    className="input"
                  >
                    <option value="newest">Newest first</option>
                    <option value="oldest">Oldest first</option>
                    <option value="severity">Most severe first</option>
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor="mobile-alert-device">Device</label>
                <select
                  id="mobile-alert-device"
                  value={deviceFilter}
                  onChange={(e) => { setDeviceFilter(e.target.value); setPage(0); }}
                  className="input"
                >
                  <option value="all">All devices</option>
                  {family?.devices.map((d) => (
                    <option key={d.id} value={d.id}>
                      {devicePersonMap[d.id] ? `${d.name} (${devicePersonMap[d.id]})` : d.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="filter-sheet-grid">
                <div>
                  <label htmlFor="mobile-conf-min">Min conf %</label>
                  <input
                    id="mobile-conf-min"
                    type="number"
                    min={0}
                    max={100}
                    placeholder="0"
                    value={confidenceMin}
                    onChange={(e) => { setConfidenceMin(e.target.value); setPage(0); }}
                    className="input"
                  />
                </div>
                <div>
                  <label htmlFor="mobile-conf-max">Max conf %</label>
                  <input
                    id="mobile-conf-max"
                    type="number"
                    min={0}
                    max={100}
                    placeholder="100"
                    value={confidenceMax}
                    onChange={(e) => { setConfidenceMax(e.target.value); setPage(0); }}
                    className="input"
                  />
                </div>
              </div>

              <div className="filter-sheet-grid">
                <div>
                  <label htmlFor="mobile-from-date">From date</label>
                  <input
                    id="mobile-from-date"
                    type="date"
                    value={fromDate}
                    onChange={(e) => { setFromDate(e.target.value); setPage(0); }}
                    className="input"
                  />
                </div>
                <div>
                  <label htmlFor="mobile-to-date">To date</label>
                  <input
                    id="mobile-to-date"
                    type="date"
                    value={toDate}
                    onChange={(e) => { setToDate(e.target.value); setPage(0); }}
                    className="input"
                  />
                </div>
              </div>
            </div>
            <div className="filter-sheet-footer">
              <button
                type="button"
                className="secondary"
                disabled={activeFilterCount === 0}
                onClick={clearFilters}
              >
                Clear
              </button>
              <button
                type="button"
                onClick={() => setShowFilterSheet(false)}
                style={{ flex: 1 }}
              >
                Show {sortedGroups.length} alert{sortedGroups.length === 1 ? "" : "s"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
