"use client";

import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, Check, Laptop, Shield, Smartphone, Sparkles } from "lucide-react";
import { api, Family, Policy, PolicyProfile, PolicyRule, WebFilteringSettings } from "@/lib/api";
import PairingInstructionsCard from "@/components/PairingInstructionsCard";
import { defaultWebFiltering } from "@/lib/webFilteringPresets";

type PersonaRole = "child" | "teen" | "elder";

interface SetupWizardModalProps {
  family: Family;
  profiles: PolicyProfile[];
  onClose: () => void;
  onComplete: () => Promise<void> | void;
}

const PERSONA_CARDS: {
  role: PersonaRole;
  title: string;
  subtitle: string;
  profileKeyword: string;
  defaultDeviceSuffix: { android: string; windows: string };
}[] = [
  {
    role: "child",
    title: "Young Child",
    subtitle: "Kid-safe searches, blocks adult, gambling, social media & AI chats.",
    profileKeyword: "kids",
    defaultDeviceSuffix: { android: "Tablet", windows: "PC" },
  },
  {
    role: "teen",
    title: "Teen",
    subtitle: "Safe search and blocks adult & gambling sites without blocking everything.",
    profileKeyword: "teen",
    defaultDeviceSuffix: { android: "Phone", windows: "Laptop" },
  },
  {
    role: "elder",
    title: "Older Adult",
    subtitle: "Blocks scam websites & shows helpful warnings for suspicious messages.",
    profileKeyword: "elder",
    defaultDeviceSuffix: { android: "Phone", windows: "Laptop" },
  },
];

const QUICK_APPS = [
  { label: "TikTok", target: "tiktok" },
  { label: "Roblox", target: "roblox" },
  { label: "YouTube", target: "youtube" },
  { label: "Discord", target: "discord" },
  { label: "Instagram", target: "instagram" },
  { label: "Snapchat", target: "snapchat" },
];

