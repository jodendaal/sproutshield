"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Settings, BarChart3, Trash2, Plus, MapPin, RefreshCw, MoreHorizontal, PauseCircle, PlayCircle, QrCode } from "lucide-react";
import { api, Family, PolicyProfile, ProtectionStatus, TimeGrant, TimeRequest, UpdateManifest } from "@/lib/api";
import TimeRequestsBanner from "@/components/TimeRequestsBanner";
import PairingInstructionsCard from "@/components/PairingInstructionsCard";
import SetupWizardModal from "@/components/SetupWizardModal";
import { formatPlatform, formatRelative, isDeviceOnline } from "@/lib/format";

function renderDeviceStatus(
  deviceId: string,
  platform: string,
  isPaired?: boolean,
  ps?: ProtectionStatus | null,
  policyProfileName?: string | null,
  internetPaused?: boolean,
  pauseUntil?: string | null,
  activeTimeGrants?: TimeGrant[]
) {
  let badgeClass = "badge-amber";
  let label = "Waiting to pair";
  let title = "Enter the pairing code on this device to finish setup";

  const pinText = ps?.parent_pin_set ? "PIN lock on" : "No parent PIN";

  if (internetPaused) {
    badgeClass = "badge-red";
    label = "Internet paused";
    if (pauseUntil) {
      const dt = new Date(pauseUntil);
      const timeText = Number.isNaN(dt.getTime())
        ? "scheduled"
        : dt.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
      title = `Internet is paused until ${timeText} · ${pinText}`;
    } else {
      title = `Internet is paused until resumed · ${pinText}`;
    }
  } else if (!isPaired && !ps) {
    badgeClass = "badge-amber";
    label = "Waiting to pair";
  } else if (!ps) {
    badgeClass = "badge-amber";
    label = "Setup pending";
    title = "Paired — waiting for the first check-in from this device";
  } else if (ps.private_dns_conflict) {
    badgeClass = "badge-red";
    label = "Private DNS conflict";
    title = `Android Private DNS override (${ps.private_dns_mode || "strict"}) is bypassing filtering`;
  } else if (ps.web_shield === "error") {
    badgeClass = "badge-red";
    label = "Needs attention";
    title = `Website protection reported an error · ${pinText}`;
  } else if (platform.toLowerCase() === "android" && ps.accessibility === "off") {
    badgeClass = "badge-amber";
    label = "Accessibility off";
    title = `Enable Accessibility permission on this Android phone · ${pinText}`;
  } else if (ps.web_shield === "active") {
    badgeClass = "badge-green";
    label = "Protected";
    title = `Website protection active${ps.browser_doh_locked ? " (bypass protection on)" : ""} · ${pinText}`;
  } else {
    badgeClass = "badge-amber";
    label = "Paused";
    title = `Website filtering is currently paused · ${pinText}`;
  }

  const metaParts: string[] = [];
  if (policyProfileName) {
    metaParts.push(`${policyProfileName} rules`);
  } else if (ps) {
    metaParts.push("Custom rules");
  }
  if (ps?.parent_pin_set) {
    metaParts.push("PIN on");
  }
  if (ps?.notification_listener === "active") {
    metaParts.push("Msg scan on");
  }

  const totalBonusMins = (activeTimeGrants || []).reduce((sum, g) => sum + (g.bonus_minutes || 0), 0);

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}>
        <span className={`badge ${badgeClass}`} style={{ whiteSpace: "nowrap" }} title={title}>
          {label}
        </span>
        {totalBonusMins > 0 && (
          <Link
            href={`/dashboard/devices/${deviceId}/policy?tab=screen_time`}
            className="badge badge-green"
            style={{ whiteSpace: "nowrap", textDecoration: "none" }}
            title="Active temporary screen-time extension — click to manage"
          >
            +{totalBonusMins}m extra
          </Link>
        )}
      </div>
      {metaParts.length > 0 && (
        <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: "0.2rem", whiteSpace: "nowrap" }}>
          <Link href={`/dashboard/devices/${deviceId}/policy`} style={{ color: "inherit" }}>
            {metaParts.join(" · ")}
          </Link>
        </div>
      )}
    </div>
  );
}

