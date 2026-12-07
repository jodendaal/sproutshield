"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import QRCode from "qrcode";
import { Settings, BarChart3, Trash2, Copy, Check, Plus, ExternalLink } from "lucide-react";
import { api, Family, getPublicServerUrl, PolicyProfile, ProtectionStatus, UpdateManifest } from "@/lib/api";
import { formatPlatform, formatRelative, isDeviceOnline } from "@/lib/format";

function renderProtectionBadges(
  platform: string,
  isPaired?: boolean,
  ps?: ProtectionStatus | null,
  policyProfileName?: string | null
) {
  if (!isPaired && !ps && !policyProfileName) return null;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "0.25rem", marginTop: "0.25rem" }}>
      {policyProfileName && (
        <span
          className="badge badge-green"
          title={`Inheriting Web Safety rules from shared profile "${policyProfileName}"`}
        >
          Profile: {policyProfileName}
        </span>
      )}
      {!ps && isPaired && (
        <span className="badge badge-amber" title="Device has not reported Web Shield status yet">
          Web Shield pending
        </span>
      )}
      {ps && (
        <>
          {ps.private_dns_conflict ? (
            <span className="badge badge-red" title={`Private DNS override: ${ps.private_dns_mode || "strict"}`}>
              Private DNS conflict
            </span>
          ) : ps.web_shield === "active" ? (
            <span
              className="badge badge-green"
              title={
                ps.browser_doh_locked
                  ? "Web Shield active: filtering DNS locally and forwarding encrypted DNS over Cloudflare DoH (browser DoH bypass locked off)"
                  : "Web Shield active: filtering DNS locally and forwarding encrypted DNS over Cloudflare DoH"
              }
            >
              Web Shield
            </span>
          ) : ps.web_shield === "error" ? (
            <span className="badge badge-red" title="Web Shield local DNS filter or VPN reported an error">
              Web Shield error
            </span>
          ) : (
            <span className="badge badge-amber" title="Web Shield DNS filtering is currently paused by policy">
              Web Shield off
            </span>
          )}
          {platform.toLowerCase() === "android" && ps.accessibility === "off" && (
            <span className="badge badge-amber">Accessibility off</span>
          )}
          {ps.parent_pin_set && <span className="badge badge-green">PIN lock</span>}
        </>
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
  const [latestUpdates, setLatestUpdates] = useState<Record<string, UpdateManifest>>({});
  const [deviceName, setDeviceName] = useState("");
  const [platform, setPlatform] = useState("android");
  const [childUserId, setChildUserId] = useState("");
  const [policyProfileId, setPolicyProfileId] = useState("");
  const [code, setCode] = useState("");
  const [qrDataUrl, setQrDataUrl] = useState("");
  const [copied, setCopied] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [isPairModalOpen, setIsPairModalOpen] = useState(false);

  useEffect(() => {
    async function load() {
      try {
        const families: Family[] = await api.listFamilies();
        if (families.length > 0) {
          const data = await api.getFamily(families[0].id);
          localStorage.setItem("sproutshield_family_id", data.id);
          setFamily(data);
          api.listFamilyProfiles(data.id).then(setProfiles).catch(() => {});
          return;
        }
        const familyId = localStorage.getItem("sproutshield_family_id");
        if (familyId) {
          const data = await api.getFamily(familyId);
          setFamily(data);
          api.listFamilyProfiles(data.id).then(setProfiles).catch(() => {});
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
      const refreshed = await api.getFamily(family.id);
      setFamily(refreshed);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  }

  async function removeDevice(deviceId: string, deviceName: string) {
    if (!family) return;
    if (!confirm(`Remove "${deviceName}" from the family? This cannot be undone.`)) return;
    setError("");
    try {
      await api.deleteDevice(deviceId);
      const refreshed = await api.getFamily(family.id);
      setFamily(refreshed);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function assignDevice(deviceId: string, newChildUserId: string) {
    if (!family) return;
    setError("");
    try {
      await api.assignDeviceChild(deviceId, newChildUserId || null);
      const refreshed = await api.getFamily(family.id);
      setFamily(refreshed);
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
    setQrDataUrl("");
    setCopied(false);
    setCopiedLink(false);
  }

  const pairUri = code
    ? `sproutshield://pair?code=${encodeURIComponent(code)}&server=${encodeURIComponent(getPublicServerUrl())}`
    : "";

  useEffect(() => {
    let active = true;
    if (!pairUri) {
      setQrDataUrl("");
      return;
    }
    QRCode.toDataURL(pairUri, { width: 176, margin: 1 })
      .then((url: string) => {
        if (active) setQrDataUrl(url);
      })
      .catch(() => {
        if (active) setQrDataUrl("");
      });
    return () => {
      active = false;
    };
  }, [pairUri]);

  const children = family?.members.filter((m) => m.role !== "parent") || [];

  async function copyCode() {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard unavailable
    }
  }

  async function copyPairLink() {
    if (!pairUri) return;
    try {
      await navigator.clipboard.writeText(pairUri);
      setCopiedLink(true);
      setTimeout(() => setCopiedLink(false), 2000);
    } catch {
      // Clipboard unavailable
    }
  }

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  if (!family) {
    return (
      <div className="container">
        <h1>Devices</h1>
        <div className="card" style={{ maxWidth: 500 }}>
          <p>Create a family before pairing devices.</p>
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
            Pair your children&apos;s Android phones or Windows PCs and manage their rules.
          </p>
        </div>
        <button onClick={() => setIsPairModalOpen(true)}>
          <Plus size={16} />
          Pair device
        </button>
      </div>

      {error && <div className="error" style={{ marginTop: "1rem" }}>{error}</div>}

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>Paired devices</h2>
        {family.devices.length === 0 ? (
          <p>No devices paired yet. Click <strong>Pair device</strong> to add one.</p>
        ) : (
          <>
            <div className="desktop-only" style={{ overflowX: "auto" }}>
              <table className="table" style={{ minWidth: 720 }}>
                <thead>
                  <tr>
                    <th>Device</th>
                    <th>Assigned to</th>
                    <th>Platform</th>
                    <th>Status</th>
                    <th>Last contact</th>
                    <th>Last location</th>
                    <th style={{ textAlign: "right" }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {family.devices.map((device) => (
                    <tr key={device.id}>
                      <td>
                        <span
                          style={{
                            display: "inline-block",
                            width: 8,
                            height: 8,
                            borderRadius: "50%",
                            background: isDeviceOnline(device.last_check_in) ? "#16a34a" : "#9ca3af",
                            marginRight: "0.5rem",
                          }}
                          title={isDeviceOnline(device.last_check_in) ? "Online" : "Offline"}
                        />
                        <strong>{device.name}</strong>
                      </td>
                      <td>
                        <select
                          aria-label={`Assign ${device.name} to child`}
                          className="input"
                          value={device.child_user_id || ""}
                          onChange={(e) => assignDevice(device.id, e.target.value)}
                          style={{ width: "auto", minWidth: 120, padding: "0.3rem 0.5rem", fontSize: "0.85rem" }}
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
                        {formatPlatform(device.platform)}
                        {device.app_version && (
                          <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: "0.15rem" }}>
                            v{device.app_version}
                            {(() => {
                              const manifest = latestUpdates[device.platform.toLowerCase()];
                              if (!manifest?.latest_version) return null;
                              if (compareSemver(device.app_version, manifest.latest_version) >= 0) return null;
                              const required = compareSemver(device.app_version, manifest.min_supported_version) < 0;
                              return (
                                <>
                                  {" "}
                                  <a
                                    href={manifest.release_url || manifest.download_url || "#"}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className={`badge ${required ? "badge-red" : "badge-amber"}`}
                                    style={{ textDecoration: "none" }}
                                  >
                                    {required ? `Update required (v${manifest.latest_version})` : `v${manifest.latest_version} available`}
                                  </a>
                                </>
                              );
                            })()}
                          </div>
                        )}
                      </td>
                      <td>
                        <span className={`badge ${device.is_paired ? "badge-green" : "badge-amber"}`}>
                          {device.is_paired ? "paired" : "pending"}
                        </span>
                        {renderProtectionBadges(device.platform, device.is_paired, device.protection_status, device.policy_profile_name)}
                      </td>
                      <td>{device.last_check_in ? formatRelative(device.last_check_in) : "—"}</td>
                      <td>
                        {device.last_location ? (
                          <>
                            {device.last_location.latitude.toFixed(4)}, {device.last_location.longitude.toFixed(4)}
                            <br />
                            <small>{formatRelative(device.last_location.updated_at)}</small>
                          </>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                        <div style={{ display: "inline-flex", gap: "0.4rem", alignItems: "center" }}>
                          <Link
                            href={`/dashboard/devices/${device.id}/policy`}
                            className="button secondary"
                            style={{ padding: "0.35rem 0.65rem", fontSize: "0.85rem" }}
                          >
                            <Settings size={14} />
                            Policy
                          </Link>
                          <Link
                            href={`/dashboard/devices/${device.id}/usage`}
                            className="button secondary"
                            style={{ padding: "0.35rem 0.65rem", fontSize: "0.85rem" }}
                          >
                            <BarChart3 size={14} />
                            Usage
                          </Link>
                          <button
                            className="danger"
                            style={{ padding: "0.35rem 0.65rem", fontSize: "0.85rem" }}
                            onClick={() => removeDevice(device.id, device.name)}
                          >
                            <Trash2 size={14} />
                            Remove
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <ul className="list mobile-only">
              {family.devices.map((device) => (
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
                    <span className={`badge ${device.is_paired ? "badge-green" : "badge-amber"}`}>
                      {device.is_paired ? "paired" : "pending"}
                    </span>
                  </div>
                  <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                    {formatPlatform(device.platform)} · {device.last_check_in ? `Last contact ${formatRelative(device.last_check_in)}` : "No contact yet"}
                  </div>
                  {renderProtectionBadges(device.platform, device.is_paired, device.protection_status, device.policy_profile_name)}
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <label htmlFor={`mobile-assign-${device.id}`} style={{ margin: 0, fontSize: "0.82rem", color: "var(--muted)" }}>
                      Assigned to:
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
                  <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                    <Link
                      href={`/dashboard/devices/${device.id}/policy`}
                      className="button secondary"
                      style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem" }}
                    >
                      <Settings size={14} />
                      Policy
                    </Link>
                    <Link
                      href={`/dashboard/devices/${device.id}/usage`}
                      className="button secondary"
                      style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem" }}
                    >
                      <BarChart3 size={14} />
                      Usage
                    </Link>
                    <button
                      className="danger"
                      style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem", marginLeft: "auto" }}
                      onClick={() => removeDevice(device.id, device.name)}
                    >
                      <Trash2 size={14} />
                      Remove
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      {isPairModalOpen && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            backgroundColor: "rgba(0,0,0,0.4)",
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
          <div className="card" style={{ width: "100%", maxWidth: 420 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1rem" }}>
              <h2 id="pair-device-title" style={{ margin: 0 }}>Pair a new device</h2>
              <button
                onClick={closeModal}
                aria-label="Close"
                style={{ background: "transparent", color: "var(--text)", padding: "0.25rem 0.5rem" }}
              >
                ✕
              </button>
            </div>

            <form onSubmit={generateCode}>
              <div className="form-group">
                <label htmlFor="deviceName">Device name</label>
                <input
                  id="deviceName"
                  type="text"
                  required
                  value={deviceName}
                  onChange={(e) => setDeviceName(e.target.value)}
                  placeholder="e.g. Tim's phone"
                />
              </div>
              <div className="form-group">
                <label htmlFor="platform">Platform</label>
                <select id="platform" value={platform} onChange={(e) => setPlatform(e.target.value)}>
                  <option value="android">Android</option>
                  <option value="windows">Windows</option>
                </select>
              </div>
              {children.length > 0 && (
                <div className="form-group">
                  <label htmlFor="pairChild">Assign to person (optional)</label>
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
                  <label htmlFor="pairProfile">Shared Web Profile (optional)</label>
                  <select
                    id="pairProfile"
                    value={policyProfileId}
                    onChange={(e) => setPolicyProfileId(e.target.value)}
                  >
                    <option value="">Role default (standalone)</option>
                    {profiles.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div style={{ display: "flex", gap: "0.75rem" }}>
                <button type="submit" disabled={creating} style={{ flex: 1 }}>
                  {creating ? "Generating…" : "Generate pairing code"}
                </button>
                <button type="button" className="secondary" onClick={closeModal}>
                  Cancel
                </button>
              </div>
            </form>

            {code && (
              <div className="success" style={{ marginTop: "1rem" }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
                  <span>
                    Pairing code: <strong style={{ fontSize: "1.5rem", letterSpacing: "0.1em" }}>{code}</strong>
                  </span>
                  <button
                    type="button"
                    className="secondary"
                    onClick={copyCode}
                    style={{ padding: "0.3rem 0.6rem", fontSize: "0.8rem" }}
                  >
                    {copied ? <Check size={14} /> : <Copy size={14} />}
                    {copied ? "Copied" : "Copy"}
                  </button>
                </div>

                {qrDataUrl && (
                  <div style={{ display: "flex", flexDirection: "column", alignItems: "center", margin: "0.85rem 0 0.5rem" }}>
                    <img
                      src={qrDataUrl}
                      alt={`QR code for pairing ${deviceName}`}
                      width={176}
                      height={176}
                      style={{ borderRadius: 8, background: "#fff", padding: 4 }}
                    />
                    <span style={{ fontSize: "0.8rem", marginTop: "0.35rem" }}>
                      Scan on Android (includes server URL + code automatically)
                    </span>
                  </div>
                )}

                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.6rem" }}>
                  <a
                    href={pairUri}
                    className="button"
                    style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem", textDecoration: "none" }}
                  >
                    <ExternalLink size={14} />
                    Open in SproutShield app
                  </a>
                  <button
                    type="button"
                    className="secondary"
                    onClick={copyPairLink}
                    style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem" }}
                  >
                    {copiedLink ? <Check size={14} /> : <Copy size={14} />}
                    {copiedLink ? "Link copied" : "Copy link"}
                  </button>
                </div>

                <p style={{ marginBottom: 0, marginTop: "0.6rem", fontSize: "0.82rem" }}>
                  Expires in 24 hours. Pairing automatically enables Web Shield using encrypted Cloudflare protective DNS (Cloudflare Family for child profiles, Security shield for adult/elderly profiles).
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
