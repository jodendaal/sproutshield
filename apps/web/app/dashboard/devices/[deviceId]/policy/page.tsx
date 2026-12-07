"use client";

import { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { Shield, Globe, Save, X, Sparkles, CheckCircle2, AlertCircle } from "lucide-react";
import { api, Family, LlmStatus, LlmTestResult, Policy, PolicyRule, WebFilteringSettings } from "@/lib/api";
import { Breadcrumbs } from "@/components/Breadcrumbs";
import { formatPlatform } from "@/lib/format";

const defaultWebFiltering: WebFilteringSettings = {
  enabled: true,
  dns_profile: "family",
  blocked_categories: ["adult", "malware_phishing", "gambling"],
  safesearch_enabled: true,
  youtube_restricted_mode: "off",
  block_doh_bypass: true,
  friendly_block_alerts: true,
};

const webCategories = [
  { id: "adult", label: "Adult" },
  { id: "malware_phishing", label: "Malware & Phishing" },
  { id: "gambling", label: "Gambling" },
  { id: "social_media", label: "Social Media" },
  { id: "gaming", label: "Gaming" },
  { id: "video_streaming", label: "Video Streaming" },
  { id: "ai_companions", label: "AI Companions" },
];

const dnsProfileDescriptions: Record<WebFilteringSettings["dns_profile"], string> = {
  family:
    "Routes allowed lookups over encrypted Cloudflare Family DNS-over-HTTPS (1.1.1.3 / 1.0.0.3), blocking adult sites, malware, and phishing automatically — even on 5G or away from home.",
  malware:
    "Routes allowed lookups over encrypted Cloudflare Security DNS-over-HTTPS (1.1.1.2 / 1.0.0.2), blocking malware and phishing without restricting general content.",
  clean:
    "Routes allowed lookups over un-filtered encrypted Cloudflare DoH (1.1.1.1 / 1.0.0.1); only your SproutShield categories and custom domain rules block websites.",
  off:
    "Forwards allowed lookups through the device's normal OS or router DNS (e.g. your home Cloudflare Gateway or Pi-hole) while still enforcing SproutShield custom rules locally.",
};

const webPresets: { id: string; label: string; description: string; settings: WebFilteringSettings }[] = [
  {
    id: "strict_child",
    label: "Strict Child",
    description: "Family DNS + SafeSearch + Adult, Gambling, Social & AI blocked",
    settings: {
      enabled: true,
      dns_profile: "family",
      blocked_categories: ["adult", "malware_phishing", "gambling", "social_media", "ai_companions"],
      safesearch_enabled: true,
      youtube_restricted_mode: "off",
      block_doh_bypass: true,
      friendly_block_alerts: true,
    },
  },
  {
    id: "balanced_teen",
    label: "Balanced Teen",
    description: "Family DNS + SafeSearch + Adult, Malware & Gambling blocked",
    settings: {
      enabled: true,
      dns_profile: "family",
      blocked_categories: ["adult", "malware_phishing", "gambling"],
      safesearch_enabled: true,
      youtube_restricted_mode: "off",
      block_doh_bypass: true,
      friendly_block_alerts: true,
    },
  },
  {
    id: "scam_shield",
    label: "Scam & Phishing Shield",
    description: "Malware & phishing protection without SafeSearch restrictions",
    settings: {
      enabled: true,
      dns_profile: "malware",
      blocked_categories: ["malware_phishing"],
      safesearch_enabled: false,
      youtube_restricted_mode: "off",
      block_doh_bypass: true,
      friendly_block_alerts: true,
    },
  },
  {
    id: "off",
    label: "Filter Off",
    description: "Pause Web Shield filtering",
    settings: {
      enabled: false,
      dns_profile: "off",
      blocked_categories: [],
      safesearch_enabled: false,
      youtube_restricted_mode: "off",
      block_doh_bypass: false,
      friendly_block_alerts: true,
    },
  },
];

const defaultMlSettings: Policy["ml_settings"] = {
  screen_text_analysis_enabled: true,
  scan_mode: "all",
  scan_packages: [],
  scan_interval_seconds: 5,
  max_text_length: 2000,
  pause_on_low_battery: true,
  pause_when_screen_off: true,
  risk_threshold: 0.8,
  show_scam_warning_banner: false,
  llm_analysis_enabled: false,
  llm_mode: "escalate",
  llm_pre_threshold: 0.5,
  llm_include_screenshot: false,
  llm_suppress_false_positives: true,
  llm_cooldown_seconds: 30,
  auto_update_mode: "all",
  ml_model: "keeper_v1",
};

const appPresets = [
  { label: "Discord", target: "discord" },
  { label: "YouTube", target: "youtube" },
  { label: "TikTok", target: "tiktok" },
  { label: "Roblox", target: "roblox" },
  { label: "Instagram", target: "instagram" },
  { label: "Snapchat", target: "snapchat" },
];

export default function PolicyPage() {
  const { deviceId } = useParams() as { deviceId: string };
  const hasLoaded = useRef(false);
  const [deviceName, setDeviceName] = useState("");
  const [devicePlatform, setDevicePlatform] = useState("");
  const [rules, setRules] = useState<PolicyRule[]>([]);
  const [mlSettings, setMlSettings] = useState<Policy["ml_settings"]>(defaultMlSettings);
  const [webFiltering, setWebFiltering] = useState<WebFilteringSettings>(defaultWebFiltering);
  const [packageName, setPackageName] = useState("");
  const [webHost, setWebHost] = useState("");
  const [recentApps, setRecentApps] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [isDirty, setIsDirty] = useState(false);
  const [llmStatus, setLlmStatus] = useState<LlmStatus | null>(null);
  const [testingLlm, setTestingLlm] = useState(false);
  const [llmTestResult, setLlmTestResult] = useState<LlmTestResult | null>(null);

  useEffect(() => {
    hasLoaded.current = false;
    async function load() {
      try {
        const [policy, status] = await Promise.all([
          api.getDevicePolicy(deviceId) as Promise<Policy>,
          api.getLlmStatus().catch(() => null),
        ]);
        const initialRules = policy.rules || [];
        const initialMl = {
          ...defaultMlSettings,
          ...(policy.ml_settings || {}),
          ml_model: "keeper_v1" as const,
        };
        setRules(initialRules);
        setMlSettings(initialMl);
        setWebFiltering({ ...defaultWebFiltering, ...(policy.web_filtering || {}) });
        setLlmStatus(status);
        setIsDirty(false);

        let familyId = localStorage.getItem("sproutshield_family_id");
        if (!familyId) {
          const families: Family[] = await api.listFamilies();
          if (families.length > 0) {
            familyId = families[0].id;
            localStorage.setItem("sproutshield_family_id", familyId);
          }
        }
        if (familyId) {
          const family = await api.getFamily(familyId);
          const device = family.devices.find((d: { id: string; name: string }) => d.id === deviceId);
          if (device) {
            setDeviceName(device.name);
            setDevicePlatform(device.platform);
          }

          try {
            const today = new Date();
            const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
            const end = new Date(start.getTime() + 24 * 60 * 60 * 1000 - 1);
            const usage = await api.listUsageApps(familyId, {
              device_id: deviceId,
              from_date: start.toISOString(),
              to_date: end.toISOString(),
              limit: 50,
            });
            setRecentApps(usage.items.map((u) => u.process_name));
          } catch {
            setRecentApps([]);
          }
        }
      } catch (err: any) {
        setError(err.message);
      } finally {
        hasLoaded.current = true;
        setLoading(false);
      }
    }
    load();
  }, [deviceId]);

  async function handleTestLlm() {
    setTestingLlm(true);
    setLlmTestResult(null);
    try {
      const res = await api.testLlmConnection();
      setLlmTestResult(res);
    } catch (err: any) {
      setLlmTestResult({
        ok: false,
        model: llmStatus?.model ?? null,
        latency_ms: null,
        error: err.message || "Connection test failed",
      });
    } finally {
      setTestingLlm(false);
    }
  }

  function markDirty() {
    if (hasLoaded.current) {
      setIsDirty(true);
      setSaved(false);
    }
  }

  function addAppBlock(target: string) {
    const trimmed = target.trim();
    if (!trimmed) return;
    if (rules.some((r) => r.type === "app" && r.action === "block" && r.target === trimmed)) return;
    setRules([...rules, { type: "app", action: "block", target: trimmed, details: {} }]);
    setPackageName("");
    markDirty();
  }

  function addWebRule(host: string, action: "block" | "allow") {
    const normalized = host
      .trim()
      .toLowerCase()
      .replace(/^https?:\/\//, "")
      .replace(/^\*\./, "")
      .split("/")[0]
      .replace(/\.+$/, "");
    if (!normalized) return;
    setRules((prev) => [
      ...prev.filter((r) => !(r.type === "web" && r.target === normalized)),
      { type: "web", action, target: normalized, details: {} },
    ]);
    setWebHost("");
    markDirty();
  }

  function handleAddSubmit(e: React.FormEvent) {
    e.preventDefault();
    addAppBlock(packageName);
  }

  function handleAddWebSubmit(e: React.FormEvent) {
    e.preventDefault();
    addWebRule(webHost, "block");
  }

  function updateWebFiltering(patch: Partial<WebFilteringSettings>) {
    setWebFiltering((prev) => ({ ...prev, ...patch }));
    markDirty();
  }

  function toggleCategory(categoryId: string) {
    setWebFiltering((prev) => {
      const exists = prev.blocked_categories.includes(categoryId);
      const next = exists
        ? prev.blocked_categories.filter((c) => c !== categoryId)
        : [...prev.blocked_categories, categoryId];
      return { ...prev, blocked_categories: next };
    });
    markDirty();
  }

  function removeRuleByRef(targetRule: PolicyRule) {
    setRules((prev) => prev.filter((r) => r !== targetRule));
    markDirty();
  }

  function updateMlSettings(patch: Partial<Policy["ml_settings"]>) {
    setMlSettings((prev) => ({ ...prev, ...patch }));
    markDirty();
  }

  async function savePolicy() {
    setSaving(true);
    setError("");
    setSaved(false);
    try {
      await api.updateDevicePolicy(deviceId, {
        version: 1,
        rules,
        app_rules: [],
        web_rules: [],
        time_rules: [],
        location_rules: [],
        ml_settings: { ...mlSettings, ml_model: "keeper_v1" },
        web_filtering: webFiltering,
      });
      setSaved(true);
      setIsDirty(false);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  const placeholder =
    devicePlatform === "windows"
      ? "e.g. discord.exe or msedge"
      : devicePlatform === "android"
      ? "e.g. com.example.app"
      : "App or package name";

  const suggestionApps = recentApps
    .filter((app) => !rules.some((r) => r.target === app))
    .slice(0, 5);

  const appRulesList = rules.filter((r) => r.type === "app");
  const webRulesList = rules.filter((r) => r.type === "web");

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  return (
    <div className="container">
      <Breadcrumbs
        crumbs={[
          { label: "Devices", href: "/dashboard/devices" },
          { label: deviceName || deviceId },
          { label: "Policy" },
        ]}
      />

      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "1rem" }}>
        <h1 style={{ margin: 0 }}>Policy for {deviceName || deviceId}</h1>
        <span style={{ color: "var(--muted)" }}>{formatPlatform(devicePlatform)} device</span>
      </div>

      {error && <div className="error" style={{ marginTop: "1rem" }}>{error}</div>}
      {saved && <div className="success" style={{ marginTop: "1rem" }}>Policy saved.</div>}

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>App blocking</h2>
        <form onSubmit={handleAddSubmit} style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem", flexWrap: "wrap" }}>
          <input
            type="text"
            list="recent-apps"
            placeholder={placeholder}
            value={packageName}
            onChange={(e) => setPackageName(e.target.value)}
            style={{ flex: 1, minWidth: 220 }}
          />
          <datalist id="recent-apps">
            {suggestionApps.map((app) => (
              <option key={app} value={app} />
            ))}
          </datalist>
          <button type="submit">
            <Shield size={16} />
            Block app
          </button>
        </form>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginBottom: "1rem" }}>
          <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>Quick block:</span>
          {appPresets.map((preset) => (
            <button
              key={preset.target}
              type="button"
              className="secondary"
              style={{ padding: "0.25rem 0.5rem", fontSize: "0.8rem" }}
              onClick={() => addAppBlock(preset.target)}
              disabled={rules.some((r) => r.target === preset.target)}
            >
              {preset.label}
            </button>
          ))}
        </div>

        {appRulesList.length === 0 ? (
          <p style={{ color: "var(--muted)" }}>No apps blocked yet. Add an app above or choose a preset.</p>
        ) : (
          <ul className="list">
            {appRulesList.map((rule, idx) => (
              <li key={`app-${rule.target}-${idx}`}>
                <span>
                  <span className="badge badge-amber">app</span>{" "}
                  {rule.action} {rule.target}
                </span>
                <button type="button" onClick={() => removeRuleByRef(rule)} className="danger" style={{ padding: "0.35rem 0.6rem" }}>
                  <X size={14} />
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
          <h2 style={{ margin: 0 }}>Web &amp; Search Safety</h2>
          <span className={`badge ${webFiltering.enabled ? "badge-green" : "badge-amber"}`}>
            {webFiltering.enabled ? `Cloudflare (${webFiltering.dns_profile})` : "Filtering paused"}
          </span>
        </div>
        <p style={{ color: "var(--muted)", fontSize: "0.9rem", marginTop: "0.35rem" }}>
          Checks every domain lookup on-device (using Windows local DNS filtering or Android&apos;s built-in local VPN — traffic is not routed through external VPN servers) and resolves allowed sites upstream via encrypted <strong>Cloudflare DNS-over-HTTPS (DoH)</strong>.
        </p>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginBottom: "1rem" }}>
          {webPresets.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className="secondary"
              title={preset.description}
              onClick={() => updateWebFiltering(preset.settings)}
              style={{ padding: "0.4rem 0.75rem", fontSize: "0.85rem" }}
            >
              {preset.label}
            </button>
          ))}
        </div>

        <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.75rem", cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={webFiltering.enabled}
            onChange={(e) => updateWebFiltering({ enabled: e.target.checked })}
            style={{ width: "auto" }}
          />
          <span><strong>Enable Web Shield</strong> (on-device DNS filter + encrypted Cloudflare upstream)</span>
        </label>

        <div style={{ opacity: webFiltering.enabled ? 1 : 0.6 }}>
          <div style={{ display: "grid", gap: "0.75rem", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", marginBottom: "1rem" }}>
            <div>
              <label htmlFor="dns-profile">Protective DNS level</label>
              <select
                id="dns-profile"
                value={webFiltering.dns_profile}
                onChange={(e) =>
                  updateWebFiltering({
                    dns_profile: e.target.value as WebFilteringSettings["dns_profile"],
                  })
                }
              >
                <option value="family">Cloudflare Family (blocks adult, malware &amp; phishing)</option>
                <option value="malware">Cloudflare Security (blocks malware &amp; phishing only)</option>
                <option value="clean">Cloudflare Encrypted (custom rules &amp; categories only)</option>
                <option value="off">System / Home DNS (custom rules only)</option>
              </select>
              <p style={{ color: "var(--muted)", fontSize: "0.82rem", margin: "0.35rem 0 0" }}>
                {dnsProfileDescriptions[webFiltering.dns_profile] || dnsProfileDescriptions.family}
              </p>
            </div>

            <div>
              <label htmlFor="youtube-restricted">YouTube Restricted Mode</label>
              <select
                id="youtube-restricted"
                value={webFiltering.youtube_restricted_mode}
                onChange={(e) =>
                  updateWebFiltering({
                    youtube_restricted_mode: e.target.value as WebFilteringSettings["youtube_restricted_mode"],
                  })
                }
              >
                <option value="off">Off (default)</option>
                <option value="moderate">Moderate (blocks mature videos)</option>
                <option value="strict">Strict (curated child-safe only)</option>
              </select>
              <p style={{ color: "var(--muted)", fontSize: "0.82rem", margin: "0.35rem 0 0" }}>
                Applies YouTube&apos;s SafeSearch DNS mapping (<code>restrict.youtube.com</code> / <code>restrictmoderate.youtube.com</code>).
              </p>
            </div>
          </div>

          <div style={{ display: "grid", gap: "0.65rem", marginBottom: "1rem" }}>
            <div>
              <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={webFiltering.safesearch_enabled}
                  onChange={(e) => updateWebFiltering({ safesearch_enabled: e.target.checked })}
                  style={{ width: "auto" }}
                />
                <span><strong>Enforce SafeSearch</strong> (Google, Bing, DuckDuckGo)</span>
              </label>
              <p style={{ color: "var(--muted)", fontSize: "0.82rem", margin: "0.2rem 0 0 1.5rem" }}>
                Forces SafeSearch at the DNS layer for supported search engines.
              </p>
            </div>

            <div>
              <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={webFiltering.block_doh_bypass}
                  onChange={(e) => updateWebFiltering({ block_doh_bypass: e.target.checked })}
                  style={{ width: "auto" }}
                />
                <span><strong>Prevent browser Secure DNS (DoH) bypass</strong></span>
              </label>
              <p style={{ color: "var(--muted)", fontSize: "0.82rem", margin: "0.2rem 0 0 1.5rem" }}>
                Locks built-in browser Secure DNS off in Edge, Chrome, and Firefox so websites cannot bypass Web Shield or your home router DNS. Off-device DNS still leaves encrypted through Cloudflare DoH — uncheck if you want browsers to use their own Secure DNS directly (which bypasses browser filtering).
              </p>
            </div>

            <div>
              <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={webFiltering.friendly_block_alerts}
                  onChange={(e) => updateWebFiltering({ friendly_block_alerts: e.target.checked })}
                  style={{ width: "auto" }}
                />
                <span><strong>Notify on blocked sites</strong></span>
              </label>
              <p style={{ color: "var(--muted)", fontSize: "0.82rem", margin: "0.2rem 0 0 1.5rem" }}>
                Displays an on-screen popup on Windows/Android when a website is blocked and sends an alert for category or custom-rule blocks.
              </p>
            </div>
          </div>

          <div style={{ marginBottom: "1rem" }}>
            <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.45rem" }}>Blocked categories</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem" }}>
              {webCategories.map((cat) => {
                const active = webFiltering.blocked_categories.includes(cat.id);
                return (
                  <button
                    key={cat.id}
                    type="button"
                    className={active ? "" : "secondary"}
                    onClick={() => toggleCategory(cat.id)}
                    style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }}
                  >
                    {active ? "✓ " : ""}{cat.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div style={{ paddingTop: "0.85rem", borderTop: "1px solid var(--border)" }}>
          <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.45rem" }}>
            Custom website rules (Always Block &amp; Always Allow)
          </div>
          <form onSubmit={handleAddWebSubmit} style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
            <input
              type="text"
              placeholder="e.g. example.com or bbc.co.uk"
              value={webHost}
              onChange={(e) => setWebHost(e.target.value)}
              style={{ flex: 1, minWidth: 220 }}
            />
            <button type="submit">
              <Globe size={16} />
              Block site
            </button>
            <button type="button" className="secondary" onClick={() => addWebRule(webHost, "allow")}>
              Always allow
            </button>
          </form>
          {webRulesList.length === 0 ? (
            <p style={{ color: "var(--muted)", marginBottom: 0 }}>
              No custom domain overrides yet. Category &amp; Cloudflare Family protection still apply automatically.
            </p>
          ) : (
            <ul className="list">
              {webRulesList.map((rule, idx) => (
                <li key={`web-${rule.target}-${idx}`}>
                  <span>
                    <span className={`badge ${rule.action === "allow" ? "badge-green" : "badge-red"}`}>
                      {rule.action}
                    </span>{" "}
                    {rule.target}
                  </span>
                  <button type="button" onClick={() => removeRuleByRef(rule)} className="danger" style={{ padding: "0.35rem 0.6rem" }}>
                    <X size={14} />
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>Risk detection</h2>

        <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "1rem", cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={mlSettings.screen_text_analysis_enabled}
            onChange={(e) => updateMlSettings({ screen_text_analysis_enabled: e.target.checked })}
            style={{ width: "auto" }}
          />
          <span>Enable on-device screen text analysis</span>
        </label>

        <div style={{ opacity: mlSettings.screen_text_analysis_enabled ? 1 : 0.6 }}>
          <label htmlFor="risk-threshold">
            Alert certainty: <strong>{Math.round(mlSettings.risk_threshold * 100)}%</strong>
          </label>
          <div style={{ display: "flex", alignItems: "center", gap: "1rem", marginTop: "0.5rem" }}>
            <span style={{ fontSize: "0.85rem", color: "var(--muted)" }}>More alerts</span>
            <input
              id="risk-threshold"
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={mlSettings.risk_threshold}
              onChange={(e) => updateMlSettings({ risk_threshold: parseFloat(e.target.value) })}
              style={{ flex: 1 }}
            />
            <span style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Higher certainty</span>
          </div>
          <p style={{ color: "var(--muted)", fontSize: "0.9rem" }}>
            Alerts are only sent when the risk model is at least this confident.
          </p>

          <div style={{ display: "grid", gap: "0.75rem", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", marginTop: "1rem" }}>
            <div>
              <label htmlFor="scan-mode">Scan scope</label>
              <select
                id="scan-mode"
                value={mlSettings.scan_mode}
                onChange={(e) => updateMlSettings({ scan_mode: e.target.value })}
              >
                <option value="all">All apps</option>
                <option value="selected">Selected apps only</option>
              </select>
            </div>
            {mlSettings.scan_mode === "selected" && (
              <div>
                <label htmlFor="scan-packages">Apps to scan (comma-separated)</label>
                <input
                  id="scan-packages"
                  type="text"
                  placeholder="e.g. discord, chrome, msedge"
                  value={(mlSettings.scan_packages || []).join(", ")}
                  onChange={(e) =>
                    updateMlSettings({
                      scan_packages: e.target.value
                        .split(",")
                        .map((s) => s.trim())
                        .filter(Boolean),
                    })
                  }
                />
              </div>
            )}
          </div>

          <div style={{ display: "flex", gap: "1.5rem", flexWrap: "wrap", marginTop: "1rem" }}>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={mlSettings.pause_when_screen_off}
                onChange={(e) => updateMlSettings({ pause_when_screen_off: e.target.checked })}
                style={{ width: "auto" }}
              />
              <span>Pause when screen is locked / off</span>
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={mlSettings.pause_on_low_battery}
                onChange={(e) => updateMlSettings({ pause_on_low_battery: e.target.checked })}
                style={{ width: "auto" }}
              />
              <span>Pause on low battery</span>
            </label>
          </div>

          <div style={{ marginTop: "1rem", paddingTop: "1rem", borderTop: "1px solid var(--border)" }}>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={Boolean(mlSettings.show_scam_warning_banner)}
                onChange={(e) => updateMlSettings({ show_scam_warning_banner: e.target.checked })}
                style={{ width: "auto" }}
              />
              <span><strong>Scam Shield warning:</strong> show an on-screen warning when a high-confidence scam is detected</span>
            </label>
            <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "0.25rem 0 0 1.5rem" }}>
              Recommended for elderly or vulnerable family members — warns them immediately before they send money or install remote-access apps.
            </p>
          </div>

          <div style={{ marginTop: "1.25rem", paddingTop: "1rem", borderTop: "1px solid var(--border)" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                <Sparkles size={18} />
                <h3 style={{ margin: 0, fontSize: "1.05rem" }}>AI-enhanced alert triage (Optional)</h3>
                {llmStatus && (
                  <span className={`badge ${llmStatus.enabled ? "badge-green" : "badge-amber"}`}>
                    {llmStatus.enabled ? `Server LLM: ${llmStatus.model || "enabled"}` : "Server LLM disabled"}
                  </span>
                )}
              </div>
              {llmStatus?.enabled && (
                <button
                  type="button"
                  className="secondary"
                  onClick={handleTestLlm}
                  disabled={testingLlm}
                  style={{ padding: "0.35rem 0.75rem", fontSize: "0.85rem" }}
                >
                  {testingLlm ? "Testing…" : "Test LLM connection"}
                </button>
              )}
            </div>

            {llmTestResult && (
              <div
                className={llmTestResult.ok ? "success" : "error"}
                style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.75rem", fontSize: "0.9rem" }}
              >
                {llmTestResult.ok ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
                <span>
                  {llmTestResult.ok
                    ? `LLM is working (${llmTestResult.model || "configured model"} responded in ${llmTestResult.latency_ms}ms).`
                    : `LLM test failed: ${llmTestResult.error || "Unknown error"}`}
                </span>
              </div>
            )}

            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={Boolean(mlSettings.llm_analysis_enabled)}
                onChange={(e) => updateMlSettings({ llm_analysis_enabled: e.target.checked })}
                style={{ width: "auto" }}
              />
              <span>Escalate suspicious on-screen text to the server LLM for a second opinion</span>
            </label>
            <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "0.25rem 0 0.75rem 1.5rem" }}>
              Improves accuracy and reduces false positives. Captured text is analysed in memory only and is{" "}
              <strong>never stored or shown to parents</strong> — only a redacted summary is saved if a genuine risk is confirmed.
              {llmStatus && !llmStatus.enabled && (
                <> To activate, set <code>LLM_ENABLED=true</code> on your SproutShield server.</>
              )}
            </p>

            {mlSettings.llm_analysis_enabled && (
              <div style={{ marginLeft: "1.5rem", display: "grid", gap: "0.75rem" }}>
                <div>
                  <label htmlFor="llm-pre-threshold">
                    Escalation sensitivity: <strong>{Math.round((mlSettings.llm_pre_threshold ?? 0.5) * 100)}%</strong>
                  </label>
                  <div style={{ display: "flex", alignItems: "center", gap: "1rem", marginTop: "0.25rem" }}>
                    <span style={{ fontSize: "0.85rem", color: "var(--muted)" }}>More checks</span>
                    <input
                      id="llm-pre-threshold"
                      type="range"
                      min={0.2}
                      max={0.95}
                      step={0.05}
                      value={mlSettings.llm_pre_threshold ?? 0.5}
                      onChange={(e) => updateMlSettings({ llm_pre_threshold: parseFloat(e.target.value) })}
                      style={{ flex: 1 }}
                    />
                    <span style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Fewer checks</span>
                  </div>
                  <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.25rem 0 0" }}>
                    Local detections at or above this confidence are sent to the LLM for verification.
                  </p>
                </div>

                <div style={{ display: "flex", gap: "1.5rem", flexWrap: "wrap", alignItems: "center" }}>
                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={mlSettings.llm_suppress_false_positives ?? true}
                      onChange={(e) => updateMlSettings({ llm_suppress_false_positives: e.target.checked })}
                      style={{ width: "auto" }}
                    />
                    <span>Suppress false positives when the LLM deems content benign</span>
                  </label>

                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <span>Cooldown (sec):</span>
                    <input
                      type="number"
                      min={5}
                      max={300}
                      value={mlSettings.llm_cooldown_seconds ?? 30}
                      onChange={(e) =>
                        updateMlSettings({
                          llm_cooldown_seconds: Math.max(5, Math.min(300, parseInt(e.target.value, 10) || 30)),
                        })
                      }
                      style={{ width: "80px" }}
                    />
                  </label>
                </div>
              </div>
            )}
          </div>

          <div style={{ marginTop: "1.25rem", paddingTop: "1rem", borderTop: "1px solid var(--border)" }}>
            <label htmlFor="auto-update-mode"><strong>App auto-updates</strong></label>
            <select
              id="auto-update-mode"
              value={mlSettings.auto_update_mode ?? "all"}
              onChange={(e) =>
                updateMlSettings({
                  auto_update_mode: e.target.value as "all" | "required_only" | "off",
                })
              }
              style={{ marginTop: "0.35rem", maxWidth: 380, display: "block" }}
            >
              <option value="all">All updates (recommended — silent on Windows, prompt on Android)</option>
              <option value="required_only">Required security/compatibility updates only</option>
              <option value="off">Off (manual updates only)</option>
            </select>
            <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "0.25rem 0 0" }}>
              Windows agents verify SHA-256 checksums and install updates silently in the background. Android shows a 1-tap update prompt in Parent Settings.
            </p>
          </div>
        </div>
      </div>

      {isDirty && (
        <div
          className="card"
          style={{
            position: "sticky",
            bottom: "1rem",
            marginTop: "1rem",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "1rem",
            boxShadow: "0 4px 12px rgba(0,0,0,0.1)",
          }}
        >
          <span style={{ fontWeight: 500 }}>You have unsaved changes.</span>
          <button onClick={savePolicy} disabled={saving}>
            <Save size={16} />
            {saving ? "Saving…" : "Save policy"}
          </button>
        </div>
      )}
    </div>
  );
}