function renderPlatformSummary(
  platform: string,
  appVersion: string | null | undefined,
  latestUpdates: Record<string, UpdateManifest>
) {
  const manifest = latestUpdates[platform.toLowerCase()];
  const hasUpdate =
    Boolean(appVersion && manifest?.latest_version) &&
    compareSemver(appVersion!, manifest!.latest_version) < 0;
  const required =
    hasUpdate && compareSemver(appVersion!, manifest!.min_supported_version) < 0;

  return (
    <div>
      <div style={{ whiteSpace: "nowrap" }}>
        {formatPlatform(platform)}
        {appVersion && (
          <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}> · v{appVersion}</span>
        )}
      </div>
      {hasUpdate && manifest && (
        <div style={{ marginTop: "0.15rem" }}>
          <a
            href={manifest.release_url || manifest.download_url || "#"}
            target="_blank"
            rel="noopener noreferrer"
            style={{
              fontSize: "0.78rem",
              fontWeight: 600,
              color: required ? "var(--danger)" : "var(--warning)",
              whiteSpace: "nowrap",
            }}
          >
            {required ? `Required: v${manifest.latest_version}` : `Update to v${manifest.latest_version}`}
          </a>
        </div>
      )}
    </div>
  );
}

function compareSemver(a: string, b: string): number {
  const pa = a.replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0);
  const pb = b.replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < 3; i++) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
  }
  return 0;
}