export default function SetupWizardModal({
  family,
  profiles,
  onClose,
  onComplete,
}: SetupWizardModalProps) {
  const protectedMembers = family.members.filter((m) => m.role !== "parent");
  const [step, setStep] = useState<1 | 2 | 3>(1);

  // Step 1: Who is it for?
  const [personMode, setPersonMode] = useState<"existing" | "new">(
    protectedMembers.length > 0 ? "existing" : "new"
  );
  const [selectedUserId, setSelectedUserId] = useState<string>(
    protectedMembers[0]?.user_id || ""
  );
  const [newPersonName, setNewPersonName] = useState("");
  const [persona, setPersona] = useState<PersonaRole>(
    (protectedMembers[0]?.role as PersonaRole) || "child"
  );

  // Step 2: Plain-English safety choices
  const [blockUnsafeAdult, setBlockUnsafeAdult] = useState(true);
  const [safeSearchAndYoutube, setSafeSearchAndYoutube] = useState(true);
  const [strictYoutube, setStrictYoutube] = useState(false);
  const [scamWarningBanner, setScamWarningBanner] = useState(false);
  const [blockedApps, setBlockedApps] = useState<string[]>([]);
  const [shareWithGroup, setShareWithGroup] = useState(true);

  // Step 3: Device & pairing
  const [platform, setPlatform] = useState<"android" | "windows">("android");
  const [deviceName, setDeviceName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [generatedCode, setGeneratedCode] = useState("");

  function findProfileForPersona(role: PersonaRole, list: PolicyProfile[]): PolicyProfile | undefined {
    const keyword = PERSONA_CARDS.find((c) => c.role === role)?.profileKeyword || "kids";
    return list.find((p) => p.name.toLowerCase().includes(keyword)) || list[0];
  }

  function applyPersonaDefaults(role: PersonaRole) {
    setPersona(role);
    if (role === "elder") {
      setBlockUnsafeAdult(true);
      setSafeSearchAndYoutube(false);
      setStrictYoutube(false);
      setScamWarningBanner(true);
      setBlockedApps([]);
    } else if (role === "teen") {
      setBlockUnsafeAdult(true);
      setSafeSearchAndYoutube(true);
      setStrictYoutube(false);
      setScamWarningBanner(false);
      setBlockedApps([]);
    } else {
      setBlockUnsafeAdult(true);
      setSafeSearchAndYoutube(true);
      setStrictYoutube(false);
      setScamWarningBanner(false);
      setBlockedApps([]);
    }
  }

  useEffect(() => {
    if (personMode === "existing" && selectedUserId) {
      const m = protectedMembers.find((p) => p.user_id === selectedUserId);
      if (m && (m.role === "child" || m.role === "teen" || m.role === "elder")) {
        applyPersonaDefaults(m.role);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [personMode, selectedUserId]);

  const activePersonName =
    personMode === "existing"
      ? protectedMembers.find((m) => m.user_id === selectedUserId)?.name || "Family Member"
      : newPersonName.trim() || "Family Member";

  function goToStep(next: 1 | 2 | 3) {
    setError("");
    if (next === 2 && personMode === "new" && !newPersonName.trim()) {
      setError("Please enter their name or choose an existing family member.");
      return;
    }
    if (next === 3 && !deviceName.trim()) {
      const card = PERSONA_CARDS.find((c) => c.role === persona) || PERSONA_CARDS[0];
      const suffix = card.defaultDeviceSuffix[platform];
      setDeviceName(`${activePersonName}'s ${suffix}`);
    }
    setStep(next);
  }

  function toggleQuickApp(target: string) {
    setBlockedApps((prev) =>
      prev.includes(target) ? prev.filter((a) => a !== target) : [...prev, target]
    );
  }

  async function finishWizard(e: React.FormEvent) {
    e.preventDefault();
    if (!deviceName.trim()) {
      setError("Please enter a device name.");
      return;
    }
    setSubmitting(true);
    setError("");

    try {
      // 1. Ensure protected family member exists
      let targetChildUserId = personMode === "existing" ? selectedUserId : "";
      if (personMode === "new") {
        const createdMember = await api.addChild(family.id, newPersonName.trim(), persona);
        targetChildUserId = createdMember.user_id;
      }

      // 2. Ensure shared profile list is loaded & find matching profile
      const activeProfiles =
        profiles.length > 0 ? profiles : await api.listFamilyProfiles(family.id).catch(() => []);
      const matchingProfile = findProfileForPersona(persona, activeProfiles);

      const desiredCategories = !blockUnsafeAdult
        ? []
        : persona === "elder"
        ? ["malware_phishing"]
        : persona === "child"
        ? ["adult", "malware_phishing", "gambling", "social_media", "ai_companions"]
        : ["adult", "malware_phishing", "gambling"];

      const desiredWebFiltering: WebFilteringSettings = {
        ...defaultWebFiltering,
        enabled: true,
        dns_profile: !blockUnsafeAdult ? "clean" : persona === "elder" ? "malware" : "family",
        blocked_categories: desiredCategories,
        safesearch_enabled: safeSearchAndYoutube,
        youtube_restricted_mode: safeSearchAndYoutube ? (strictYoutube ? "strict" : "moderate") : "off",
        block_doh_bypass: true,
        friendly_block_alerts: true,
      };

      if (shareWithGroup && matchingProfile) {
        await api.updateFamilyProfile(family.id, matchingProfile.id, {
          web_filtering: desiredWebFiltering,
        });
      }

      // 3. Create pairing code linked to member & (optionally) shared profile
      const pairRes = await api.generatePairingCode({
        family_id: family.id,
        name: deviceName.trim(),
        platform,
        child_user_id: targetChildUserId || null,
        policy_profile_id: shareWithGroup && matchingProfile ? matchingProfile.id : null,
      });

      // 4. Locate created device to apply app blocks, scam warning banner, or custom web settings
      const refreshedFamily = (await api.getFamily(family.id)) as Family;
      const createdDevice = [...refreshedFamily.devices]
        .reverse()
        .find((d) => d.name === deviceName.trim() && !d.is_paired);

      if (createdDevice) {
        const currentPolicy = (await api.getDevicePolicy(createdDevice.id)) as Policy;
        const appRules: PolicyRule[] = blockedApps.map((target) => ({
          type: "app",
          action: "block",
          target,
          details: {},
        }));
        await api.updateDevicePolicy(createdDevice.id, {
          ...currentPolicy,
          rules: [...(currentPolicy.rules || []), ...appRules],
          ml_settings: {
            ...currentPolicy.ml_settings,
            show_scam_warning_banner: scamWarningBanner,
          },
          web_filtering: desiredWebFiltering,
          override_shared_web_filtering: !shareWithGroup,
        });
      }

      setGeneratedCode(pairRes.pairing_code);
      await onComplete();
    } catch (err: any) {
      setError(err.message || "Could not complete guided setup");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        backgroundColor: "rgba(15, 23, 42, 0.45)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "1rem",
        zIndex: 60,
        overflowY: "auto",
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) onClose();
      }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="wizard-title"
    >
      <div className="card" style={{ width: "100%", maxWidth: 620, maxHeight: "90vh", overflowY: "auto" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem" }}>
          <div>
            <span className="badge badge-green" style={{ marginBottom: "0.3rem" }}>
              Step {step} of 3
            </span>
            <h2 id="wizard-title" style={{ margin: 0 }}>
              {step === 1 && "Who is this device for?"}
              {step === 2 && `Choose safety rules for ${activePersonName}`}
              {step === 3 && (generatedCode ? "Connect their device" : `Name & connect ${activePersonName}'s device`)}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            aria-label="Close"
            style={{ background: "transparent", color: "var(--text)", padding: "0.25rem 0.5rem" }}
          >
            ✕
          </button>
        </div>

        {error && (
          <div className="error" style={{ marginBottom: "0.85rem" }}>
            {error}
          </div>
        )}

        {/* STEP 1 */}
        {step === 1 && (
          <div>
            {protectedMembers.length > 0 && (
              <div style={{ marginBottom: "1rem" }}>
                <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.65rem" }}>
                  <button
                    type="button"
                    className={personMode === "existing" ? "" : "secondary"}
                    onClick={() => setPersonMode("existing")}
                    style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
                  >
                    Existing family member
                  </button>
                  <button
                    type="button"
                    className={personMode === "new" ? "" : "secondary"}
                    onClick={() => setPersonMode("new")}
                    style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
                  >
                    Add new person
                  </button>
                </div>

                {personMode === "existing" && (
                  <div className="form-group">
                    <label htmlFor="wiz-member">Select person</label>
                    <select
                      id="wiz-member"
                      value={selectedUserId}
                      onChange={(e) => setSelectedUserId(e.target.value)}
                    >
                      {protectedMembers.map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {m.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>
            )}

            {personMode === "new" && (
              <div className="form-group">
                <label htmlFor="wiz-new-name">Their first name</label>
                <input
                  id="wiz-new-name"
                  type="text"
                  placeholder="e.g. Leo, Mia, or Gran"
                  value={newPersonName}
                  onChange={(e) => setNewPersonName(e.target.value)}
                />
              </div>
            )}

            <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.5rem" }}>
              Pick the best protection level:
            </div>
            <div style={{ display: "grid", gap: "0.6rem" }}>
              {PERSONA_CARDS.map((card) => {
                const selected = persona === card.role;
                return (
                  <button
                    key={card.role}
                    type="button"
                    className="secondary"
                    onClick={() => applyPersonaDefaults(card.role)}
                    style={{
                      justifyContent: "flex-start",
                      textAlign: "left",
                      padding: "0.8rem 1rem",
                      borderColor: selected ? "var(--primary)" : "var(--border)",
                      borderWidth: selected ? 2 : 1,
                      background: selected ? "#f0fdfa" : "white",
                    }}
                  >
                    <div>
                      <div style={{ fontWeight: 700, color: "var(--text)" }}>
                        {selected ? "✓ " : ""}
                        {card.title}
                      </div>
                      <div style={{ fontSize: "0.83rem", color: "var(--muted)", fontWeight: 400, marginTop: "0.15rem" }}>
                        {card.subtitle}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>

            <div
              style={{
                display: "flex",
                justifyContent: "flex-end",
                gap: "0.6rem",
                marginTop: "1.25rem",
                paddingTop: "0.85rem",
                borderTop: "1px solid var(--border)",
              }}
            >
              <button type="button" className="secondary" onClick={onClose}>
                Cancel
              </button>
              <button type="button" onClick={() => goToStep(2)}>
                Next: Safety choices
                <ArrowRight size={16} />
              </button>
            </div>
          </div>
        )}

        {/* STEP 2 */}
        {step === 2 && (
          <div>
            <div style={{ display: "grid", gap: "0.75rem", marginBottom: "1rem" }}>
              <label
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "0.6rem",
                  padding: "0.75rem",
                  border: "1px solid var(--border)",
                  borderRadius: "0.5rem",
                  cursor: "pointer",
                  margin: 0,
                }}
              >
                <input
                  type="checkbox"
                  checked={blockUnsafeAdult}
                  onChange={(e) => setBlockUnsafeAdult(e.target.checked)}
                  style={{ width: "auto", marginTop: "0.2rem" }}
                />
                <span>
                  <strong>Block adult, gambling &amp; dangerous websites</strong>
                  <div style={{ fontSize: "0.82rem", color: "var(--muted)", fontWeight: 400 }}>
                    Keeps scam sites, phishing links, and explicit content blocked everywhere they connect.
                  </div>
                </span>
              </label>

              <div
                style={{
                  padding: "0.75rem",
                  border: "1px solid var(--border)",
                  borderRadius: "0.5rem",
                }}
              >
                <label style={{ display: "flex", alignItems: "flex-start", gap: "0.6rem", cursor: "pointer", margin: 0 }}>
                  <input
                    type="checkbox"
                    checked={safeSearchAndYoutube}
                    onChange={(e) => setSafeSearchAndYoutube(e.target.checked)}
                    style={{ width: "auto", marginTop: "0.2rem" }}
                  />
                  <span>
                    <strong>Keep Google, Bing &amp; YouTube kid-safe</strong>
                    <div style={{ fontSize: "0.82rem", color: "var(--muted)", fontWeight: 400 }}>
                      Hides explicit search results and filters mature YouTube videos.
                    </div>
                  </span>
                </label>

                {safeSearchAndYoutube && (
                  <label
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: "0.5rem",
                      marginTop: "0.55rem",
                      marginLeft: "1.5rem",
                      fontSize: "0.84rem",
                      cursor: "pointer",
                      marginBottom: 0,
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={strictYoutube}
                      onChange={(e) => setStrictYoutube(e.target.checked)}
                      style={{ width: "auto" }}
                    />
                    <span>Use extra-strict YouTube filtering (best for younger kids)</span>
                  </label>
                )}
              </div>

              <label
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "0.6rem",
                  padding: "0.75rem",
                  border: "1px solid var(--border)",
                  borderRadius: "0.5rem",
                  cursor: "pointer",
                  margin: 0,
                }}
              >
                <input
                  type="checkbox"
                  checked={scamWarningBanner}
                  onChange={(e) => setScamWarningBanner(e.target.checked)}
                  style={{ width: "auto", marginTop: "0.2rem" }}
                />
                <span>
                  <strong>Show Scam Shield warning popups on screen</strong>
                  <div style={{ fontSize: "0.82rem", color: "var(--muted)", fontWeight: 400 }}>
                    Alerts them right away if a likely banking, gift-card, or remote-support scam appears on screen.
                  </div>
                </span>
              </label>
            </div>

            {persona !== "elder" && (
              <div style={{ marginBottom: "1rem" }}>
                <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.4rem" }}>
                  Block popular apps right away? (optional)
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem" }}>
                  {QUICK_APPS.map((app) => {
                    const active = blockedApps.includes(app.target);
                    return (
                      <button
                        key={app.target}
                        type="button"
                        className={active ? "" : "secondary"}
                        onClick={() => toggleQuickApp(app.target)}
                        style={{ padding: "0.3rem 0.65rem", fontSize: "0.83rem" }}
                      >
                        {active ? "✓ " : ""}
                        {app.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: "0.5rem",
                fontSize: "0.86rem",
                color: "var(--muted)",
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={shareWithGroup}
                onChange={(e) => setShareWithGroup(e.target.checked)}
                style={{ width: "auto" }}
              />
              <span>
                Share these website rules with other {persona === "elder" ? "Older Adult" : persona === "teen" ? "Teen" : "Child"} devices in your family
              </span>
            </label>

            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                gap: "0.6rem",
                marginTop: "1.25rem",
                paddingTop: "0.85rem",
                borderTop: "1px solid var(--border)",
              }}
            >
              <button type="button" className="secondary" onClick={() => goToStep(1)}>
                <ArrowLeft size={16} />
                Back
              </button>
              <button type="button" onClick={() => goToStep(3)}>
                Next: Connect device
                <ArrowRight size={16} />
              </button>
            </div>
          </div>
        )}

        {/* STEP 3 */}
        {step === 3 && !generatedCode && (
          <form onSubmit={finishWizard}>
            <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.5rem" }}>
              What type of device is this?
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.65rem", marginBottom: "1rem" }}>
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setPlatform("android");
                  const card = PERSONA_CARDS.find((c) => c.role === persona) || PERSONA_CARDS[0];
                  setDeviceName(`${activePersonName}'s ${card.defaultDeviceSuffix.android}`);
                }}
                style={{
                  padding: "0.85rem",
                  borderColor: platform === "android" ? "var(--primary)" : "var(--border)",
                  borderWidth: platform === "android" ? 2 : 1,
                  background: platform === "android" ? "#f0fdfa" : "white",
                }}
              >
                <Smartphone size={18} />
                <span>Android Phone / Tablet</span>
              </button>
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setPlatform("windows");
                  const card = PERSONA_CARDS.find((c) => c.role === persona) || PERSONA_CARDS[0];
                  setDeviceName(`${activePersonName}'s ${card.defaultDeviceSuffix.windows}`);
                }}
                style={{
                  padding: "0.85rem",
                  borderColor: platform === "windows" ? "var(--primary)" : "var(--border)",
                  borderWidth: platform === "windows" ? 2 : 1,
                  background: platform === "windows" ? "#f0fdfa" : "white",
                }}
              >
                <Laptop size={18} />
                <span>Windows PC</span>
              </button>
            </div>

            <div className="form-group">
              <label htmlFor="wiz-device-name">Device name</label>
              <input
                id="wiz-device-name"
                type="text"
                required
                value={deviceName}
                onChange={(e) => setDeviceName(e.target.value)}
                placeholder="e.g. Leo's Tablet"
              />
            </div>

            <p style={{ color: "var(--muted)", fontSize: "0.84rem", marginBottom: 0 }}>
              <Sparkles size={14} style={{ verticalAlign: "text-bottom", marginRight: "0.3rem" }} />
              Click below to get a 6-digit pairing code and QR code to enter on their device.
            </p>

            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                gap: "0.6rem",
                marginTop: "1.25rem",
                paddingTop: "0.85rem",
                borderTop: "1px solid var(--border)",
              }}
            >
              <button type="button" className="secondary" onClick={() => goToStep(2)} disabled={submitting}>
                <ArrowLeft size={16} />
                Back
              </button>
              <button type="submit" disabled={submitting}>
                <Shield size={16} />
                {submitting ? "Creating…" : "Create pairing code"}
              </button>
            </div>
          </form>
        )}

        {step === 3 && generatedCode && (
          <div>
            <PairingInstructionsCard code={generatedCode} deviceName={deviceName} platform={platform} />
            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: "1rem" }}>
              <button type="button" onClick={onClose}>
                <Check size={16} />
                Done
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
