"use client";

import { useEffect, useState, useMemo } from "react";
import Link from "next/link";
import {
  Monitor,
  AlertTriangle,
  ShieldCheck,
  Clock,
  Smartphone,
  Settings,
  Plus,
  Bell,
  MapPin,
  X,
} from "lucide-react";
import { api, Alert, Family, PolicyProfile, TimeGrant, TimeRequest } from "@/lib/api";
import SetupWizardModal from "@/components/SetupWizardModal";
import TimeRequestsBanner from "@/components/TimeRequestsBanner";
import { formatCategory, formatDuration, formatRelative, formatPlatform, isDeviceOnline } from "@/lib/format";
import { formatFriendlyAppTarget } from "@/lib/webFilteringPresets";

interface DashboardStats {
  screenTimeToday: number;
  totalAlerts: number;
  highSeverityAlerts: number;
}

function startOfToday() {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate());
}

function endOfToday() {
  return new Date(startOfToday().getTime() + 24 * 60 * 60 * 1000 - 1);
}

function severityBadge(severity: string) {
  return severity === "high" ? "badge-red" : severity === "medium" ? "badge-amber" : "badge-green";
}

function severityLabel(severity: string) {
  return severity === "high" ? "High" : severity === "medium" ? "Medium" : "Low";
}