export default function DevicesPage() {
  const [family, setFamily] = useState<Family | null>(null);
  const [profiles, setProfiles] = useState<PolicyProfile[]>([]);
  const [timeRequests, setTimeRequests] = useState<TimeRequest[]>([]);
  const [latestUpdates, setLatestUpdates] = useState<Record<string, UpdateManifest>>({});
  const [deviceName, setDeviceName] = useState("");
  const [platform, setPlatform] = useState("android");
  const [childUserId, setChildUserId] = useState("");
  const [policyProfileId, setPolicyProfileId] = useState("");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [isPairModalOpen, setIsPairModalOpen] = useState(false);
  const [isWizardOpen, setIsWizardOpen] = useState(false);
  const [openMenu, setOpenMenu] = useState<{
    deviceId: string;
    top: number;
    right: number;
    openUp: boolean;
  } | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!openMenu) return;
    function handlePointerDown(e: MouseEvent) {
      const target = e.target as HTMLElement | null;
      if (menuRef.current?.contains(target)) return;
      if (target?.closest("[data-device-menu-trigger='true']")) return;
      setOpenMenu(null);
    }
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setOpenMenu(null);
    }
    function handleViewportChange() {
      setOpenMenu(null);
    }
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", handleViewportChange);
    window.addEventListener("scroll", handleViewportChange, true);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", handleViewportChange);
      window.removeEventListener("scroll", handleViewportChange, true);
    };
  }, [openMenu]);

  function toggleDeviceMenu(deviceId: string, button: HTMLButtonElement) {
    if (openMenu?.deviceId === deviceId) {
      setOpenMenu(null);
      return;
    }
    const rect = button.getBoundingClientRect();
    const right = Math.max(12, window.innerWidth - rect.right);
    const openUp = window.innerHeight - rect.bottom < 195;
    const top = openUp ? rect.top - 6 : rect.bottom + 6;
    setOpenMenu({ deviceId, top, right, openUp });
  }

  async function refreshFamilyAndProfiles(familyId: string) {
    const [data, loadedProfiles, pendingRequests] = await Promise.all([
      api.getFamily(familyId) as Promise<Family>,
      api.listFamilyProfiles(familyId).catch(() => [] as PolicyProfile[]),
      api.getFamilyTimeRequests(familyId, "pending").catch(() => [] as TimeRequest[]),
    ]);
    setFamily(data);
    setProfiles(loadedProfiles);
    setTimeRequests(pendingRequests);
  }

  useEffect(() => {
    async function load() {
      try {
        const families: Family[] = await api.listFamilies();
        if (families.length > 0) {
          localStorage.setItem("sproutshield_family_id", families[0].id);
          await refreshFamilyAndProfiles(families[0].id);
          return;
        }
        const familyId = localStorage.getItem("sproutshield_family_id");
        if (familyId) {
          await refreshFamilyAndProfiles(familyId);
        }
      } catch (err: any) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    }
    load();
    Promise.all([
      api.getLatestUpdate("windows").catch(() => null),
      api.getLatestUpdate("android").catch(() => null),
    ]).then(([win, andr]) => {
      const map: Record<string, UpdateManifest> = {};
      if (win) map.windows = win;
      if (andr) map.android = andr;
      setLatestUpdates(map);
    });
  }, []);

  const familyId = family?.id;
  useEffect(() => {
    if (!familyId) return;
    const refreshSilently = () => {
      if (document.visibilityState === "visible") {
        refreshFamilyAndProfiles(familyId).catch(() => {});
      }
    };
    const intervalId = setInterval(refreshSilently, 30000);
    document.addEventListener("visibilitychange", refreshSilently);
    return () => {
      clearInterval(intervalId);
      document.removeEventListener("visibilitychange", refreshSilently);
    };
  }, [familyId]);

  async function generateCode(e: React.FormEvent) {
    e.preventDefault();
    if (!family) return;
    setError("");
    setCreating(true);
    setCode("");
    try {
      const data = await api.generatePairingCode({
        family_id: family.id,
        name: deviceName,
        platform,
        child_user_id: childUserId || null,
        policy_profile_id: policyProfileId || null,
      });
      setCode(data.pairing_code);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  }

  async function removeDevice(deviceId: string, name: string) {
    if (!family) return;
    if (!confirm(`Remove "${name}" from the family? This cannot be undone.`)) return;
    setError("");
    try {
      await api.deleteDevice(deviceId);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function revokeAndRepairDevice(device: Family["devices"][number]) {
    if (!family) return;
    if (
      !confirm(
        `Revoke "${device.name}"'s current access token and generate a new pairing code? The device will stop syncing until re-paired.`
      )
    ) {
      return;
    }
    setError("");
    try {
      const res = await api.revokeDevice(device.id);
      await refreshFamilyAndProfiles(family.id);
      setDeviceName(device.name);
      setPlatform(device.platform);
      setCode(res.pairing_code);
      setIsPairModalOpen(true);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function togglePauseInternet(deviceId: string, paused: boolean, durationMinutes?: number | null) {
    if (!family) return;
    setError("");
    try {
      await api.pauseDeviceInternet(deviceId, paused, durationMinutes);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message || "Failed to update internet pause");
    }
  }

  async function assignDevice(deviceId: string, newChildUserId: string) {
    if (!family) return;
    setError("");
    try {
      await api.assignDeviceChild(deviceId, newChildUserId || null);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message);
    }
  }

  function closeModal() {
    setIsPairModalOpen(false);
    setDeviceName("");
    setPlatform("android");
    setChildUserId("");
    setPolicyProfileId("");
    setCode("");
  }

  const children = family?.members.filter((m) => m.role !== "parent") || [];

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  if (!family) {
    return (
      <div className="container">
        <h1>Devices</h1>
        <div className="card" style={{ maxWidth: 500 }}>
          <p>Create a family before connecting devices.</p>
          <Link href="/dashboard/family" className="button">
            Create family
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="container">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "1rem" }}>
        <div>
          <h1 style={{ margin: 0 }}>Devices</h1>
          <p style={{ margin: "0.25rem 0 0", color: "var(--muted)", fontSize: "0.95rem" }}>
            Connect your family&apos;s Android phones or Windows PCs and manage their protection.
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <button onClick={() => setIsWizardOpen(true)}>
            <Plus size={16} />
            Add a device
          </button>
          <button className="secondary" onClick={() => setIsPairModalOpen(true)} title="Skip the questions and just get a pairing code">
            <QrCode size={16} />
            Quick pair code
          </button>
        </div>
      </div>

      {error && <div className="error" style={{ marginTop: "1rem" }}>{error}</div>}

      <div style={{ marginTop: "1rem" }}>
        <TimeRequestsBanner
          requests={timeRequests}
          onResolved={() => {
            if (family?.id) refreshFamilyAndProfiles(family.id);
          }}
        />
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>Connected devices</h2>
        {family.devices.length === 0 ? (
          <p>
            No devices paired yet. Click <strong>Add a device</strong> to protect your first device in 3 quick steps.
          </p>
        ) : (
          <>
            <div className="desktop-only" style={{ overflowX: "auto" }}>
              <table className="table devices-table" style={{ width: "100%", fontSize: "0.9rem" }}>
                <thead>
                  <tr>
                    <th>Device</th>
                    <th>Person</th>
                    <th>Platform</th>
                    <th>Protection</th>
                    <th style={{ whiteSpace: "nowrap" }}>Last seen</th>
                    <th>Location</th>
                    <th style={{ width: 48, textAlign: "right" }}>
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {family.devices.map((device) => {
                    const online = isDeviceOnline(device.last_check_in);
                    const isMenuOpen = openMenu?.deviceId === device.id;
                    return (
                      <tr key={device.id}>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: "0.55rem" }}>
                            <span
                              style={{
                                display: "inline-block",
                                width: 8,
                                height: 8,
                                flexShrink: 0,
                                borderRadius: "50%",
                                background: online ? "#16a34a" : "#9ca3af",
                                boxShadow: online ? "0 0 0 3px rgba(22, 163, 74, 0.16)" : undefined,
                              }}
                              title={online ? "Online" : "Offline"}
                            />
                            <Link
                              href={`/dashboard/devices/${device.id}/policy`}
                              style={{ color: "var(--text)", fontWeight: 600 }}
                            >
                              {device.name}
                            </Link>
                          </div>
                        </td>
                        <td>
                          <select
                            aria-label={`Assign ${device.name} to person`}
                            className="input"
                            value={device.child_user_id || ""}
                            onChange={(e) => assignDevice(device.id, e.target.value)}
                            style={{
                              width: "auto",
                              minWidth: 110,
                              maxWidth: 155,
                              padding: "0.3rem 0.55rem",
                              fontSize: "0.84rem",
                              borderRadius: 8,
                              backgroundColor: "#f8fafc",
                            }}
                          >
                            <option value="">Unassigned</option>
                            {children.map((child) => (
                              <option key={child.user_id} value={child.user_id}>
                                {child.name}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          {renderPlatformSummary(device.platform, device.app_version, latestUpdates)}
                        </td>
                        <td>
                          {renderDeviceStatus(
                            device.id,
                            device.platform,
                            device.is_paired,
                            device.protection_status,
                            device.policy_profile_name,
                            device.internet_paused,
                            device.pause_until,
                            device.active_time_grants
                          )}
                        </td>
                        <td style={{ whiteSpace: "nowrap", color: "var(--muted)", fontSize: "0.86rem" }}>
                          {device.last_check_in ? formatRelative(device.last_check_in) : "—"}
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          {device.last_location ? (
                            <div>
                              <Link
                                href="/dashboard/location"
                                title={`Coordinates: ${device.last_location.latitude.toFixed(4)}, ${device.last_location.longitude.toFixed(4)}`}
                                style={{ display: "inline-flex", alignItems: "center", gap: "0.25rem", fontSize: "0.84rem", fontWeight: 500 }}
                              >
                                <MapPin size={13} />
                                View map
                              </Link>
                              <div>
                                <small style={{ color: "var(--muted)" }}>{formatRelative(device.last_location.updated_at)}</small>
                              </div>
                            </div>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                          <button
                            type="button"
                            data-device-menu-trigger="true"
                            className={`icon-menu-trigger${isMenuOpen ? " open" : ""}`}
                            onClick={(e) => toggleDeviceMenu(device.id, e.currentTarget)}
                            aria-label={`Actions for ${device.name}`}
                            aria-haspopup="menu"
                            aria-expanded={isMenuOpen}
                          >
                            <MoreHorizontal size={17} />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <ul className="list mobile-only">
              {family.devices.map((device) => {
                const isMenuOpen = openMenu?.deviceId === device.id;
                return (
                  <li key={device.id} style={{ flexDirection: "column", alignItems: "stretch", gap: "0.6rem" }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                        <span
                          style={{
                            display: "inline-block",
                            width: 8,
                            height: 8,
                            borderRadius: "50%",
                            background: isDeviceOnline(device.last_check_in) ? "#16a34a" : "#9ca3af",
                          }}
                        />
                        <strong>{device.name}</strong>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.45rem" }}>
                        <span className={`badge ${device.is_paired ? "badge-green" : "badge-amber"}`}>
                          {device.is_paired ? "paired" : "pending"}
                        </span>
                        <button
                          type="button"
                          data-device-menu-trigger="true"
                          className={`icon-menu-trigger${isMenuOpen ? " open" : ""}`}
                          onClick={(e) => toggleDeviceMenu(device.id, e.currentTarget)}
                          aria-label={`Actions for ${device.name}`}
                          aria-haspopup="menu"
                          aria-expanded={isMenuOpen}
                        >
                          <MoreHorizontal size={17} />
                        </button>
                      </div>
                    </div>
                    <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                      {formatPlatform(device.platform)}
                      {device.app_version ? ` · v${device.app_version}` : ""} ·{" "}
                      {device.last_check_in ? `Last seen ${formatRelative(device.last_check_in)}` : "Not connected yet"}
                    </div>
                    {renderDeviceStatus(
                      device.id,
                      device.platform,
                      device.is_paired,
                      device.protection_status,
                      device.policy_profile_name,
                      device.internet_paused,
                      device.pause_until,
                      device.active_time_grants
                    )}
                    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                      <label htmlFor={`mobile-assign-${device.id}`} style={{ margin: 0, fontSize: "0.82rem", color: "var(--muted)" }}>
                        Person:
                      </label>
                      <select
                        id={`mobile-assign-${device.id}`}
                        className="input"
                        value={device.child_user_id || ""}
                        onChange={(e) => assignDevice(device.id, e.target.value)}
                        style={{ width: "auto", minWidth: 130, padding: "0.3rem 0.5rem", fontSize: "0.82rem" }}
                      >
                        <option value="">Unassigned</option>
                        {children.map((child) => (
                          <option key={child.user_id} value={child.user_id}>
                            {child.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </div>

      {isPairModalOpen && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            backgroundColor: "rgba(15, 23, 42, 0.45)",
            backdropFilter: "blur(2px)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: "1rem",
            zIndex: 50,
          }}
          onClick={(e) => {
            if (e.target === e.currentTarget) closeModal();
          }}
          role="dialog"
          aria-modal="true"
          aria-labelledby="pair-device-title"
        >
          <div className={`card pair-modal-card${code ? " has-code" : ""}`}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.35rem" }}>
              <h2 id="pair-device-title" style={{ margin: 0 }}>Quick pair a device</h2>
              <button
                onClick={closeModal}
                aria-label="Close"
                style={{ background: "transparent", color: "var(--text)", padding: "0.25rem 0.5rem" }}
              >
                ✕
              </button>
            </div>
            <p style={{ marginTop: 0, marginBottom: "1rem", color: "var(--muted)", fontSize: "0.85rem" }}>
              You&apos;ll get an 8-character code and QR code to enter into the SproutShield app on their phone or PC.
            </p>

            <div className={`pair-modal-body${code ? " has-code" : ""}`}>
              <form onSubmit={generateCode} style={{ display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
                <div>
                  <div className="form-group">
                    <label htmlFor="deviceName">Device name</label>
                    <input
                      id="deviceName"
                      type="text"
                      required
                      value={deviceName}
                      onChange={(e) => setDeviceName(e.target.value)}
                      placeholder="e.g. Leo's phone or Gran's laptop"
                    />
                  </div>
                  <div className="form-group">
                    <label htmlFor="platform">Device type</label>
                    <select id="platform" value={platform} onChange={(e) => setPlatform(e.target.value)}>
                      <option value="android">Android Phone / Tablet</option>
                      <option value="windows">Windows PC</option>
                    </select>
                  </div>
                  {children.length > 0 && (
                    <div className="form-group">
                      <label htmlFor="pairChild">Who uses this device? (optional)</label>
                      <select id="pairChild" value={childUserId} onChange={(e) => setChildUserId(e.target.value)}>
                        <option value="">Unassigned</option>
                        {children.map((child) => (
                          <option key={child.user_id} value={child.user_id}>
                            {child.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                  {profiles.length > 0 && (
                    <div className="form-group">
                      <label htmlFor="pairProfile">Apply shared rules (optional)</label>
                      <select
                        id="pairProfile"
                        value={policyProfileId}
                        onChange={(e) => setPolicyProfileId(e.target.value)}
                      >
                        <option value="">Automatic for this person (recommended)</option>
                        {profiles.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                </div>
                <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.6rem", marginTop: "0.75rem" }}>
                  <button type="button" className="secondary" onClick={closeModal}>
                    {code ? "Done" : "Cancel"}
                  </button>
                  <button type="submit" disabled={creating}>
                    {creating ? "Generating…" : code ? "Generate new code" : "Generate pairing code"}
                  </button>
                </div>
              </form>

              {code && <PairingInstructionsCard code={code} deviceName={deviceName} platform={platform} embedded />}
            </div>
          </div>
        </div>
      )}

      {openMenu && (() => {
        const activeMenuDevice = family.devices.find((d) => d.id === openMenu.deviceId);
        if (!activeMenuDevice) return null;
        return (
          <div
            ref={menuRef}
            className="dropdown-menu"
            role="menu"
            aria-label={`Actions for ${activeMenuDevice.name}`}
            style={{
              top: openMenu.top,
              right: openMenu.right,
              transform: openMenu.openUp ? "translateY(-100%)" : undefined,
            }}
          >
            <Link
              href={`/dashboard/devices/${activeMenuDevice.id}/policy`}
              className="dropdown-item"
              role="menuitem"
              onClick={() => setOpenMenu(null)}
            >
              <Settings size={15} />
              Rules &amp; policy
            </Link>
            <Link
              href={`/dashboard/devices/${activeMenuDevice.id}/usage`}
              className="dropdown-item"
              role="menuitem"
              onClick={() => setOpenMenu(null)}
            >
              <BarChart3 size={15} />
              Screen time &amp; usage
            </Link>
            <div className="dropdown-divider" />
            <button
              type="button"
              className="dropdown-item"
              role="menuitem"
              onClick={async () => {
                const targetId = activeMenuDevice.id;
                setOpenMenu(null);
                try {
                  await api.grantBonusTime(targetId, 15, "device", null, "Quick +15m bonus");
                  if (family?.id) await refreshFamilyAndProfiles(family.id);
                } catch (err: any) {
                  setError(err?.message || "Failed to add bonus time");
                }
              }}
            >
              <Plus size={15} />
              Grant +15m bonus time
            </button>
            {activeMenuDevice.internet_paused ? (
              <button
                type="button"
                className="dropdown-item"
                role="menuitem"
                onClick={() => {
                  setOpenMenu(null);
                  togglePauseInternet(activeMenuDevice.id, false);
                }}
              >
                <PlayCircle size={15} />
                Resume internet
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="dropdown-item"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    togglePauseInternet(activeMenuDevice.id, true, 60);
                  }}
                >
                  <PauseCircle size={15} />
                  Pause internet (1h)
                </button>
                <button
                  type="button"
                  className="dropdown-item"
                  role="menuitem"
                  onClick={() => {
                    setOpenMenu(null);
                    togglePauseInternet(activeMenuDevice.id, true, null);
                  }}
                >
                  <PauseCircle size={15} />
                  Pause internet
                </button>
              </>
            )}
            <div className="dropdown-divider" />
            <button
              type="button"
              className="dropdown-item"
              role="menuitem"
              onClick={() => {
                setOpenMenu(null);
                revokeAndRepairDevice(activeMenuDevice);
              }}
            >
              <RefreshCw size={15} />
              Re-pair device
            </button>
            <button
              type="button"
              className="dropdown-item danger"
              role="menuitem"
              onClick={() => {
                setOpenMenu(null);
                removeDevice(activeMenuDevice.id, activeMenuDevice.name);
              }}
            >
              <Trash2 size={15} />
              Remove device
            </button>
          </div>
        );
      })()}

      {isWizardOpen && (
        <SetupWizardModal
          family={family}
          profiles={profiles}
          onClose={() => setIsWizardOpen(false)}
          onComplete={() => refreshFamilyAndProfiles(family.id)}
        />
      )}
    </div>
  );
}
