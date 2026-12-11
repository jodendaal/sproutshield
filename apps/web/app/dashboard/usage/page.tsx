"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AgGridReact } from "ag-grid-react";
import type { ColDef, ICellRendererParams, SortChangedEvent } from "ag-grid-community";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
} from "recharts";
import { Eye, EyeOff, Ban, BarChart3, PieChart as PieChartIcon, Clock, Monitor, Layers, Sparkles, ChevronDown, Users } from "lucide-react";
import { api, Family, PolicyRule, UsageAppAggregate, UsageSummary } from "@/lib/api";
import { formatDuration } from "@/lib/format";
import { getAppCategory, getAppDisplayName, isLikelySystemProcess } from "@/lib/apps";

import "ag-grid-community/styles/ag-grid.css";
import "ag-grid-community/styles/ag-theme-alpine.css";

const PAGE_SIZE_OPTIONS = [10, 25, 50, 100];
const SORTABLE_COLUMNS = ["process_name", "total_seconds", "sessions"];
const CHART_COLORS = ["#0f766e", "#2563eb", "#d97706", "#7c3aed", "#db2777", "#64748b"];

const RANGE_OPTIONS: { value: Range; label: string }[] = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "week", label: "7 days" },
  { value: "month", label: "30 days" },
];

type ChartStyle = "donut" | "bar";

function formatTooltipMinutes(value: number): string {
  if (value < 1) return `${Math.round(value * 60)}s`;
  return `${value.toFixed(1)} min`;
}

interface BlockButtonProps extends ICellRendererParams<UsageAppAggregate> {
  deviceId: string;
  blocking: string | null;
  blockApp: (name: string) => void;
}

function BlockButton({ data, deviceId, blocking, blockApp }: BlockButtonProps) {
  const processName = data?.process_name;
  if (!processName) return null;

  const disabled = deviceId === "all" || blocking === processName;
  return (
    <button
      type="button"
      className="secondary"
      style={{ padding: "0.25rem 0.5rem", fontSize: "0.8rem" }}
      disabled={disabled}
      onClick={() => blockApp(processName)}
      title={deviceId === "all" ? "Select a device to block" : `Block ${data?.display_name?.trim() || getAppDisplayName(processName)}`}
    >
      <Ban size={12} />
      {blocking === processName ? "…" : "Block"}
    </button>
  );
}

type Range = "today" | "yesterday" | "week" | "month";
type Tab = "overview" | "details";

function rangeDates(range: Range) {
  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const end = new Date(start.getTime() + 24 * 60 * 60 * 1000 - 1);
  if (range === "yesterday") {
    start.setDate(start.getDate() - 1);
    end.setTime(start.getTime() + 24 * 60 * 60 * 1000 - 1);
  } else if (range === "week") {
    start.setDate(start.getDate() - 6);
  } else if (range === "month") {
    start.setDate(start.getDate() - 29);
  }
  return { from: start.toISOString(), to: end.toISOString() };
}

