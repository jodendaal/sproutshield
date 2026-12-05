"use client";

import { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { Shield, Globe, Save, X, Sparkles, CheckCircle2, AlertCircle } from "lucide-react";
import { api, Family, LlmStatus, LlmTestResult, Policy, PolicyRule } from "@/lib/api";
import { Breadcrumbs } from "@/components/Breadcrumbs";
import { formatPlatform } from "@/lib/format";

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
  ml_model: "standard",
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
        const initialMl = { ...defaultMlSettings, ...(policy.ml_settings || {}) };
        setRules(initialRules);
        setMlSettings(initialMl);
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

  function addWebBlock(host: string) {
    const normalized = host
      .trim()
      .toLowerCase()
      .replace(/^https?:\/\//, "")
      .split("/")[0];
    if (!normalized) return;
    if (rules.some((r) => r.type === "web" && r.action === "block" && r.target === normalized)) return;
    setRules([...rules, { type: "web", action: "block", target: normalized, details: {} }]);
    setWebHost("");
    markDirty();
  }

  function handleAddSubmit(e: React.FormEvent) {
    e.preventDefault();
    addAppBlock(packageName);
  }

  function handleAddWebSubmit(e: React.FormEvent) {
    e.preventDefault();
    addWebBlock(webHost);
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
        ml_settings: mlSettings,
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
        <h2 style={{ marginTop: 0 }}>Website blocking</h2>
        <form onSubmit={handleAddWebSubmit} style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
          <input
            type="text"
            placeholder="e.g. example.com"
            value={webHost}
            onChange={(e) => setWebHost(e.target.value)}
            style={{ flex: 1, minWidth: 220 }}
          />
          <button type="submit">
            <Globe size={16} />
            Block website
          </button>
        </form>
        {webRulesList.length === 0 ? (
          <p style={{ color: "var(--muted)", marginBottom: 0 }}>
            No websites blocked yet. Enter a domain name above (e.g. example.com).
          </p>
        ) : (
          <ul className="list">
            {webRulesList.map((rule, idx) => (
              <li key={`web-${rule.target}-${idx}`}>
                <span>
                  <span className="badge badge-red">web</span>{" "}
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
            <label htmlFor="ml-model"><strong>On-device ML model</strong></label>
            <select
              id="ml-model"
              value={mlSettings.ml_model ?? "standard"}
              onChange={(e) =>
                updateMlSettings({
                  ml_model: e.target.value as "standard" | "keeper_v1",
                })
              }
              style={{ marginTop: "0.35rem", maxWidth: 460, display: "block" }}
            >
              <option value="standard">Standard ensemble (Keeper v0.3 + MiniLMv2 + patterns — recommended)</option>
              <option value="keeper_v1">Experimental: SproutShield Keeper v1.0 (+ patterns — faster, higher recall)</option>
            </select>
            <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "0.25rem 0 0" }}>
              Experimental Keeper v1.0 is ~3× faster and catches more risks, but can be more sensitive on casual chat. Consider setting Alert certainty to 85–90% when testing it. Devices without the experimental model fall back to Standard automatically.
            </p>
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
