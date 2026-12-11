"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Edit2,
  Globe,
  Plus,
  Save,
  Settings,
  Shield,
  Sparkles,
  X,
} from "lucide-react";
import {
  api,
  Family,
  LlmStatus,
  LlmTestResult,
  LocationSettings,
  Policy,
  PolicyProfile,
  PolicyRule,
  ScreenTimeSettings,
  SharedWebRule,
  TrainingFeedbackStats,
  UsageAppAggregate,
  WebFilteringSettings,
} from "@/lib/api";
import { Breadcrumbs } from "@/components/Breadcrumbs";
import AppCombobox from "@/components/AppCombobox";
import CategoryRiskEditor from "@/components/CategoryRiskEditor";
import ScreenTimeEditor, { defaultScreenTime } from "@/components/ScreenTimeEditor";
import SharedProfileEditorModal from "@/components/SharedProfileEditorModal";
import WebSafetyEditor from "@/components/WebSafetyEditor";
import { getAppDisplayName, isLikelySystemProcess } from "@/lib/apps";
import { formatPlatform } from "@/lib/format";
import {
  defaultWebFiltering,
  formatFriendlyAppTarget,
  formatPlainSafetySummary,
  normalizeDomainHost,
  webCategories,
} from "@/lib/webFilteringPresets";

type PolicyTab = "web" | "screen_time" | "apps" | "risk" | "updates";

