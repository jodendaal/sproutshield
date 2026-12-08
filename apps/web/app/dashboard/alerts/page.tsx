"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { AgGridReact } from "ag-grid-react";
import type { ColDef, SelectionChangedEvent, SortChangedEvent } from "ag-grid-community";
import { CheckCircle, X, Ban, Trash2, SlidersHorizontal } from "lucide-react";
import { api, Alert, Family } from "@/lib/api";
import ParentGuidanceCard from "@/components/ParentGuidanceCard";
import PushNotificationsCard from "@/components/PushNotificationsCard";
import { formatAlertSummary, getAppDisplayName } from "@/lib/apps";
import { formatCategory, formatRelative } from "@/lib/format";

import "ag-grid-community/styles/ag-grid.css";
import "ag-grid-community/styles/ag-theme-alpine.css";

const PAGE_SIZE_OPTIONS = [10, 25, 50, 100];
const SORTABLE_COLUMNS = ["created_at", "category", "severity", "confidence", "device_id"];
const GROUP_MINUTES = 15;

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
  const groups: AlertGroup[] = [];
  let current: AlertGroup | null = null;

  for (const alert of sorted) {
    const alertTime = new Date(alert.created_at).getTime();
    if (
      !current ||
      current.category !== alert.category ||
      current.deviceId !== alert.device_id ||
      current.summary !== alert.summary ||
      alertTime - new Date(current.lastAt).getTime() > GROUP_MINUTES * 60 * 1000
    ) {
      current = {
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
        reviewed: Boolean(alert.acknowledged_at),
        llmTriaged: Boolean(alert.llm_triaged),
        localOverride: Boolean(alert.local_override),
        alerts: [alert],
      };
      groups.push(current);
    } else {
      current.alerts.push(alert);
      current.lastAt = alert.created_at;
      current.count += 1;
      current.reviewed = current.reviewed && Boolean(alert.acknowledged_at);
      current.llmTriaged = current.llmTriaged || Boolean(alert.llm_triaged);
      current.localOverride = current.localOverride || Boolean(alert.local_override);
      if (!current.appName && alert.app_name) current.appName = alert.app_name;
      if (alert.confidence != null) {
        current.confidence =
          current.confidence == null ? alert.confidence : Math.max(current.confidence, alert.confidence);
      }
    }
  }

  return groups.reverse();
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
  const [reviewFilter, setReviewFilter] = useState<"unreviewed" | "all">("unreviewed");
  const [severity, setSeverity] = useState<string>("all");
  const [deviceFilter, setDeviceFilter] = useState<string>("all");
  const [showMoreFilters, setShowMoreFilters] = useState(false);
  const [confidenceMin, setConfidenceMin] = useState("");
  const [confidenceMax, setConfidenceMax] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [sortBy, setSortBy] = useState("created_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");

  const [selectedGroup, setSelectedGroup] = useState<AlertGroup | null>(null);
  const [selectedGroups, setSelectedGroups] = useState<AlertGroup[]>([]);
  const [acknowledging, setAcknowledging] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [familyId, setFamilyId] = useState<string | null>(null);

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
            confidence_min: confidenceMin ? parseFloat(confidenceMin) / 100 : undefined,
            confidence_max: confidenceMax ? parseFloat(confidenceMax) / 100 : undefined,
            from_date: fromDate || undefined,
            to_date: toDate ? `${toDate}T23:59:59Z` : undefined,
            sort_by: sortBy,
            sort_order: sortOrder,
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
  }, [familyId, q, reviewFilter, severity, deviceFilter, confidenceMin, confidenceMax, fromDate, toDate, sortBy, sortOrder]);

  const groupedAlerts = useMemo(() => groupAlerts(alerts), [alerts]);
  const pagedGroups = useMemo(
    () => groupedAlerts.slice(page * pageSize, (page + 1) * pageSize),
    [groupedAlerts, page, pageSize]
  );

  function formatGroupTime(group: AlertGroup): string {
    if (group.count === 1) return new Date(group.firstAt).toLocaleString();
    const first = new Date(group.firstAt).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    const last = new Date(group.lastAt).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    return `${new Date(group.firstAt).toLocaleDateString()} ${first}–${last}`;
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
      confidence_min: confidenceMin ? parseFloat(confidenceMin) / 100 : undefined,
      confidence_max: confidenceMax ? parseFloat(confidenceMax) / 100 : undefined,
      from_date: fromDate || undefined,
      to_date: toDate ? `${toDate}T23:59:59Z` : undefined,
      sort_by: sortBy,
      sort_order: sortOrder,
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

  function handleSelectionChanged(event: SelectionChangedEvent<AlertGroup>) {
    setSelectedGroups(event.api.getSelectedRows());
  }

  function blockAppFromAlert(group: AlertGroup) {
    router.push(`/dashboard/devices/${group.deviceId}/policy`);
  }

  const columnDefs = useMemo<ColDef<AlertGroup>[]>(
    () => [
      {
        headerName: "Time",
        field: "firstAt",
        valueFormatter: (p: any) => formatGroupTime(p.data),
        flex: 1.2,
        minWidth: 130,
      },
      {
        headerName: "Category",
        field: "category",
        flex: 0.9,
        minWidth: 95,
        valueFormatter: (p: any) => formatCategory(p.value),
      },
      {
        headerName: "Severity",
        field: "severity",
        flex: 0.7,
        minWidth: 78,
        cellStyle: (p: any) => {
          const severity = p.value as string;
          const backgroundColor =
            severity === "high"
              ? "#fee2e2"
              : severity === "medium"
              ? "#fef3c7"
              : severity === "low"
              ? "#dcfce7"
              : "#e0e7ff";
          return { backgroundColor, fontWeight: 600, textTransform: "capitalize" };
        },
      },
      {
        headerName: "Conf.",
        field: "confidence",
        flex: 0.6,
        minWidth: 66,
        valueFormatter: (p: any) => formatConfidence(p.value),
      },
      {
        headerName: "Summary",
        field: "summary",
        flex: 1.9,
        minWidth: 150,
        valueFormatter: (p: any) => (p.value ? formatAlertSummary(String(p.value)) : ""),
      },
      {
        headerName: "App",
        field: "appName",
        flex: 0.9,
        minWidth: 95,
        sortable: false,
        valueFormatter: (p: any) => (p.value ? getAppDisplayName(String(p.value)) : "—"),
      },
      {
        headerName: "Person",
        colId: "person",
        flex: 0.85,
        minWidth: 90,
        sortable: false,
        valueGetter: (p: any) => (p.data ? devicePersonMap[p.data.deviceId] || "—" : "—"),
      },
      {
        headerName: "Device",
        field: "deviceId",
        flex: 0.95,
        minWidth: 95,
        valueFormatter: (p: any) => deviceNameMap[p.value] || p.value.slice(0, 8),
      },
      {
        headerName: "Source",
        colId: "source",
        flex: 0.75,
        minWidth: 86,
        sortable: false,
        valueGetter: (p: any) => {
          if (!p.data?.llmTriaged) return "On-device";
          return p.data?.localOverride ? "AI (override)" : "AI";
        },
        cellStyle: (p: any) => {
          if (!p.data?.llmTriaged) return { backgroundColor: "transparent", color: "#64748b", fontWeight: 400 };
          return p.data?.localOverride
            ? { backgroundColor: "#fff7ed", color: "#9a3412", fontWeight: 600 }
            : { backgroundColor: "#ede9fe", color: "#5b21b6", fontWeight: 600 };
        },
      },
      {
        headerName: "Status",
        colId: "status",
        flex: 1.0,
        minWidth: 112,
        sortable: false,
        valueGetter: (p: any) => (p.data?.reviewed ? "Reviewed" : "Needs review"),
        cellStyle: (p: any) =>
          p.data?.reviewed
            ? { backgroundColor: "#dcfce7", color: "#166534", fontWeight: 600 }
            : { backgroundColor: "#fef3c7", color: "#92400e", fontWeight: 600 },
      },
      {
        headerName: "Count",
        field: "count",
        flex: 0.65,
        minWidth: 74,
        valueFormatter: (p: any) => (p.value > 1 ? `${p.value}×` : "1×"),
      },
    ],
    [deviceNameMap, devicePersonMap]
  );

  const handleSortChanged = (event: SortChangedEvent<AlertGroup>) => {
    const sorted = event.api.getColumnState().find((c) => c.sort != null);
    if (sorted) {
      const apiField =
        sorted.colId === "firstAt"
          ? "created_at"
          : sorted.colId === "deviceId"
          ? "device_id"
          : sorted.colId;
      if (SORTABLE_COLUMNS.includes(apiField)) {
        setSortBy(apiField);
        setSortOrder(sorted.sort === "asc" ? "asc" : "desc");
      }
    } else {
      setSortBy("created_at");
      setSortOrder("desc");
    }
    setPage(0);
  };

  const totalPages = Math.max(1, Math.ceil(groupedAlerts.length / pageSize));

  function clearFilters() {
    setQ("");
    setSeverity("all");
    setDeviceFilter("all");
    setConfidenceMin("");
    setConfidenceMax("");
    setFromDate("");
    setToDate("");
    setPage(0);
  }

  return (
    <div className="container">
      <div style={{ marginBottom: "1rem" }}>
        <h1 style={{ margin: 0 }}>Alerts</h1>
        <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
          Click any alert to inspect details, acknowledge it, or adjust device rules.
        </p>
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}

      <PushNotificationsCard />

      <div className="card" style={{ marginBottom: "1rem", padding: "0.85rem 1rem" }}>
        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "center" }}>
          {/* Segmented review status control */}
          <div
            role="group"
            aria-label="Review status filter"
            style={{
              display: "inline-flex",
              background: "var(--bg)",
              padding: "0.2rem",
              borderRadius: "0.5rem",
              border: "1px solid var(--border)",
              gap: "0.15rem",
            }}
          >
            {[
              { value: "unreviewed" as const, label: "Needs review" },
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

        {showMoreFilters && (
          <div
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

      <div className="card ag-theme-alpine">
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
                ? `${selectedGroups.length} row${selectedGroups.length === 1 ? "" : "s"} selected`
                : "Use checkboxes to select alerts, or apply to all."}
            </span>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              {selectedGroups.length > 0 ? (
                <>
                  <button
                    type="button"
                    disabled={bulkBusy}
                    onClick={() => handleBulkAcknowledge(false)}
                    style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
                  >
                    <CheckCircle size={14} />
                    Mark selected reviewed
                  </button>
                  <button
                    type="button"
                    className="danger"
                    disabled={bulkBusy}
                    onClick={() => handleBulkDelete(false)}
                    style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
                  >
                    <Trash2 size={14} />
                    Delete selected
                  </button>
                </>
              ) : (
                <>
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
                  <button
                    type="button"
                    className="danger"
                    disabled={bulkBusy}
                    onClick={() => handleBulkDelete(true)}
                    style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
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
          <p>{hasFilters ? "No alerts match the current filters." : "No alerts yet."}</p>
        ) : (
          <>
            <div className="desktop-only">
              <AgGridReact
                rowData={pagedGroups}
                columnDefs={columnDefs}
                defaultColDef={{ sortable: true, filter: false, resizable: true }}
                autoSizeStrategy={{ type: "fitGridWidth" }}
                pagination={false}
                rowSelection={{ mode: "multiRow", checkboxes: true, headerCheckbox: true, enableClickSelection: false }}
                domLayout="autoHeight"
                onSortChanged={handleSortChanged}
                onSelectionChanged={handleSelectionChanged}
                onRowClicked={(event) => {
                  if (event.data) setSelectedGroup(event.data as AlertGroup);
                }}
              />
            </div>

            <ul className="list mobile-only">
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
                        <span
                          className={`badge ${group.reviewed ? "badge-green" : "badge-amber"}`}
                          style={{ marginLeft: "auto" }}
                        >
                          {group.reviewed ? "Reviewed" : "Needs review"}
                        </span>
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
          </>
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
                  {formatGroupTime(selectedGroup)}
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
                  background:
                    selectedGroup.severity === "high"
                      ? "#fee2e2"
                      : selectedGroup.severity === "medium"
                      ? "#fef3c7"
                      : "#dcfce7",
                  color:
                    selectedGroup.severity === "high"
                      ? "#991b1b"
                      : selectedGroup.severity === "medium"
                      ? "#92400e"
                      : "#166534",
                }}
              >
                {selectedGroup.severity.toUpperCase()}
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
              <div>Status: <strong>{selectedGroup.reviewed ? "Reviewed" : "Needs review"}</strong></div>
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
              {selectedGroup.appName && (
                <div>App: <strong>{getAppDisplayName(selectedGroup.appName)}</strong></div>
              )}
              {devicePersonMap[selectedGroup.deviceId] && (
                <div>Person: <strong>{devicePersonMap[selectedGroup.deviceId]}</strong></div>
              )}
              <div>Device: {deviceNameMap[selectedGroup.deviceId] || selectedGroup.deviceId.slice(0, 8)}</div>
              <div>Confidence: {formatConfidence(selectedGroup.confidence)}</div>
              <div>Occurrences: {selectedGroup.count}</div>
            </div>

            <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
              <button
                onClick={() => acknowledgeGroup(selectedGroup)}
                disabled={acknowledging || selectedGroup.reviewed}
              >
                <CheckCircle size={16} />
                {selectedGroup.reviewed ? "Reviewed" : acknowledging ? "Saving…" : "Mark as reviewed"}
              </button>
              {selectedGroup.appName && (
                <button className="secondary" onClick={() => blockAppFromAlert(selectedGroup)}>
                  <Ban size={16} />
                  Block app
                </button>
              )}
            </div>

            <ParentGuidanceCard category={selectedGroup.category} />

            <h3 style={{ fontSize: "0.9rem", color: "var(--muted)", marginTop: "1rem" }}>Individual alerts</h3>
            <ul className="list" style={{ flex: 1 }}>
              {selectedGroup.alerts.map((alert) => (
                <li key={alert.id} style={{ display: "block", padding: "0.5rem 0" }}>
                  <div style={{ fontSize: "0.85rem", color: "var(--muted)" }}>
                    {new Date(alert.created_at).toLocaleString()}
                    {alert.confidence != null ? ` · ${formatConfidence(alert.confidence)}` : ""}
                  </div>
                  <div style={{ fontSize: "0.9rem" }}>{formatAlertSummary(alert.summary)}</div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