export default function DashboardPage() {
  const [family, setFamily] = useState<Family | null>(null);
  const [profiles, setProfiles] = useState<PolicyProfile[]>([]);
  const [recentAlerts, setRecentAlerts] = useState<Alert[]>([]);
  const [timeRequests, setTimeRequests] = useState<TimeRequest[]>([]);
  const [revokingGrantId, setRevokingGrantId] = useState<string | null>(null);
  const [stats, setStats] = useState<DashboardStats>({
    screenTimeToday: 0,
    totalAlerts: 0,
    highSeverityAlerts: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [isWizardOpen, setIsWizardOpen] = useState(false);

  const todayRange = useMemo(
    () => ({ from: startOfToday().toISOString(), to: endOfToday().toISOString() }),
    []
  );

  async function refreshDashboard(fId: string) {
    const [data, loadedProfiles, usage, allAlerts, highAlerts, pendingRequests] = await Promise.all([
      api.getFamily(fId) as Promise<Family>,
      api.listFamilyProfiles(fId).catch(() => [] as PolicyProfile[]),
      api.getUsageSummary(fId, {
        from_date: todayRange.from,
        to_date: todayRange.to,
      }),
      api.listAlerts(fId, { limit: 3, unacknowledged_only: true, bucket: "safety", sort_by: "created_at", sort_order: "desc" }),
      api.listAlerts(fId, { severity: "high", unacknowledged_only: true, bucket: "safety", limit: 1 }),
      api.getFamilyTimeRequests(fId, "pending").catch(() => [] as TimeRequest[]),
    ]);
    setFamily(data);
    setProfiles(loadedProfiles);
    setRecentAlerts(allAlerts.items || []);
    setTimeRequests(pendingRequests);
    setStats({
      screenTimeToday: usage.total_seconds,
      totalAlerts: allAlerts.total,
      highSeverityAlerts: highAlerts.total,
    });
  }

  async function handleRevokeGrant(deviceId: string, grantId: string) {
    setRevokingGrantId(grantId);
    try {
      await api.revokeBonusTime(deviceId, grantId);
      if (family?.id) await refreshDashboard(family.id);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not revoke bonus time");
    } finally {
      setRevokingGrantId(null);
    }
  }

  useEffect(() => {
    async function load() {
      try {
        const families: Family[] = await api.listFamilies();
        let familyId: string | null = null;
        if (families.length > 0) {
          familyId = families[0].id;
          localStorage.setItem("sproutshield_family_id", familyId);
        } else {
          familyId = localStorage.getItem("sproutshield_family_id");
        }

        if (familyId) {
          await refreshDashboard(familyId);
        }
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Something went wrong");
      } finally {
        setLoading(false);
      }
    }
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [todayRange.from, todayRange.to]);

  const familyId = family?.id;
  useEffect(() => {
    if (!familyId) return;
    const refreshSilently = () => {
      if (document.visibilityState === "visible") {
        refreshDashboard(familyId).catch(() => {});
      }
    };
    const intervalId = setInterval(refreshSilently, 30000);
    document.addEventListener("visibilitychange", refreshSilently);
    return () => {
      clearInterval(intervalId);
      document.removeEventListener("visibilitychange", refreshSilently);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [familyId, todayRange.from, todayRange.to]);

  const onlineDevices = useMemo(
    () => (family ? family.devices.filter((d) => isDeviceOnline(d.last_check_in)).length : 0),
    [family]
  );

  const activeExtensions = useMemo(() => {
    const items: { deviceId: string; deviceName: string; grant: TimeGrant }[] = [];
    for (const d of family?.devices || []) {
      for (const grant of d.active_time_grants || []) {
        items.push({ deviceId: d.id, deviceName: d.name, grant });
      }
    }
    return items;
  }, [family]);

  const deviceNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    family?.devices.forEach((d) => {
      map[d.id] = d.name;
    });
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

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  const attentionCount = stats.highSeverityAlerts;
  const calm = attentionCount === 0;

  return (
    <div className="container">
      <div style={{ marginBottom: "1rem" }}>
        <h1 style={{ margin: 0 }}>{family ? family.name : "Dashboard"}</h1>
        {family && (
          <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
            {calm
              ? `Everything looks calm for ${family.name} today.`
              : `${attentionCount} high-severity alert${attentionCount === 1 ? "" : "s"} to review for ${family.name}.`}
          </p>
        )}
      </div>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}

      {!family ? (
        <div className="card" style={{ maxWidth: 500, margin: "0 auto" }}>
          <h2 style={{ marginTop: 0 }}>Welcome!</h2>
          <p>Create your family to start pairing devices.</p>
          <Link href="/dashboard/family" className="button">
            Create family
          </Link>
        </div>
      ) : (
        <>
          <div
            className="card"
            style={{
              marginBottom: "1.5rem",
              borderLeft: `4px solid ${calm ? "var(--success)" : "var(--danger)"}`,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "1rem",
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "0.85rem" }}>
              {calm ? (
                <ShieldCheck size={30} style={{ color: "var(--success)", flexShrink: 0 }} />
              ) : (
                <AlertTriangle size={30} style={{ color: "var(--danger)", flexShrink: 0 }} />
              )}
              <div>
                <div style={{ fontSize: "1.1rem", fontWeight: 700 }}>
                  {calm ? "All calm" : `${attentionCount} alert${attentionCount === 1 ? "" : "s"} need${attentionCount === 1 ? "s" : ""} your attention`}
                </div>
                <div style={{ color: "var(--muted)", fontSize: "0.9rem" }}>
                  {calm
                    ? stats.totalAlerts > 0
                      ? `No high-severity alerts. ${stats.totalAlerts} lower-priority alert${stats.totalAlerts === 1 ? "" : "s"} to look at when you have time.`
                      : "No new alerts since your last visit."
                    : "See what happened and what you can do about it."}
                </div>
              </div>
            </div>
            <Link href="/dashboard/alerts" className={calm ? "button secondary" : "button"}>
              <Bell size={16} />
              {calm ? "View alerts" : "Review alerts"}
            </Link>
          </div>

          <TimeRequestsBanner
            requests={timeRequests}
            onResolved={() => {
              if (family?.id) refreshDashboard(family.id);
            }}
          />

          {activeExtensions.length > 0 && (
            <div className="card" style={{ marginBottom: "1.5rem" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                  <Clock size={18} style={{ color: "var(--primary)" }} />
                  <h2 style={{ margin: 0, fontSize: "1rem" }}>Active Temporary Extensions</h2>
                  <span className="badge badge-green">{activeExtensions.length}</span>
                </div>
                <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                  Automatically reset when they expire
                </span>
              </div>
              <div style={{ display: "grid", gap: "0.5rem" }}>
                {activeExtensions.map(({ deviceId: dId, deviceName: dName, grant }) => {
                  const targetLabel =
                    grant.scope === "app" && grant.target
                      ? formatFriendlyAppTarget(grant.target).label
                      : grant.scope === "schedule"
                        ? grant.target
                          ? `"${grant.target}" schedule`
                          : "schedule bypass"
                        : "daily screen time";
                  const expiresDate = new Date(grant.expires_at);
                  const expiresLabel =
                    grant.scope === "schedule" && !Number.isNaN(expiresDate.getTime())
                      ? `until ${expiresDate.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
                      : "today";
                  return (
                    <div
                      key={`${dId}-${grant.id}`}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        flexWrap: "wrap",
                        gap: "0.6rem",
                        padding: "0.6rem 0.8rem",
                        borderRadius: "0.5rem",
                        background: "var(--bg)",
                        border: "1px solid var(--border)",
                        fontSize: "0.88rem",
                      }}
                    >
                      <div>
                        <strong>{dName}</strong>
                        {" · "}
                        <span style={{ color: "var(--primary)", fontWeight: 600 }}>+{grant.bonus_minutes}m</span>
                        {" for "}
                        <span>{targetLabel}</span>
                        <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}> ({expiresLabel})</span>
                        {grant.note && (
                          <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}> — {grant.note}</span>
                        )}
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
                        <Link
                          href={`/dashboard/devices/${dId}/policy?tab=screen_time`}
                          className="button secondary"
                          style={{ padding: "0.25rem 0.6rem", fontSize: "0.8rem" }}
                        >
                          Screen time
                        </Link>
                        <button
                          type="button"
                          className="ghost-danger"
                          style={{ padding: "0.25rem 0.55rem", fontSize: "0.8rem" }}
                          disabled={revokingGrantId === grant.id}
                          onClick={() => handleRevokeGrant(dId, grant.id)}
                        >
                          <X size={13} />
                          {revokingGrantId === grant.id ? "Revoking…" : "Revoke"}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div
            className="grid"
            style={{
              gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
              marginBottom: "1.5rem",
            }}
          >
            <Link href="/dashboard/usage" className="card" style={{ color: "inherit", display: "block" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginBottom: "0.5rem" }}>
                <Clock size={20} style={{ color: "var(--primary)" }} />
                <div style={{ color: "var(--muted)", fontSize: "0.875rem" }}>Screen time today</div>
              </div>
              <div style={{ fontSize: "1.5rem", fontWeight: 700 }}>
                {formatDuration(stats.screenTimeToday)}
              </div>
              {stats.screenTimeToday === 0 && onlineDevices > 0 && (
                <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: "0.15rem" }}>
                  Updates as apps are used
                </div>
              )}
            </Link>

            <Link href="/dashboard/devices" className="card" style={{ color: "inherit", display: "block" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginBottom: "0.5rem" }}>
                <Monitor size={20} style={{ color: "var(--primary)" }} />
                <div style={{ color: "var(--muted)", fontSize: "0.875rem" }}>Devices online</div>
              </div>
              <div style={{ fontSize: "1.5rem", fontWeight: 700 }}>
                {onlineDevices} <span style={{ fontSize: "0.875rem", color: "var(--muted)", fontWeight: 500 }}>/{family.devices.length}</span>
              </div>
            </Link>
          </div>

          <div
            className="grid"
            style={{
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              marginBottom: "1.5rem",
            }}
          >
            <button type="button" className="button" style={{ justifyContent: "flex-start" }} onClick={() => setIsWizardOpen(true)}>
              <Plus size={18} />
              Add a device
            </button>
            <Link href="/dashboard/usage" className="button secondary" style={{ justifyContent: "flex-start" }}>
              <Clock size={18} />
              Screen time
            </Link>
            <Link href="/dashboard/location" className="button secondary" style={{ justifyContent: "flex-start" }}>
              <MapPin size={18} />
              Locations
            </Link>
          </div>

          {recentAlerts.length > 0 && (
            <div className="card" style={{ marginBottom: "1.5rem" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "0.75rem" }}>
                <h2 style={{ margin: 0 }}>Recent alerts</h2>
                <Link href="/dashboard/alerts" className="button secondary" style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}>
                  View all
                </Link>
              </div>
              <ul className="list">
                {recentAlerts.map((alert) => (
                  <li key={alert.id}>
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                        <span className={`badge ${severityBadge(alert.severity)}`}>
                          {severityLabel(alert.severity)}
                        </span>
                        <strong>{formatCategory(alert.category)}</strong>
                        <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                          ·{" "}
                          {devicePersonMap[alert.device_id]
                            ? `${devicePersonMap[alert.device_id]} (${deviceNameMap[alert.device_id] || alert.device_id.slice(0, 8)})`
                            : deviceNameMap[alert.device_id] || alert.device_id.slice(0, 8)}{" "}
                          · {formatRelative(alert.created_at)}
                        </span>
                      </div>
                      <div style={{ fontSize: "0.9rem", marginTop: "0.2rem" }}>{alert.summary}</div>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="card">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "1rem" }}>
              <h2 style={{ margin: 0 }}>Devices</h2>
              <Link href="/dashboard/devices" className="button secondary" style={{ padding: "0.4rem 0.75rem" }}>
                <Settings size={16} />
                Manage
              </Link>
            </div>

            {family.devices.length === 0 ? (
              <p>
                No devices paired yet.{" "}
                <button
                  type="button"
                  onClick={() => setIsWizardOpen(true)}
                  style={{ padding: "0.3rem 0.65rem", fontSize: "0.85rem", marginLeft: "0.35rem" }}
                >
                  Add your first device
                </button>
              </p>
            ) : (
              <ul className="list">
                {family.devices.map((device) => {
                  const personName = devicePersonMap[device.id];
                  return (
                  <li key={device.id}>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                      <Smartphone size={18} style={{ color: "var(--muted)" }} />
                      <div>
                        <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                          <span style={{ fontWeight: 600 }}>{device.name}</span>
                          {personName && (
                            <span
                              className="badge"
                              style={{
                                background: "#f1f5f9",
                                color: "#334155",
                                textTransform: "none",
                                fontWeight: 500,
                              }}
                            >
                              {personName}
                            </span>
                          )}
                        </div>
                        <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
                          <span
                            style={{
                              display: "inline-block",
                              width: 8,
                              height: 8,
                              borderRadius: "50%",
                              background: isDeviceOnline(device.last_check_in) ? "#16a34a" : "#9ca3af",
                              marginRight: "0.35rem",
                            }}
                          />
                          {isDeviceOnline(device.last_check_in) ? "Online" : "Offline"} · {" "}
                          {formatPlatform(device.platform)} · {" "}
                          {device.last_check_in ? `Last contact ${formatRelative(device.last_check_in)}` : "No contact yet"}
                        </div>
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: "0.5rem" }}>
                      <Link href={`/dashboard/devices/${device.id}/policy`} className="button secondary" style={{ padding: "0.35rem 0.6rem", fontSize: "0.85rem" }}>
                        Safety rules
                      </Link>
                      <Link href={`/dashboard/devices/${device.id}/usage`} className="button secondary" style={{ padding: "0.35rem 0.6rem", fontSize: "0.85rem" }}>
                        Usage
                      </Link>
                    </div>
                  </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}

      {isWizardOpen && family && (
        <SetupWizardModal
          family={family}
          profiles={profiles}
          onClose={() => setIsWizardOpen(false)}
          onComplete={async () => {
            setIsWizardOpen(false);
            await refreshDashboard(family.id);
          }}
        />
      )}
    </div>
  );
}