const defaultMlSettings: Policy["ml_settings"] = {
  screen_text_analysis_enabled: true,
  scan_mode: "all",
  scan_packages: [],
  scan_interval_seconds: 5,
  max_text_length: 2000,
  pause_on_low_battery: true,
  pause_when_screen_off: true,
  risk_threshold: 0.8,
  category_settings: {},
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

const categoryLabelById = Object.fromEntries(webCategories.map((c) => [c.id, c.label]));

function buildPolicySnapshot(
  rules: PolicyRule[],
  mlSettings: Policy["ml_settings"],
  webFiltering: WebFilteringSettings,
  screenTime: ScreenTimeSettings,
  locationSettings: LocationSettings,
  overrideSharedWebFiltering: boolean
): string {
  return JSON.stringify({
    rules,
    mlSettings,
    webFiltering,
    screenTime,
    locationSettings,
    overrideSharedWebFiltering,
  });
}

export default function PolicyPage() {
  const { deviceId } = useParams() as { deviceId: string };

  const [activeTab, setActiveTab] = useState<PolicyTab>("web");

  useEffect(() => {
    if (typeof window === "undefined") return;
    const rawTab = new URLSearchParams(window.location.search).get("tab");
    if (rawTab === "web" || rawTab === "screen_time" || rawTab === "apps" || rawTab === "risk" || rawTab === "updates") {
      setActiveTab(rawTab);
    }
  }, []);

  function selectTab(nextTab: PolicyTab) {
    setActiveTab(nextTab);
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", nextTab);
      window.history.replaceState({}, "", url.toString());
    }
  }
  const [familyId, setFamilyId] = useState("");
  const [deviceName, setDeviceName] = useState("");
  const [devicePlatform, setDevicePlatform] = useState("");
  const [profiles, setProfiles] = useState<PolicyProfile[]>([]);
  const [policyProfileId, setPolicyProfileId] = useState<string | null>(null);
  const [policyProfile, setPolicyProfile] = useState<PolicyProfile | null>(null);
  const [overrideSharedWebFiltering, setOverrideSharedWebFiltering] = useState(false);

  const [rules, setRules] = useState<PolicyRule[]>([]);
  const [mlSettings, setMlSettings] = useState<Policy["ml_settings"]>(defaultMlSettings);
  const [webFiltering, setWebFiltering] = useState<WebFilteringSettings>(defaultWebFiltering);
  const [screenTime, setScreenTime] = useState<ScreenTimeSettings>(defaultScreenTime);
  const [locationSettings, setLocationSettings] = useState<LocationSettings>({ high_detail_trail: false });
  const [locationRules, setLocationRules] = useState<Record<string, unknown>[]>([]);
  const [pausingInternet, setPausingInternet] = useState(false);
  const [grantingBonusTime, setGrantingBonusTime] = useState(false);
  const [savedSnapshot, setSavedSnapshot] = useState<string | null>(null);

  const [packageName, setPackageName] = useState("");
  const [overrideHost, setOverrideHost] = useState("");
  const [knownApps, setKnownApps] = useState<UsageAppAggregate[]>([]);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [assigningProfile, setAssigningProfile] = useState(false);
  const [error, setError] = useState("");
  const [savedMessage, setSavedMessage] = useState("");

  const [llmStatus, setLlmStatus] = useState<LlmStatus | null>(null);
  const [testingLlm, setTestingLlm] = useState(false);
  const [llmTestResult, setLlmTestResult] = useState<LlmTestResult | null>(null);
  const [feedbackStats, setFeedbackStats] = useState<TrainingFeedbackStats | null>(null);
  const [downloadingFeedback, setDownloadingFeedback] = useState(false);
  const [clearingFeedback, setClearingFeedback] = useState(false);

  const [profileModalState, setProfileModalState] = useState<{
    open: boolean;
    profile: PolicyProfile | null;
    copyFromDevice?: boolean;
  }>({ open: false, profile: null });

  const loadPolicyState = useCallback(async () => {
    const [policy, status] = await Promise.all([
      api.getDevicePolicy(deviceId) as Promise<Policy>,
      api.getLlmStatus().catch(() => null),
    ]);
    const loadedRules = policy.rules || [];
    const loadedMl = {
      ...defaultMlSettings,
      ...(policy.ml_settings || {}),
      ml_model: "keeper_v1" as const,
    };
    const loadedWf = { ...defaultWebFiltering, ...(policy.web_filtering || {}) };
    const loadedSt = { ...defaultScreenTime, ...(policy.screen_time || {}) };
    const loadedLoc = { high_detail_trail: Boolean(policy.location_settings?.high_detail_trail) };
    const loadedOverride = Boolean(policy.override_shared_web_filtering);

    setRules(loadedRules);
    setMlSettings(loadedMl);
    setWebFiltering(loadedWf);
    setScreenTime(loadedSt);
    setLocationSettings(loadedLoc);
    setLocationRules(policy.location_rules || []);
    setPolicyProfileId(policy.policy_profile_id ?? null);
    setPolicyProfile(policy.policy_profile ?? null);
    setOverrideSharedWebFiltering(loadedOverride);
    setLlmStatus(status);
    setSavedSnapshot(buildPolicySnapshot(loadedRules, loadedMl, loadedWf, loadedSt, loadedLoc, loadedOverride));
  }, [deviceId]);

  useEffect(() => {
    async function load() {
      try {
        await loadPolicyState();

        let fId = localStorage.getItem("sproutshield_family_id") || "";
        if (!fId) {
          const families: Family[] = await api.listFamilies();
          if (families.length > 0) {
            fId = families[0].id;
            localStorage.setItem("sproutshield_family_id", fId);
          }
        }
        if (fId) {
          setFamilyId(fId);
          const [family, loadedProfiles, fbStats] = await Promise.all([
            api.getFamily(fId) as Promise<Family>,
            api.listFamilyProfiles(fId).catch(() => [] as PolicyProfile[]),
            api.getTrainingFeedbackStats(fId).catch(() => null),
          ]);
          setProfiles(loadedProfiles);
          setFeedbackStats(fbStats);
          const device = family.devices.find((d) => d.id === deviceId);
          if (device) {
            setDeviceName(device.name);
            setDevicePlatform(device.platform);
          }

          try {
            const usage = await api.getDeviceUsage(deviceId);
            setKnownApps(usage.filter((u) => !isLikelySystemProcess(u.process_name)));
          } catch {
            setKnownApps([]);
          }
        }
      } catch (err: any) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [deviceId, loadPolicyState]);

  const currentSnapshot = useMemo(
    () => buildPolicySnapshot(rules, mlSettings, webFiltering, screenTime, locationSettings, overrideSharedWebFiltering),
    [rules, mlSettings, webFiltering, screenTime, locationSettings, overrideSharedWebFiltering]
  );
  const isDirty = savedSnapshot !== null && currentSnapshot !== savedSnapshot;

  async function handleAssignProfile(nextProfileId: string) {
    setAssigningProfile(true);
    setError("");
    setSavedMessage("");
    try {
      await api.assignDeviceProfile(deviceId, nextProfileId || null);
      await loadPolicyState();
      if (familyId) {
        const refreshedProfiles = await api.listFamilyProfiles(familyId).catch(() => profiles);
        setProfiles(refreshedProfiles);
      }
      setSavedMessage(
        nextProfileId ? "Shared profile updated for this device." : "Switched device to its own custom settings."
      );
    } catch (err: any) {
      setError(err.message || "Failed to update shared profile assignment");
    } finally {
      setAssigningProfile(false);
    }
  }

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

  function addAppBlock(target: string) {
    const trimmed = target.trim();
    if (!trimmed) return;
    if (rules.some((r) => r.type === "app" && r.action === "block" && r.target === trimmed)) return;
    setRules((prev) => [...prev, { type: "app", action: "block", target: trimmed, details: {} }]);
    setPackageName("");
    setSavedMessage("");
  }

  function addDeviceWebRule(host: string, action: "block" | "allow") {
    const normalized = normalizeDomainHost(host);
    if (!normalized) return;
    setRules((prev) => [
      ...prev.filter((r) => !(r.type === "web" && normalizeDomainHost(r.target || "") === normalized)),
      { type: "web", action, target: normalized, details: {} },
    ]);
    setSavedMessage("");
  }

  function removeDeviceWebRule(host: string) {
    const normalized = normalizeDomainHost(host);
    setRules((prev) => prev.filter((r) => !(r.type === "web" && normalizeDomainHost(r.target || "") === normalized)));
    setSavedMessage("");
  }

  function updateWebFiltering(patch: Partial<WebFilteringSettings>) {
    setWebFiltering((prev) => ({ ...prev, ...patch }));
    setSavedMessage("");
  }

  function updateMlSettings(patch: Partial<Policy["ml_settings"]>) {
    setMlSettings((prev) => ({ ...prev, ...patch }));
    setSavedMessage("");
  }

  async function handleQuickPause(paused: boolean, durationMinutes?: number | null) {
    setPausingInternet(true);
    setError("");
    setSavedMessage("");
    try {
      const res = await api.pauseDeviceInternet(deviceId, paused, durationMinutes);
      const nextSt: ScreenTimeSettings = {
        ...screenTime,
        internet_paused: res.internet_paused,
        pause_until: res.pause_until,
      };
      setScreenTime(nextSt);
      // Update savedSnapshot's screenTime pause fields without discarding other unsaved edits
      if (savedSnapshot) {
        try {
          const parsed = JSON.parse(savedSnapshot);
          parsed.screenTime = {
            ...(parsed.screenTime || defaultScreenTime),
            internet_paused: res.internet_paused,
            pause_until: res.pause_until,
          };
          setSavedSnapshot(JSON.stringify(parsed));
        } catch {
          /* ignore */
        }
      }
      setSavedMessage(res.internet_paused ? "Internet paused on this device." : "Internet resumed on this device.");
    } catch (err: any) {
      setError(err.message || "Failed to update internet pause");
    } finally {
      setPausingInternet(false);
    }
  }

  async function handleGrantBonusTime(
    minutes: number,
    scope: "device" | "app" | "schedule" = "device",
    target?: string | null
  ) {
    setGrantingBonusTime(true);
    setError("");
    setSavedMessage("");
    try {
      const res = await api.grantBonusTime(deviceId, minutes, scope, target);
      const nextGrants = [...(screenTime.time_grants || []), res.grant];
      setScreenTime((prev) => ({ ...prev, time_grants: nextGrants }));
      if (savedSnapshot) {
        try {
          const parsed = JSON.parse(savedSnapshot);
          parsed.screenTime = {
            ...(parsed.screenTime || defaultScreenTime),
            time_grants: nextGrants,
          };
          setSavedSnapshot(JSON.stringify(parsed));
        } catch {
          /* ignore */
        }
      }
      setSavedMessage(`Added +${minutes}m bonus time to this device.`);
    } catch (err: any) {
      setError(err.message || "Failed to grant bonus time");
    } finally {
      setGrantingBonusTime(false);
    }
  }

  async function handleRevokeBonusTime(grantId: string) {
    setGrantingBonusTime(true);
    setError("");
    setSavedMessage("");
    try {
      await api.revokeBonusTime(deviceId, grantId);
      const nextGrants = (screenTime.time_grants || []).filter((g) => g.id !== grantId);
      setScreenTime((prev) => ({ ...prev, time_grants: nextGrants }));
      if (savedSnapshot) {
        try {
          const parsed = JSON.parse(savedSnapshot);
          parsed.screenTime = {
            ...(parsed.screenTime || defaultScreenTime),
            time_grants: nextGrants,
          };
          setSavedSnapshot(JSON.stringify(parsed));
        } catch {
          /* ignore */
        }
      }
      setSavedMessage("Revoked bonus time grant.");
    } catch (err: any) {
      setError(err.message || "Failed to revoke bonus time");
    } finally {
      setGrantingBonusTime(false);
    }
  }

  async function savePolicy() {
    setSaving(true);
    setError("");
    setSavedMessage("");
    try {
      const nextMl = { ...mlSettings, ml_model: "keeper_v1" as const };
      await api.updateDevicePolicy(deviceId, {
        version: 1,
        rules,
        app_rules: [],
        web_rules: [],
        time_rules: [],
        location_rules: locationRules,
        ml_settings: nextMl,
        web_filtering: webFiltering,
        screen_time: screenTime,
        location_settings: locationSettings,
        override_shared_web_filtering: overrideSharedWebFiltering,
      });
      setSavedSnapshot(buildPolicySnapshot(rules, nextMl, webFiltering, screenTime, locationSettings, overrideSharedWebFiltering));
      setSavedMessage("Device policy saved.");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  const knownAppEntries = useMemo(
    () =>
      knownApps.map((app) => ({
        ...app,
        label: app.display_name?.trim() || getAppDisplayName(app.process_name),
      })),
    [knownApps]
  );
  const availableKnownApps = knownAppEntries.filter(
    (app) => !rules.some((r) => r.type === "app" && (r.target || "").toLowerCase() === app.process_name.toLowerCase())
  );
  const availableKnownAppOptions = useMemo(
    () =>
      availableKnownApps.map((app) => ({
        value: app.process_name,
        label: app.label,
        subtitle: app.process_name,
      })),
    [availableKnownApps]
  );
  const appRulesList = rules.filter((r) => r.type === "app");
  const deviceWebRules: SharedWebRule[] = useMemo(
    () =>
      rules
        .filter((r) => r.type === "web" && r.target)
        .map((r) => ({
          host: normalizeDomainHost(r.target || ""),
          action: r.action === "allow" ? "allow" : "block",
          details: r.details || {},
        })),
    [rules]
  );

  const sharedHostSet = useMemo(
    () => new Set((policyProfile?.web_rules || []).map((r) => r.host)),
    [policyProfile]
  );
  const overriddenHosts = useMemo(
    () => new Set(deviceWebRules.map((r) => r.host).filter((h) => sharedHostSet.has(h))),
    [deviceWebRules, sharedHostSet]
  );

  const totalWebRulesCount =
    (policyProfile?.web_rules.length || 0) +
    deviceWebRules.filter((r) => !sharedHostSet.has(r.host)).length;

  const showLlmControls = Boolean(llmStatus?.enabled || mlSettings.llm_analysis_enabled);

  const screenTimeCount =
    screenTime.schedules.filter((s) => s.enabled).length +
    screenTime.app_limits.length +
    (screenTime.daily_limit_minutes ? 1 : 0) +
    (screenTime.internet_paused ? 1 : 0);

  const tabs: { id: PolicyTab; label: string; count?: number; icon: React.ReactNode }[] = [
    { id: "web", label: "Web Safety", count: totalWebRulesCount || undefined, icon: <Globe size={15} /> },
    { id: "screen_time", label: "Screen Time", count: screenTimeCount || undefined, icon: <Clock size={15} /> },
    { id: "apps", label: "Apps", count: appRulesList.length || undefined, icon: <Shield size={15} /> },
    { id: "risk", label: "Scam & Risk Shield", icon: <Sparkles size={15} /> },
    { id: "updates", label: "Device Updates", icon: <Settings size={15} /> },
  ];

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  return (
    <div className="container" style={{ paddingBottom: isDirty ? "5.5rem" : "2rem" }}>
      <Breadcrumbs
        crumbs={[
          { label: "Devices", href: "/dashboard/devices" },
          { label: deviceName || deviceId },
          { label: "Policy" },
        ]}
      />

      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
        <div>
          <h1 style={{ margin: 0 }}>Safety Rules for {deviceName || deviceId}</h1>
          <span style={{ color: "var(--muted)", fontSize: "0.9rem" }}>{formatPlatform(devicePlatform)} device</span>
        </div>

        {familyId && (
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
            <label htmlFor="shared-profile-select" style={{ margin: 0, fontSize: "0.85rem", color: "var(--muted)" }}>
              Share these rules with other devices:
            </label>
            <select
              id="shared-profile-select"
              value={policyProfileId || ""}
              disabled={assigningProfile}
              onChange={(e) => handleAssignProfile(e.target.value)}
              style={{ width: "auto", minWidth: 190, padding: "0.4rem 0.65rem", fontSize: "0.88rem" }}
            >
              <option value="">Just this device</option>
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.device_count} {p.device_count === 1 ? "device" : "devices"})
                </option>
              ))}
            </select>

            {policyProfile && (
              <button
                type="button"
                className="secondary"
                onClick={() => setProfileModalState({ open: true, profile: policyProfile })}
                style={{ padding: "0.4rem 0.7rem", fontSize: "0.84rem" }}
              >
                <Edit2 size={14} />
                Edit {policyProfile.name}
              </button>
            )}

            <button
              type="button"
              className="secondary"
              onClick={() =>
                setProfileModalState({
                  open: true,
                  profile: null,
                  copyFromDevice: !policyProfile,
                })
              }
              style={{ padding: "0.4rem 0.7rem", fontSize: "0.84rem" }}
              title="Create a reusable web safety profile to share across devices"
            >
              <Plus size={14} />
              New profile
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="error" style={{ marginTop: "1rem" }}>
          {error}
        </div>
      )}
      {savedMessage && (
        <div className="success" style={{ marginTop: "1rem" }}>
          {savedMessage}
        </div>
      )}

      {/* Clean Tab Navigation */}
      <div
        role="tablist"
        aria-label="Policy sections"
        style={{
          display: "flex",
          gap: "0.45rem",
          flexWrap: "wrap",
          marginTop: "1rem",
          marginBottom: "1rem",
          paddingBottom: "0.65rem",
          borderBottom: "1px solid var(--border)",
        }}
      >
        {tabs.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              className={active ? "" : "secondary"}
              onClick={() => selectTab(tab.id)}
              style={{ padding: "0.45rem 0.85rem", fontSize: "0.88rem" }}
            >
              {tab.icon}
              <span>{tab.label}</span>
              {tab.count !== undefined && (
                <span
                  style={{
                    fontSize: "0.75rem",
                    padding: "0.05rem 0.45rem",
                    borderRadius: "999px",
                    background: active ? "rgba(255,255,255,0.22)" : "var(--bg)",
                    color: active ? "white" : "var(--muted)",
                  }}
                >
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* TAB 1: WEB SAFETY */}
      {activeTab === "web" && (
        <div className="card">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
            <h2 style={{ margin: 0 }}>Website &amp; Search Protection</h2>
            {policyProfile ? (
              <span className="badge badge-green">
                Using {policyProfile.name}
                {overrideSharedWebFiltering ? " (Customized)" : ""}
              </span>
            ) : (
              <span className={`badge ${webFiltering.enabled ? "badge-green" : "badge-amber"}`}>
                {formatPlainSafetySummary(webFiltering)}
              </span>
            )}
          </div>
          <p style={{ color: "var(--muted)", fontSize: "0.88rem", marginTop: "0.35rem", marginBottom: "1rem" }}>
            Blocks unsafe websites and keeps searches safe automatically — both on home Wi-Fi and away from home.
          </p>

          {policyProfile && (
            <div
              style={{
                border: "1px solid var(--border)",
                borderRadius: "0.5rem",
                padding: "0.85rem 1rem",
                background: "var(--bg)",
                marginBottom: "1rem",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                <div>
                  <strong>Following &ldquo;{policyProfile.name}&rdquo; rules</strong>
                  <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginTop: "0.15rem" }}>
                    {formatPlainSafetySummary(policyProfile.web_filtering)}
                  </div>
                </div>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setProfileModalState({ open: true, profile: policyProfile })}
                  style={{ padding: "0.35rem 0.7rem", fontSize: "0.83rem" }}
                >
                  <Edit2 size={14} />
                  Edit shared rules
                </button>
              </div>

              {policyProfile.web_filtering.blocked_categories.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem", marginTop: "0.65rem" }}>
                  {policyProfile.web_filtering.blocked_categories.map((cat) => (
                    <span key={cat} className="badge badge-amber">
                      {categoryLabelById[cat] || cat}
                    </span>
                  ))}
                </div>
              )}

              {policyProfile.web_rules.length > 0 && (
                <div style={{ marginTop: "0.65rem", fontSize: "0.84rem" }}>
                  <span style={{ color: "var(--muted)", marginRight: "0.4rem" }}>Shared site rules:</span>
                  {policyProfile.web_rules.map((r) => (
                    <span
                      key={r.host}
                      className={`badge ${r.action === "allow" ? "badge-green" : "badge-red"}`}
                      style={{ marginRight: "0.35rem", marginBottom: "0.25rem", display: "inline-block" }}
                    >
                      {r.action}: {r.host}
                    </span>
                  ))}
                </div>
              )}

              <label
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "0.5rem",
                  marginTop: "0.8rem",
                  paddingTop: "0.7rem",
                  borderTop: "1px solid var(--border)",
                  cursor: "pointer",
                  fontSize: "0.88rem",
                }}
              >
                <input
                  type="checkbox"
                  checked={overrideSharedWebFiltering}
                  onChange={(e) => {
                    const next = e.target.checked;
                    if (next && !overrideSharedWebFiltering && policyProfile) {
                      setWebFiltering({ ...policyProfile.web_filtering });
                    } else if (!next && policyProfile) {
                      setWebFiltering({ ...policyProfile.web_filtering });
                    }
                    setOverrideSharedWebFiltering(next);
                    setSavedMessage("");
                  }}
                  style={{ width: "auto" }}
                />
                <span>Customize web filtering settings for this device only</span>
              </label>
            </div>
          )}

          {policyProfile && !overrideSharedWebFiltering ? (
            <div>
              <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.45rem" }}>
                Exceptions for {deviceName || "this device"} only
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!overrideHost.trim()) return;
                  addDeviceWebRule(overrideHost, "block");
                  setOverrideHost("");
                }}
                style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}
              >
                <input
                  type="text"
                  placeholder="Block or allow a website just for this device (e.g. youtube.com)"
                  value={overrideHost}
                  onChange={(e) => setOverrideHost(e.target.value)}
                  style={{ flex: 1, minWidth: 220 }}
                />
                <button type="submit">
                  <Globe size={16} />
                  Block site
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => {
                    if (!overrideHost.trim()) return;
                    addDeviceWebRule(overrideHost, "allow");
                    setOverrideHost("");
                  }}
                >
                  Always allow
                </button>
              </form>

              {deviceWebRules.length === 0 ? (
                <p style={{ color: "var(--muted)", fontSize: "0.86rem", marginBottom: 0 }}>
                  No exceptions added. This device follows {policyProfile.name} automatically.
                </p>
              ) : (
                <ul className="list">
                  {deviceWebRules.map((rule) => (
                    <li key={rule.host}>
                      <span>
                        <span className={`badge ${rule.action === "allow" ? "badge-green" : "badge-red"}`}>
                          {rule.action}
                        </span>{" "}
                        {rule.host}
                        {overriddenHosts.has(rule.host) && (
                          <span style={{ color: "var(--muted)", fontSize: "0.8rem", marginLeft: "0.4rem" }}>
                            (overrides {policyProfile.name})
                          </span>
                        )}
                      </span>
                      <button
                        type="button"
                        onClick={() => removeDeviceWebRule(rule.host)}
                        className="danger"
                        style={{ padding: "0.3rem 0.6rem", fontSize: "0.82rem" }}
                      >
                        <X size={14} />
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            <WebSafetyEditor
              webFiltering={webFiltering}
              webRules={deviceWebRules}
              onChangeWebFiltering={updateWebFiltering}
              onAddWebRule={addDeviceWebRule}
              onRemoveWebRule={removeDeviceWebRule}
              rulesHeading={
                policyProfile
                  ? `Exceptions for ${deviceName || "this device"} (merged with ${policyProfile.name})`
                  : "Blocked & allowed websites"
              }
              overriddenHosts={overriddenHosts}
            />
          )}
        </div>
      )}

      {/* TAB 2: SCREEN TIME & SCHEDULES */}
      {activeTab === "screen_time" && (
        <ScreenTimeEditor
          deviceName={deviceName}
          screenTime={screenTime}
          recentApps={knownApps.map((a) => a.process_name)}
          pausingInternet={pausingInternet}
          onQuickPause={handleQuickPause}
          onGrantBonusTime={handleGrantBonusTime}
          onRevokeBonusTime={handleRevokeBonusTime}
          grantingBonusTime={grantingBonusTime}
          onChange={(next) => {
            setScreenTime(next);
            setSavedMessage("");
          }}
        />
      )}

      {/* TAB 3: APPS */}
      {activeTab === "apps" && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>App blocking</h2>
          <p style={{ color: "var(--muted)", fontSize: "0.88rem", marginTop: "0.25rem", marginBottom: "0.85rem" }}>
            Stop specific apps or games from opening on {deviceName || "this device"}.
          </p>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              addAppBlock(packageName);
            }}
            style={{ display: "flex", gap: "0.5rem", marginBottom: "0.55rem", flexWrap: "wrap", alignItems: "center" }}
          >
            <AppCombobox
              value={packageName}
              onChange={setPackageName}
              onSelectOption={(opt) => addAppBlock(opt.value)}
              options={availableKnownAppOptions}
              actionLabel="Block"
              placeholder="Pick a recent app or type e.g. Discord, Roblox"
              style={{ minWidth: 220 }}
            />
            <button type="submit">
              <Shield size={16} />
              Block app
            </button>
          </form>

          <p style={{ color: "var(--muted)", fontSize: "0.78rem", marginTop: 0, marginBottom: "0.9rem" }}>
            {knownApps.length > 0
              ? "Tip: Pick from apps seen in this device's usage activity, or type any package/executable name and press Block app."
              : "Tip: Apps will appear here automatically once used on this device, or type any package/executable name and press Block app."}
          </p>

          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", marginBottom: "1rem", alignItems: "center" }}>
            <span style={{ color: "var(--muted)", fontSize: "0.84rem" }}>Quick block:</span>
            {appPresets.map((preset) => (
              <button
                key={preset.target}
                type="button"
                className="secondary"
                style={{ padding: "0.25rem 0.55rem", fontSize: "0.8rem" }}
                onClick={() => addAppBlock(preset.target)}
                disabled={rules.some((r) => r.target === preset.target)}
              >
                {preset.label}
              </button>
            ))}
          </div>

          {appRulesList.length === 0 ? (
            <p style={{ color: "var(--muted)", marginBottom: 0 }}>No apps blocked on this device yet.</p>
          ) : (
            <ul className="list">
              {appRulesList.map((rule, idx) => {
                const knownApp = knownAppEntries.find(
                  (a) => a.process_name.toLowerCase() === (rule.target || "").toLowerCase()
                );
                const display = knownApp
                  ? {
                      label: knownApp.label,
                      technical:
                        knownApp.process_name.toLowerCase() !== knownApp.label.toLowerCase()
                          ? knownApp.process_name
                          : undefined,
                    }
                  : formatFriendlyAppTarget(rule.target);
                return (
                  <li key={`app-${rule.target}-${idx}`}>
                    <span>
                      <span className="badge badge-red">{rule.action}</span>{" "}
                      <strong>{display.label}</strong>
                      {display.technical && (
                        <span style={{ color: "var(--muted)", fontSize: "0.8rem", marginLeft: "0.35rem" }}>
                          ({display.technical})
                        </span>
                      )}
                    </span>
                    <button
                      type="button"
                      onClick={() => setRules((prev) => prev.filter((r) => r !== rule))}
                      className="danger"
                      style={{ padding: "0.3rem 0.6rem", fontSize: "0.82rem" }}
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
      )}

      {/* TAB 3: SCAM & RISK SHIELD */}
      {activeTab === "risk" && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Scam &amp; Risk Shield</h2>
          <p style={{ color: "var(--muted)", fontSize: "0.88rem", marginTop: "0.25rem", marginBottom: "1rem" }}>
            Watches for suspicious scams or risky messages privately on-device without saving screenshots or raw text.
          </p>

          <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.85rem", cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={mlSettings.screen_text_analysis_enabled}
              onChange={(e) => updateMlSettings({ screen_text_analysis_enabled: e.target.checked })}
              style={{ width: "auto" }}
            />
            <span>
              <strong>Enable on-device safety scanning</strong>
            </span>
          </label>

          <div style={{ opacity: mlSettings.screen_text_analysis_enabled ? 1 : 0.55, display: "grid", gap: "0.85rem" }}>
            <div>
              <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={Boolean(mlSettings.show_scam_warning_banner)}
                  onChange={(e) => updateMlSettings({ show_scam_warning_banner: e.target.checked })}
                  style={{ width: "auto" }}
                />
                <span>
                  <strong>Show Scam Shield popup warning</strong> when a likely scam appears on screen
                </span>
              </label>
              <p style={{ color: "var(--muted)", fontSize: "0.82rem", margin: "0.2rem 0 0 1.5rem" }}>
                Recommended for older family members — gives calm advice before they send money or share access.
              </p>
            </div>

            {showLlmControls && (
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer", margin: 0 }}>
                    <input
                      type="checkbox"
                      checked={Boolean(mlSettings.llm_analysis_enabled)}
                      onChange={(e) => updateMlSettings({ llm_analysis_enabled: e.target.checked })}
                      style={{ width: "auto" }}
                    />
                    <span>
                      <strong>Extra AI second-opinion check</strong> (reduces false alarms)
                    </span>
                  </label>
                  {llmStatus?.enabled && (
                    <span className="badge badge-green">AI active: {llmStatus.model || "configured"}</span>
                  )}
                </div>
                <p style={{ color: "var(--muted)", fontSize: "0.82rem", margin: "0.2rem 0 0 1.5rem" }}>
                  Double-checks borderline alerts with AI to reduce false alarms. Raw messages are never stored.
                </p>
              </div>
            )}

            <details
              style={{
                border: "1px solid var(--border)",
                borderRadius: "0.5rem",
                padding: "0.65rem 0.85rem",
                background: "var(--bg)",
              }}
            >
              <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.88rem" }}>
                {showLlmControls ? "Sensitivity, Battery & AI Settings" : "Sensitivity & Battery Settings"}{" "}
                <span style={{ fontWeight: 400, color: "var(--muted)", marginLeft: "0.35rem" }}>
                  (Sensitivity {Math.round(mlSettings.risk_threshold * 100)}% ·{" "}
                  {mlSettings.scan_mode === "selected" ? "Selected apps" : "All apps"})
                </span>
              </summary>

              <div style={{ marginTop: "0.85rem", display: "grid", gap: "0.85rem" }}>
                <div>
                  <label htmlFor="risk-threshold">
                    Alert sensitivity: <strong>{Math.round(mlSettings.risk_threshold * 100)}%</strong>
                  </label>
                  <div style={{ display: "flex", alignItems: "center", gap: "1rem", marginTop: "0.3rem" }}>
                    <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>More warnings</span>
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
                    <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>Fewer false alarms</span>
                  </div>
                </div>

                <div style={{ display: "grid", gap: "0.75rem", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
                  <div>
                    <label htmlFor="scan-mode">Apps to watch</label>
                    <select
                      id="scan-mode"
                      value={mlSettings.scan_mode}
                      onChange={(e) => updateMlSettings({ scan_mode: e.target.value })}
                    >
                      <option value="all">All apps (recommended)</option>
                      <option value="selected">Selected apps only</option>
                    </select>
                  </div>
                  {mlSettings.scan_mode === "selected" && (
                    <div>
                      <label htmlFor="scan-packages">Apps to watch (comma-separated)</label>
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

                <div style={{ display: "flex", gap: "1.5rem", flexWrap: "wrap" }}>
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

                {llmStatus?.enabled && (
                  <div style={{ paddingTop: "0.75rem", borderTop: "1px solid var(--border)" }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                      <strong>AI verification tuning</strong>
                      <button
                        type="button"
                        className="secondary"
                        onClick={handleTestLlm}
                        disabled={testingLlm}
                        style={{ padding: "0.3rem 0.65rem", fontSize: "0.83rem" }}
                      >
                        {testingLlm ? "Testing…" : "Test AI connection"}
                      </button>
                    </div>

                    {llmTestResult && (
                      <div
                        className={llmTestResult.ok ? "success" : "error"}
                        style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginTop: "0.6rem", fontSize: "0.88rem" }}
                      >
                        {llmTestResult.ok ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
                        <span>
                          {llmTestResult.ok
                            ? `AI responded (${llmTestResult.model || "configured model"} in ${llmTestResult.latency_ms}ms).`
                            : `AI check failed: ${llmTestResult.error || "Unknown error"}`}
                        </span>
                      </div>
                    )}

                    <div style={{ marginTop: "0.75rem", display: "grid", gap: "0.75rem" }}>
                      <div>
                        <label htmlFor="llm-pre-threshold">
                          Double-check sensitivity: <strong>{Math.round((mlSettings.llm_pre_threshold ?? 0.5) * 100)}%</strong>
                        </label>
                        <input
                          id="llm-pre-threshold"
                          type="range"
                          min={0.2}
                          max={0.95}
                          step={0.05}
                          value={mlSettings.llm_pre_threshold ?? 0.5}
                          onChange={(e) => updateMlSettings({ llm_pre_threshold: parseFloat(e.target.value) })}
                        />
                      </div>

                      <div style={{ display: "flex", gap: "1.5rem", flexWrap: "wrap", alignItems: "center" }}>
                        <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                          <input
                            type="checkbox"
                            checked={mlSettings.llm_suppress_false_positives ?? true}
                            onChange={(e) => updateMlSettings({ llm_suppress_false_positives: e.target.checked })}
                            style={{ width: "auto" }}
                          />
                          <span>Hide harmless alerts confirmed benign by AI</span>
                        </label>

                        <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                          <span>Wait between checks (sec):</span>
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

                      {llmStatus?.training_feedback_logging_enabled && (
                        <div
                          style={{
                            padding: "0.65rem 0.85rem",
                            borderRadius: "0.45rem",
                            border: "1px solid var(--border)",
                            background: "var(--card-bg, transparent)",
                            display: "grid",
                            gap: "0.5rem",
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                            <strong style={{ fontSize: "0.86rem" }}>Server training dataset</strong>
                            <span className="badge badge-green">Logging on</span>
                          </div>
                          <p style={{ color: "var(--muted)", fontSize: "0.81rem", margin: 0 }}>
                            {feedbackStats && feedbackStats.total_entries > 0
                              ? `${feedbackStats.total_entries} logged (${feedbackStats.false_positives} false_positive · ${feedbackStats.true_positives} true_positive · ${feedbackStats.wrong_category} wrong_category${
                                  typeof feedbackStats.anonymized_entries === "number"
                                    ? ` · ${feedbackStats.anonymized_entries} anonymized`
                                    : ""
                                })`
                              : "No AI triage examples logged yet."}
                          </p>
                          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                            <button
                              type="button"
                              className="secondary"
                              disabled={!feedbackStats || feedbackStats.total_entries === 0 || downloadingFeedback}
                              onClick={async () => {
                                setDownloadingFeedback(true);
                                try {
                                  await api.downloadTrainingFeedbackJsonl(familyId || undefined, false);
                                } catch (err: any) {
                                  setError(err.message);
                                } finally {
                                  setDownloadingFeedback(false);
                                }
                              }}
                              style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }}
                            >
                              {downloadingFeedback ? "Downloading…" : "Download feedback.jsonl"}
                            </button>
                            <button
                              type="button"
                              className="secondary"
                              disabled={
                                !feedbackStats ||
                                (feedbackStats.anonymized_entries ?? 0) === 0 ||
                                downloadingFeedback
                              }
                              onClick={async () => {
                                setDownloadingFeedback(true);
                                try {
                                  await api.downloadTrainingFeedbackJsonl(familyId || undefined, true);
                                } catch (err: any) {
                                  setError(err.message);
                                } finally {
                                  setDownloadingFeedback(false);
                                }
                              }}
                              style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }}
                            >
                              {downloadingFeedback ? "Downloading…" : "Download anonymized JSONL"}
                            </button>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() =>
                                api
                                  .getTrainingFeedbackStats(familyId || undefined)
                                  .then(setFeedbackStats)
                                  .catch(() => null)
                              }
                              style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }}
                            >
                              Refresh
                            </button>
                            <button
                              type="button"
                              className="secondary"
                              disabled={!feedbackStats || feedbackStats.total_entries === 0 || clearingFeedback}
                              onClick={async () => {
                                if (!window.confirm("Clear all logged server training examples for this family?")) return;
                                setClearingFeedback(true);
                                try {
                                  await api.clearTrainingFeedback(familyId || undefined);
                                  const nextStats = await api.getTrainingFeedbackStats(familyId || undefined);
                                  setFeedbackStats(nextStats);
                                } catch (err: any) {
                                  setError(err.message);
                                } finally {
                                  setClearingFeedback(false);
                                }
                              }}
                              style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }}
                            >
                              Clear
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </details>

            <CategoryRiskEditor
              categorySettings={mlSettings.category_settings || {}}
              defaultThreshold={mlSettings.risk_threshold}
              onChange={(next) => updateMlSettings({ category_settings: next })}
            />
          </div>
        </div>
      )}

      {/* TAB 4: DEVICE UPDATES */}
      {activeTab === "updates" && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Device Updates</h2>
          <div style={{ maxWidth: 420 }}>
            <label htmlFor="auto-update-mode">App auto-updates</label>
            <select
              id="auto-update-mode"
              value={mlSettings.auto_update_mode ?? "all"}
              onChange={(e) =>
                updateMlSettings({
                  auto_update_mode: e.target.value as "all" | "required_only" | "off",
                })
              }
            >
              <option value="all">All updates (recommended — automatic on Windows)</option>
              <option value="required_only">Important security updates only</option>
              <option value="off">Off (manual updates only)</option>
            </select>
            <p style={{ color: "var(--muted)", fontSize: "0.84rem", marginTop: "0.45rem", marginBottom: 0 }}>
              Windows installs verified updates automatically in the background. Android shows a 1-tap update prompt in
              Parent Settings.
            </p>
          </div>

          {devicePlatform.toLowerCase() !== "windows" && (
            <div style={{ marginTop: "1.5rem", paddingTop: "1.25rem", borderTop: "1px solid var(--border)", maxWidth: 520 }}>
              <h3 style={{ marginTop: 0, marginBottom: "0.4rem", fontSize: "1.02rem" }}>Location Tracking</h3>
              <label style={{ display: "flex", alignItems: "flex-start", gap: "0.6rem", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={locationSettings.high_detail_trail}
                  onChange={(e) => {
                    setLocationSettings({ high_detail_trail: e.target.checked });
                    setSavedMessage("");
                  }}
                  style={{ width: "auto", marginTop: "0.2rem" }}
                />
                <div>
                  <div style={{ fontWeight: 600 }}>High-detail location trail</div>
                  <div style={{ color: "var(--muted)", fontSize: "0.84rem", marginTop: "0.15rem" }}>
                    Records finer route breadcrumbs (every ~15m / 2 min while moving) instead of the default
                    battery-friendly cadence. Uses slightly more battery during trips.
                  </div>
                </div>
              </label>
            </div>
          )}
        </div>
      )}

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
            boxShadow: "0 4px 12px rgba(0,0,0,0.12)",
            zIndex: 20,
          }}
        >
          <span style={{ fontWeight: 500 }}>You have unsaved changes.</span>
          <button onClick={savePolicy} disabled={saving}>
            <Save size={16} />
            {saving ? "Saving…" : "Save changes"}
          </button>
        </div>
      )}

      {profileModalState.open && familyId && (
        <SharedProfileEditorModal
          familyId={familyId}
          profile={profileModalState.profile}
          copyFromDeviceId={profileModalState.copyFromDevice ? deviceId : null}
          initialName={profileModalState.copyFromDevice ? `${deviceName || "Shared"} Web Profile` : ""}
          initialWebFiltering={profileModalState.copyFromDevice ? webFiltering : undefined}
          initialWebRules={profileModalState.copyFromDevice ? deviceWebRules : undefined}
          onClose={() => setProfileModalState({ open: false, profile: null })}
          onSaved={async () => {
            setProfileModalState({ open: false, profile: null });
            await loadPolicyState();
            const refreshedProfiles = await api.listFamilyProfiles(familyId).catch(() => profiles);
            setProfiles(refreshedProfiles);
            setSavedMessage("Shared profile saved and synced to linked devices.");
          }}
        />
      )}
    </div>
  );
}