export default function UsagePage() {
  const router = useRouter();
  const [familyId, setFamilyId] = useState<string | null>(null);
  const [family, setFamily] = useState<Family | null>(null);
  const [summary, setSummary] = useState<UsageSummary | null>(null);
  const [entries, setEntries] = useState<UsageAppAggregate[]>([]);
  const [totalEntries, setTotalEntries] = useState(0);
  const [loading, setLoading] = useState(true);
  const [blocking, setBlocking] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState<Tab>("overview");
  const [chartStyle, setChartStyle] = useState<ChartStyle>("donut");
  const [showSystem, setShowSystem] = useState(false);

  const [range, setRange] = useState<Range>("today");
  const [selectedChildId, setSelectedChildId] = useState<string>("all");
  const [selectedDeviceIds, setSelectedDeviceIds] = useState<string[]>([]);
  const [deviceMenuOpen, setDeviceMenuOpen] = useState(false);
  const deviceMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!deviceMenuOpen) return;
    function handleOutsideClick(e: MouseEvent) {
      if (deviceMenuRef.current && !deviceMenuRef.current.contains(e.target as Node)) {
        setDeviceMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [deviceMenuOpen]);

  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(25);
  const [q, setQ] = useState("");
  const [sortBy, setSortBy] = useState("total_seconds");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");

  const { from, to } = useMemo(() => rangeDates(range), [range]);

  const children = useMemo(
    () => (family?.members || []).filter((m) => m.role !== "parent"),
    [family]
  );

  const availableDevices = useMemo(() => {
    const all = family?.devices || [];
    if (selectedChildId === "all") return all;
    return all.filter((d) => d.child_user_id === selectedChildId);
  }, [family, selectedChildId]);

  const deviceIdsParam = useMemo(
    () => (selectedDeviceIds.length > 0 ? selectedDeviceIds.join(",") : undefined),
    [selectedDeviceIds]
  );

  const childUserParam = selectedChildId === "all" ? undefined : selectedChildId;

  const singleSelectedDeviceId = useMemo(() => {
    if (selectedDeviceIds.length === 1) return selectedDeviceIds[0];
    if (selectedDeviceIds.length === 0 && availableDevices.length === 1) return availableDevices[0].id;
    return "all";
  }, [selectedDeviceIds, availableDevices]);

  function toggleDevice(id: string) {
    setSelectedDeviceIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
    setPage(0);
  }

  function selectChild(childId: string) {
    setSelectedChildId(childId);
    setSelectedDeviceIds([]);
    setPage(0);
  }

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
        if (cancelled) return;
        if (!id) {
          setLoading(false);
          return;
        }
        setFamilyId(id);
        const fam = await api.getFamily(id);
        if (!cancelled) setFamily(fam);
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

  useEffect(() => {
    if (!familyId) return;
    let cancelled = false;
    async function loadSummary() {
      setLoading(true);
      setError("");
      try {
        const sumResult = await api.getUsageSummary(familyId!, {
          device_ids: deviceIdsParam,
          child_user_id: childUserParam,
          from_date: from,
          to_date: to,
        });
        if (!cancelled) setSummary(sumResult);
      } catch (err: any) {
        if (!cancelled) setError(err.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadSummary();
    return () => {
      cancelled = true;
    };
  }, [familyId, deviceIdsParam, childUserParam, from, to]);

  useEffect(() => {
    if (!familyId) return;
    let cancelled = false;
    async function loadEntries() {
      try {
        const result = await api.listUsageApps(familyId!, {
          skip: page * pageSize,
          limit: pageSize,
          q: q || undefined,
          device_ids: deviceIdsParam,
          child_user_id: childUserParam,
          from_date: from,
          to_date: to,
          sort_by: sortBy,
          sort_order: sortOrder,
        });
        if (!cancelled) {
          setEntries(result.items);
          setTotalEntries(result.total);
        }
      } catch (err: any) {
        if (!cancelled) setError(err.message);
      }
    }
    loadEntries();
    return () => {
      cancelled = true;
    };
  }, [familyId, page, pageSize, q, sortBy, sortOrder, deviceIdsParam, childUserParam, from, to]);

  const blockApp = useCallback(
    async (processName: string) => {
      if (singleSelectedDeviceId === "all" || !family) return;
      const device = family.devices.find((d) => d.id === singleSelectedDeviceId);
      if (!device) return;
      if (!confirm(`Block "${getAppDisplayName(processName)}" on ${device.name}?`)) return;
      setBlocking(processName);
      try {
        const policy = await api.getDevicePolicy(singleSelectedDeviceId);
        const existing = (policy.rules || []).some(
          (r: PolicyRule) => r.type === "app" && r.action === "block" && r.target === processName
        );
        if (existing) {
          router.push(`/dashboard/devices/${singleSelectedDeviceId}/policy?tab=apps`);
          return;
        }
        await api.updateDevicePolicy(singleSelectedDeviceId, {
          ...policy,
          rules: [...(policy.rules || []), { type: "app", action: "block", target: processName, details: {} }],
        });
        router.push(`/dashboard/devices/${singleSelectedDeviceId}/policy?tab=apps`);
      } catch (err: any) {
        setError(err.message);
      } finally {
        setBlocking(null);
      }
    },
    [singleSelectedDeviceId, family, router]
  );

  const filteredEntries = useMemo(() => {
    if (showSystem) return entries;
    return entries.filter((e) => !isLikelySystemProcess(e.process_name));
  }, [entries, showSystem]);

  const visibleTopApps = useMemo(
    () =>
      (summary?.top_apps || []).filter((a) => showSystem || !isLikelySystemProcess(a.process_name)),
    [summary, showSystem]
  );

  const visibleTotalSeconds = useMemo(
    () =>
      showSystem
        ? summary?.total_seconds || 0
        : visibleTopApps.reduce((sum, a) => sum + a.total_seconds, 0),
    [summary, visibleTopApps, showSystem]
  );

  const columnDefs = useMemo<ColDef<UsageAppAggregate>[]>(
    () => [
      {
        headerName: "App",
        field: "process_name",
        flex: 1,
        minWidth: 160,
        valueFormatter: (p) =>
          p.data?.display_name?.trim() || (p.value ? getAppDisplayName(String(p.value)) : ""),
      },
      {
        headerName: "Category",
        colId: "category",
        width: 145,
        sortable: false,
        valueGetter: (p) => (p.data?.process_name ? getAppCategory(p.data.process_name) : "Other"),
      },
      {
        headerName: "Total time",
        field: "total_seconds",
        width: 130,
        valueFormatter: (p) => formatDuration(Number(p.value) || 0),
      },
      {
        headerName: "Share",
        colId: "share",
        width: 90,
        sortable: false,
        valueGetter: (p) => {
          const secs = Number(p.data?.total_seconds) || 0;
          if (!visibleTotalSeconds || secs <= 0) return "0%";
          return `${Math.round((secs / visibleTotalSeconds) * 100)}%`;
        },
      },
      { headerName: "Sessions", field: "sessions", width: 110 },
      {
        headerName: "Actions",
        width: 110,
        sortable: false,
        cellRenderer: BlockButton,
        cellRendererParams: {
          deviceId: singleSelectedDeviceId,
          blocking,
          blockApp,
        },
      },
    ],
    [singleSelectedDeviceId, blocking, blockApp, visibleTotalSeconds]
  );

  const handleSortChanged = (event: SortChangedEvent<UsageAppAggregate>) => {
    const sorted = event.api.getColumnState().find((c) => c.sort != null);
    if (sorted && SORTABLE_COLUMNS.includes(sorted.colId)) {
      setSortBy(sorted.colId);
      setSortOrder(sorted.sort === "asc" ? "asc" : "desc");
    } else {
      setSortBy("total_seconds");
      setSortOrder("desc");
    }
    setPage(0);
  };

  const totalPages = Math.max(1, Math.ceil(totalEntries / pageSize));

  const topAppData = useMemo(
    () =>
      visibleTopApps
        .slice(0, 8)
        .map((a) => ({
          name: getAppDisplayName(a.process_name),
          seconds: a.total_seconds,
          minutes: a.total_seconds / 60,
        })),
    [visibleTopApps]
  );

  // Group apps beyond the top 5 into "Other" so donut slices stay easy to read.
  const appDonutData = useMemo(() => {
    if (visibleTopApps.length === 0) return [];
    const top = visibleTopApps.slice(0, 5).map((a) => ({
      name: getAppDisplayName(a.process_name),
      seconds: a.total_seconds,
      minutes: a.total_seconds / 60,
    }));
    const otherSeconds = visibleTopApps.slice(5).reduce((sum, a) => sum + a.total_seconds, 0);
    if (otherSeconds > 0) {
      top.push({ name: "Other", seconds: otherSeconds, minutes: otherSeconds / 60 });
    }
    return top;
  }, [visibleTopApps]);

  const categoryData = useMemo(() => {
    const totals = new Map<string, number>();
    for (const app of visibleTopApps) {
      const cat = getAppCategory(app.process_name);
      totals.set(cat, (totals.get(cat) || 0) + app.total_seconds);
    }
    return Array.from(totals.entries())
      .map(([name, seconds]) => ({ name, seconds, minutes: seconds / 60 }))
      .sort((a, b) => b.seconds - a.seconds);
  }, [visibleTopApps]);

  const dailyData = useMemo(
    () =>
      (summary?.daily_totals || []).map((d) => ({
        date: new Date(d.date).toLocaleDateString(
          undefined,
          range === "month"
            ? { month: "short", day: "numeric" }
            : { weekday: "short", day: "numeric" }
        ),
        minutes: d.total_seconds / 60,
      })),
    [summary, range]
  );

  const deviceData = useMemo(
    () =>
      (summary?.device_totals || []).map((d) => ({
        name: d.device_name,
        seconds: d.total_seconds,
        minutes: d.total_seconds / 60,
      })),
    [summary]
  );

  const systemCount = useMemo(() => entries.filter((e) => isLikelySystemProcess(e.process_name)).length, [entries]);

  const rangeLabel = RANGE_OPTIONS.find((r) => r.value === range)?.label.toLowerCase() || "this period";
  const topAppShare =
    visibleTopApps[0] && visibleTotalSeconds > 0
      ? Math.round((visibleTopApps[0].total_seconds / visibleTotalSeconds) * 100)
      : 0;
  const dailyAvgSeconds =
    dailyData.length > 1 ? Math.round(visibleTotalSeconds / dailyData.length) : 0;

  return (
    <div className="container">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem", marginBottom: "1rem" }}>
        <div>
          <h1 style={{ margin: 0 }}>Screen time &amp; usage</h1>
          <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
            {visibleTotalSeconds > 0 && visibleTopApps[0]
              ? `${formatDuration(visibleTotalSeconds)} recorded for ${rangeLabel} — mostly ${getAppDisplayName(visibleTopApps[0].process_name)} (${topAppShare}%).`
              : `Track how time is spent across apps and devices.`}
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem" }}>
          <button
            type="button"
            onClick={() => setActiveTab("overview")}
            className={activeTab === "overview" ? "button" : "secondary"}
            style={{ padding: "0.45rem 0.9rem" }}
          >
            Overview
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("details")}
            className={activeTab === "details" ? "button" : "secondary"}
            style={{ padding: "0.45rem 0.9rem" }}
          >
            All apps ({filteredEntries.length})
          </button>
        </div>
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}

      <div className="card" style={{ marginBottom: "1rem", padding: "0.85rem 1rem" }}>
        <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap" }}>
          {/* Segmented range control */}
          <div
            role="group"
            aria-label="Time range"
            style={{
              display: "inline-flex",
              background: "var(--bg)",
              padding: "0.2rem",
              borderRadius: "0.5rem",
              border: "1px solid var(--border)",
              gap: "0.15rem",
            }}
          >
            {RANGE_OPTIONS.map((opt) => {
              const active = range === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => {
                    setRange(opt.value);
                    setPage(0);
                  }}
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

          {/* Child selector dropdown */}
          {children.length > 0 && (
            <div style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
              <Users size={15} style={{ color: "var(--muted)" }} />
              <select
                aria-label="Filter by child"
                value={selectedChildId}
                onChange={(e) => selectChild(e.target.value)}
                className="input"
                style={{ width: "auto", minWidth: 135, padding: "0.4rem 0.65rem", fontSize: "0.875rem" }}
              >
                <option value="all">Everyone</option>
                {children.map((child) => (
                  <option key={child.user_id} value={child.user_id}>
                    {child.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Compact multi-select Devices dropdown */}
          {availableDevices.length > 0 && (
            <div ref={deviceMenuRef} style={{ position: "relative" }}>
              <button
                type="button"
                className="secondary"
                onClick={() => setDeviceMenuOpen((o) => !o)}
                aria-expanded={deviceMenuOpen}
                style={{ padding: "0.4rem 0.75rem", fontSize: "0.875rem" }}
              >
                <Monitor size={15} style={{ color: "var(--muted)" }} />
                <span>
                  {selectedDeviceIds.length === 0
                    ? "All devices"
                    : selectedDeviceIds.length === 1
                    ? availableDevices.find((d) => d.id === selectedDeviceIds[0])?.name || "1 device"
                    : `${selectedDeviceIds.length} devices`}
                </span>
                <ChevronDown size={14} style={{ color: "var(--muted)" }} />
              </button>

              {deviceMenuOpen && (
                <div
                  className="card"
                  style={{
                    position: "absolute",
                    top: "calc(100% + 0.35rem)",
                    left: 0,
                    minWidth: 220,
                    padding: "0.5rem",
                    zIndex: 40,
                    boxShadow: "0 10px 25px rgba(0,0,0,0.12)",
                  }}
                >
                  <label
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: "0.5rem",
                      padding: "0.4rem 0.5rem",
                      borderRadius: "0.375rem",
                      cursor: "pointer",
                      margin: 0,
                      borderBottom: "1px solid var(--border)",
                      marginBottom: "0.25rem",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={selectedDeviceIds.length === 0}
                      onChange={() => {
                        setSelectedDeviceIds([]);
                        setPage(0);
                      }}
                      style={{ width: "auto" }}
                    />
                    <span style={{ fontWeight: 600 }}>
                      {selectedChildId === "all" ? "All devices" : "All person's devices"}
                    </span>
                  </label>
                  {availableDevices.map((d) => {
                    const checked = selectedDeviceIds.includes(d.id);
                    return (
                      <label
                        key={d.id}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: "0.5rem",
                          padding: "0.4rem 0.5rem",
                          borderRadius: "0.375rem",
                          cursor: "pointer",
                          margin: 0,
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleDevice(d.id)}
                          style={{ width: "auto" }}
                        />
                        <span>{d.name}</span>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          <button
            type="button"
            className="secondary"
            onClick={() => setShowSystem((s) => !s)}
            style={{ marginLeft: "auto", padding: "0.4rem 0.75rem", fontSize: "0.85rem", color: "var(--muted)" }}
          >
            {showSystem ? <Eye size={15} /> : <EyeOff size={15} />}
            {showSystem ? "Hide system apps" : `System apps (${systemCount})`}
          </button>
        </div>
      </div>

      {loading && !summary ? (
        <p>Loading…</p>
      ) : activeTab === "overview" ? (
        visibleTotalSeconds === 0 ? (
          <div className="card" style={{ textAlign: "center", padding: "2.5rem 1.5rem" }}>
            <Clock size={32} style={{ color: "var(--muted)", marginBottom: "0.5rem" }} />
            <h2 style={{ margin: "0 0 0.5rem" }}>No screen time recorded for {rangeLabel}</h2>
            <p style={{ color: "var(--muted)", maxWidth: 460, margin: "0 auto" }}>
              Try choosing a wider range like <strong>7 days</strong>, or check that the SproutShield child agent is running on the device.
            </p>
          </div>
        ) : (
        <>
          <div
            className="grid"
            style={{ marginBottom: "1rem", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: "1rem" }}
          >
            <div className="card">
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", color: "var(--muted)", fontSize: "0.85rem" }}>
                <Clock size={16} style={{ color: "var(--primary)" }} />
                Total screen time
              </div>
              <div style={{ fontSize: "1.6rem", fontWeight: 700, marginTop: "0.35rem" }}>
                {formatDuration(visibleTotalSeconds)}
              </div>
              {dailyAvgSeconds > 0 && (
                <div style={{ color: "var(--muted)", fontSize: "0.8rem" }}>
                  Avg {formatDuration(dailyAvgSeconds)} / day
                </div>
              )}
            </div>

            <div className="card">
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", color: "var(--muted)", fontSize: "0.85rem" }}>
                <Sparkles size={16} style={{ color: "var(--primary)" }} />
                Most used app
              </div>
              <div style={{ fontSize: "1.25rem", fontWeight: 700, marginTop: "0.35rem" }}>
                {visibleTopApps[0] ? getAppDisplayName(visibleTopApps[0].process_name) : "—"}
              </div>
              <div style={{ color: "var(--muted)", fontSize: "0.8rem" }}>
                {formatDuration(visibleTopApps[0]?.total_seconds || 0)} ({topAppShare}%)
              </div>
            </div>

            <div className="card">
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", color: "var(--muted)", fontSize: "0.85rem" }}>
                <Layers size={16} style={{ color: "var(--primary)" }} />
                Top category
              </div>
              <div style={{ fontSize: "1.25rem", fontWeight: 700, marginTop: "0.35rem" }}>
                {categoryData[0]?.name || "—"}
              </div>
              <div style={{ color: "var(--muted)", fontSize: "0.8rem" }}>
                {formatDuration(categoryData[0]?.seconds || 0)}
              </div>
            </div>

            <div className="card">
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", color: "var(--muted)", fontSize: "0.85rem" }}>
                <Monitor size={16} style={{ color: "var(--primary)" }} />
                Most active device
              </div>
              <div style={{ fontSize: "1.25rem", fontWeight: 700, marginTop: "0.35rem" }}>
                {summary?.device_totals[0]?.device_name || "—"}
              </div>
              <div style={{ color: "var(--muted)", fontSize: "0.8rem" }}>
                {summary?.total_sessions || 0} sessions
              </div>
            </div>
          </div>

          <div style={{ display: "grid", gap: "1rem", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 440px), 1fr))" }}>
            <div className="card">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "0.75rem" }}>
                <h3 style={{ margin: 0 }}>Time by app</h3>
                <div style={{ display: "flex", gap: "0.25rem" }} role="group" aria-label="App chart style">
                  <button
                    type="button"
                    className={chartStyle === "donut" ? "button" : "secondary"}
                    style={{ padding: "0.3rem 0.55rem", fontSize: "0.8rem" }}
                    onClick={() => setChartStyle("donut")}
                    title="Donut chart"
                  >
                    <PieChartIcon size={14} />
                    Donut
                  </button>
                  <button
                    type="button"
                    className={chartStyle === "bar" ? "button" : "secondary"}
                    style={{ padding: "0.3rem 0.55rem", fontSize: "0.8rem" }}
                    onClick={() => setChartStyle("bar")}
                    title="Bar chart"
                  >
                    <BarChart3 size={14} />
                    Bar
                  </button>
                </div>
              </div>

              {chartStyle === "donut" ? (
                <div className="donut-layout">
                  <div style={{ width: "100%", height: 240 }}>
                    <ResponsiveContainer>
                      <PieChart>
                        <Pie
                          data={appDonutData}
                          dataKey="minutes"
                          nameKey="name"
                          cx="50%"
                          cy="50%"
                          innerRadius={52}
                          outerRadius={88}
                          paddingAngle={2}
                        >
                          {appDonutData.map((entry, idx) => (
                            <Cell key={entry.name} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                          ))}
                        </Pie>
                        <Tooltip
                          contentStyle={{ backgroundColor: "var(--card)", borderColor: "var(--border)" }}
                          formatter={((value: number) => [formatTooltipMinutes(value), "Time"]) as any}
                        />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                  <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                    {appDonutData.map((item, idx) => {
                      const pct = visibleTotalSeconds > 0 ? Math.round((item.seconds / visibleTotalSeconds) * 100) : 0;
                      return (
                        <li key={item.name} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", fontSize: "0.875rem" }}>
                          <span style={{ display: "flex", alignItems: "center", gap: "0.45rem", minWidth: 0 }}>
                            <span
                              style={{
                                width: 10,
                                height: 10,
                                borderRadius: "50%",
                                backgroundColor: CHART_COLORS[idx % CHART_COLORS.length],
                                flexShrink: 0,
                              }}
                            />
                            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                              {item.name}
                            </span>
                          </span>
                          <span style={{ color: "var(--muted)", whiteSpace: "nowrap" }}>
                            {formatDuration(item.seconds)} · {pct}%
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ) : (
                <div style={{ width: "100%", height: 260 }}>
                  <ResponsiveContainer>
                    <BarChart data={topAppData} layout="vertical">
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <XAxis type="number" stroke="var(--muted)" tickFormatter={(v) => `${Math.round(v)}m`} />
                      <YAxis dataKey="name" type="category" width={130} stroke="var(--muted)" />
                      <Tooltip
                        contentStyle={{ backgroundColor: "var(--card)", borderColor: "var(--border)" }}
                        formatter={((value: number) => [formatTooltipMinutes(value), "Time"]) as any}
                      />
                      <Bar dataKey="minutes" fill="var(--accent)" radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>Time by category</h3>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.85rem", marginTop: "1rem" }}>
                {categoryData.map((cat, idx) => {
                  const pct = visibleTotalSeconds > 0 ? Math.round((cat.seconds / visibleTotalSeconds) * 100) : 0;
                  return (
                    <div key={cat.name}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.9rem", marginBottom: "0.25rem" }}>
                        <strong>{cat.name}</strong>
                        <span style={{ color: "var(--muted)" }}>
                          {formatDuration(cat.seconds)} ({pct}%)
                        </span>
                      </div>
                      <div style={{ height: 10, backgroundColor: "var(--bg)", borderRadius: 999, overflow: "hidden" }}>
                        <div
                          style={{
                            height: "100%",
                            width: `${Math.max(4, pct)}%`,
                            backgroundColor: CHART_COLORS[idx % CHART_COLORS.length],
                            borderRadius: 999,
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {dailyData.length > 1 && (
              <div className="card">
                <h3 style={{ marginTop: 0 }}>Daily trend</h3>
                <div style={{ width: "100%", height: 260 }}>
                  <ResponsiveContainer>
                    <AreaChart data={dailyData}>
                      <defs>
                        <linearGradient id="colorMinutes" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="var(--accent)" stopOpacity={0.6} />
                          <stop offset="95%" stopColor="var(--accent)" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <XAxis dataKey="date" stroke="var(--muted)" />
                      <YAxis stroke="var(--muted)" tickFormatter={(v) => `${Math.round(v)}m`} />
                      <Tooltip
                        contentStyle={{ backgroundColor: "var(--card)", borderColor: "var(--border)" }}
                        formatter={((value: number) => [formatTooltipMinutes(value), "Active time"]) as any}
                      />
                      <Area type="monotone" dataKey="minutes" stroke="var(--accent)" fillOpacity={1} fill="url(#colorMinutes)" />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            {deviceData.length > 1 && (
              <div className="card">
                <h3 style={{ marginTop: 0 }}>By device</h3>
                <div style={{ width: "100%", height: 260 }}>
                  <ResponsiveContainer>
                    <BarChart data={deviceData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <XAxis dataKey="name" stroke="var(--muted)" />
                      <YAxis stroke="var(--muted)" tickFormatter={(v) => `${Math.round(v)}m`} />
                      <Tooltip
                        contentStyle={{ backgroundColor: "var(--card)", borderColor: "var(--border)" }}
                        formatter={((value: number) => [formatTooltipMinutes(value), "Time"]) as any}
                      />
                      <Bar dataKey="minutes" fill="var(--accent)" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}
          </div>
        </>
        )
      ) : (
        <>
          <div className="card" style={{ marginBottom: "1rem" }}>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between" }}>
              <input
                type="text"
                placeholder="Search apps..."
                value={q}
                onChange={(e) => { setQ(e.target.value); setPage(0); }}
                className="input"
                style={{ width: "auto", minWidth: 260, flex: "1 1 260px", maxWidth: 400 }}
              />
              {singleSelectedDeviceId === "all" && (
                <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                  Select a single device above to block an app directly.
                </span>
              )}
            </div>
          </div>

          <div className="card ag-theme-alpine">
            {filteredEntries.length === 0 ? (
              <p>No usage records match the current filters.</p>
            ) : (
              <>
                <div className="desktop-only">
                  <AgGridReact
                    rowData={filteredEntries}
                    columnDefs={columnDefs}
                    defaultColDef={{ sortable: true, filter: false, resizable: true }}
                    autoSizeStrategy={{ type: "fitGridWidth" }}
                    pagination={false}
                    rowSelection={{ mode: "singleRow", checkboxes: false }}
                    domLayout="autoHeight"
                    onSortChanged={handleSortChanged}
                  />
                </div>

                <ul className="list mobile-only">
                  {filteredEntries.map((entry) => {
                    const share =
                      visibleTotalSeconds > 0
                        ? Math.round((entry.total_seconds / visibleTotalSeconds) * 100)
                        : 0;
                    const disabled = singleSelectedDeviceId === "all" || blocking === entry.process_name;
                    return (
                      <li key={entry.process_name} style={{ gap: "0.75rem" }}>
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ fontWeight: 600 }}>{entry.display_name?.trim() || getAppDisplayName(entry.process_name)}</div>
                          <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: "0.15rem" }}>
                            {getAppCategory(entry.process_name)} · {formatDuration(entry.total_seconds)} ({share}%) · {entry.sessions} session{entry.sessions === 1 ? "" : "s"}
                          </div>
                        </div>
                        <button
                          type="button"
                          className="secondary"
                          disabled={disabled}
                          onClick={() => blockApp(entry.process_name)}
                          style={{ padding: "0.3rem 0.6rem", fontSize: "0.8rem" }}
                          title={singleSelectedDeviceId === "all" ? "Select a single device to block" : `Block ${entry.display_name?.trim() || getAppDisplayName(entry.process_name)}`}
                        >
                          <Ban size={12} />
                          {blocking === entry.process_name ? "…" : "Block"}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </div>

          <div
            className="card"
            style={{ marginTop: "1rem", display: "flex", gap: "0.75rem", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}
          >
            <div style={{ fontSize: "0.9rem" }}>
              Page <strong>{page + 1}</strong> of <strong>{totalPages}</strong> — {totalEntries} total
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
        </>
      )}
    </div>
  );
}
