"use client";

import { useState } from "react";
import { Save } from "lucide-react";
import { api, PolicyProfile, SharedWebRule, WebFilteringSettings } from "@/lib/api";
import { defaultWebFiltering } from "@/lib/webFilteringPresets";
import WebSafetyEditor from "@/components/WebSafetyEditor";

interface SharedProfileEditorModalProps {
  familyId: string;
  profile: PolicyProfile | null; // null => creating a new profile
  copyFromDeviceId?: string | null;
  initialName?: string;
  initialDescription?: string;
  initialWebFiltering?: WebFilteringSettings;
  initialWebRules?: SharedWebRule[];
  onClose: () => void;
  onSaved: (saved: PolicyProfile) => void;
}

export default function SharedProfileEditorModal({
  familyId,
  profile,
  copyFromDeviceId,
  initialName = "",
  initialDescription = "",
  initialWebFiltering,
  initialWebRules,
  onClose,
  onSaved,
}: SharedProfileEditorModalProps) {
  const isEditing = Boolean(profile);
  const [name, setName] = useState(profile?.name ?? initialName);
  const [description, setDescription] = useState(profile?.description ?? initialDescription);
  const [webFiltering, setWebFiltering] = useState<WebFilteringSettings>(
    profile?.web_filtering ?? initialWebFiltering ?? defaultWebFiltering
  );
  const [webRules, setWebRules] = useState<SharedWebRule[]>(
    profile?.web_rules ?? initialWebRules ?? []
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  function updateWf(patch: Partial<WebFilteringSettings>) {
    setWebFiltering((prev) => ({ ...prev, ...patch }));
  }

  function addRule(host: string, action: "block" | "allow") {
    setWebRules((prev) => [...prev.filter((r) => r.host !== host), { host, action, details: {} }]);
  }

  function removeRule(host: string) {
    setWebRules((prev) => prev.filter((r) => r.host !== host));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Profile name is required.");
      return;
    }

    setSaving(true);
    setError("");
    try {
      const saved = profile
        ? await api.updateFamilyProfile(familyId, profile.id, {
            name: trimmed,
            description: description.trim() || null,
            web_filtering: webFiltering,
            web_rules: webRules,
          })
        : await api.createFamilyProfile(familyId, {
            name: trimmed,
            description: description.trim() || null,
            web_filtering: webFiltering,
            web_rules: webRules,
            copy_from_device_id: copyFromDeviceId || undefined,
          });
      onSaved(saved);
    } catch (err: any) {
      setError(err.message || "Failed to save shared profile");
    } finally {
      setSaving(false);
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
        if (e.target === e.currentTarget && !saving) onClose();
      }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="shared-profile-modal-title"
    >
      <div className="card" style={{ width: "100%", maxWidth: 680, maxHeight: "90vh", overflowY: "auto" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem" }}>
          <div>
            <h2 id="shared-profile-modal-title" style={{ margin: 0 }}>
              {isEditing ? `Edit "${profile?.name}" Shared Profile` : "Create Shared Web Profile"}
            </h2>
            {isEditing && profile && profile.device_count > 0 && (
              <p style={{ margin: "0.2rem 0 0", color: "var(--muted)", fontSize: "0.84rem" }}>
                Changes automatically sync to {profile.device_count} linked{" "}
                {profile.device_count === 1 ? "device" : "devices"}.
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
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

        <form onSubmit={handleSubmit}>
          <div
            style={{
              display: "grid",
              gap: "0.75rem",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              marginBottom: "1rem",
            }}
          >
            <div>
              <label htmlFor="profile-name">Profile name</label>
              <input
                id="profile-name"
                type="text"
                required
                placeholder="e.g. Kids, Teens, or Elderly"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <div>
              <label htmlFor="profile-desc">Short note (optional)</label>
              <input
                id="profile-desc"
                type="text"
                placeholder="e.g. Applies to all younger children"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
          </div>

          <WebSafetyEditor
            webFiltering={webFiltering}
            webRules={webRules}
            onChangeWebFiltering={updateWf}
            onAddWebRule={addRule}
            onRemoveWebRule={removeRule}
            rulesHeading="Shared website rules (apply to all devices in this profile)"
            emptyRulesMessage="No shared domain overrides yet. Add sites here to block or allow them on every linked device."
          />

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
            <button type="button" className="secondary" onClick={onClose} disabled={saving}>
              Cancel
            </button>
            <button type="submit" disabled={saving}>
              <Save size={16} />
              {saving ? "Saving…" : isEditing ? "Save Shared Profile" : "Create Shared Profile"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
