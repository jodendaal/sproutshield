"use client";

import { useEffect, useState } from "react";
import { Users, Plus, Edit2, Check, X, Globe, Trash2 } from "lucide-react";
import { api, Family, LocationSharingMode, PolicyProfile } from "@/lib/api";
import SharedProfileEditorModal from "@/components/SharedProfileEditorModal";
import { formatPlatform } from "@/lib/format";
import { formatPlainSafetySummary } from "@/lib/webFilteringPresets";

export default function FamilyPage() {
  const [family, setFamily] = useState<Family | null>(null);
  const [profiles, setProfiles] = useState<PolicyProfile[]>([]);
  const [name, setName] = useState("");
  const [childName, setChildName] = useState("");
  const [memberRole, setMemberRole] = useState<"child" | "teen" | "elder">("child");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [addingChild, setAddingChild] = useState(false);
  const [showAddParent, setShowAddParent] = useState(false);
  const [parentName, setParentName] = useState("");
  const [parentEmail, setParentEmail] = useState("");
  const [parentPassword, setParentPassword] = useState("");
  const [addingParent, setAddingParent] = useState(false);
  const [removingParentId, setRemovingParentId] = useState<string | null>(null);
  const [savingSharingMemberId, setSavingSharingMemberId] = useState<string | null>(null);
  const [currentUserId, setCurrentUserId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editingName, setEditingName] = useState(false);
  const [editedName, setEditedName] = useState("");
  const [profileModalState, setProfileModalState] = useState<{
    open: boolean;
    profile: PolicyProfile | null;
  }>({ open: false, profile: null });

  async function refreshFamilyAndProfiles(familyId: string) {
    const [data, loadedProfiles] = await Promise.all([
      api.getFamily(familyId) as Promise<Family>,
      api.listFamilyProfiles(familyId).catch(() => [] as PolicyProfile[]),
    ]);
    setFamily(data);
    setProfiles(loadedProfiles);
    setEditedName(data.name);
  }

  useEffect(() => {
    async function load() {
      try {
        const [me, families]: [{ id: string }, Family[]] = await Promise.all([
          api.me(),
          api.listFamilies(),
        ]);
        setCurrentUserId(me.id);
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
  }, []);

  async function createFamily(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setSaving(true);
    try {
      const data = await api.createFamily(name);
      localStorage.setItem("sproutshield_family_id", data.id);
      await refreshFamilyAndProfiles(data.id);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function renameFamily(e: React.FormEvent) {
    e.preventDefault();
    if (!family) return;
    setError("");
    try {
      await api.updateFamily(family.id, editedName);
      await refreshFamilyAndProfiles(family.id);
      setEditingName(false);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function addChild(e: React.FormEvent) {
    e.preventDefault();
    if (!family) return;
    setError("");
    setNotice("");
    setAddingChild(true);
    try {
      await api.addChild(family.id, childName, memberRole);
      await refreshFamilyAndProfiles(family.id);
      setChildName("");
      setMemberRole("child");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setAddingChild(false);
    }
  }

  async function addParent(e: React.FormEvent) {
    e.preventDefault();
    if (!family) return;
    const cleanName = parentName.trim();
    const cleanEmail = parentEmail.trim();
    setError("");
    setNotice("");
    setAddingParent(true);
    try {
      await api.addParent(family.id, {
        name: cleanName,
        email: cleanEmail,
        password: parentPassword,
      });
      await refreshFamilyAndProfiles(family.id);
      setParentName("");
      setParentEmail("");
      setParentPassword("");
      setShowAddParent(false);
      setNotice(`Added parent login for ${cleanName} (${cleanEmail}). They can now sign in with their email and password.`);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setAddingParent(false);
    }
  }

  async function removeParent(memberId: string, memberName: string) {
    if (!family) return;
    if (!confirm(`Remove parent login for "${memberName}"? They will no longer be able to sign in to this family.`)) {
      return;
    }
    setError("");
    setNotice("");
    setRemovingParentId(memberId);
    try {
      await api.removeParent(family.id, memberId);
      await refreshFamilyAndProfiles(family.id);
      setNotice(`Removed parent login for ${memberName}.`);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setRemovingParentId(null);
    }
  }

  async function updateLocationSharing(memberId: string, mode: LocationSharingMode) {
    if (!family) return;
    setError("");
    setSavingSharingMemberId(memberId);
    try {
      await api.updateMemberLocationSharing(family.id, memberId, mode);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSavingSharingMemberId(null);
    }
  }

  async function assignDevice(deviceId: string, childUserId: string) {
    if (!family) return;
    setError("");
    try {
      await api.assignDeviceChild(deviceId, childUserId || null);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function assignDeviceProfile(deviceId: string, policyProfileId: string) {
    if (!family) return;
    setError("");
    try {
      await api.assignDeviceProfile(deviceId, policyProfileId || null);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function deleteProfile(profile: PolicyProfile) {
    if (!family) return;
    if (
      !confirm(
        `Delete shared profile "${profile.name}"? Linked devices will keep their current rules as standalone settings.`
      )
    ) {
      return;
    }
    setError("");
    try {
      await api.deleteFamilyProfile(family.id, profile.id);
      await refreshFamilyAndProfiles(family.id);
    } catch (err: any) {
      setError(err.message);
    }
  }

  const parents = family?.members.filter((m) => m.role === "parent") || [];
  const protectedMembers = family?.members.filter((m) => m.role !== "parent") || [];

  function formatMemberRole(role: string): string {
    if (role === "elder") return "Older Adult";
    if (role === "teen") return "Teen";
    return "Child";
  }

  if (loading) {
    return <div className="container">Loading…</div>;
  }

  return (
    <div className="container">
      <h1>Family</h1>

      {error && <div className="error" style={{ marginBottom: "1rem" }}>{error}</div>}
      {notice && <div className="success" style={{ marginBottom: "1rem" }}>{notice}</div>}

      {family ? (
        <>
          <div className="card" style={{ marginBottom: "1rem" }}>
            {editingName ? (
              <form onSubmit={renameFamily} style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                <input
                  value={editedName}
                  onChange={(e) => setEditedName(e.target.value)}
                  style={{ flex: 1, maxWidth: 320 }}
                  required
                />
                <button type="submit" style={{ padding: "0.4rem 0.75rem" }}>
                  <Check size={16} />
                  Save
                </button>
                <button type="button" className="secondary" onClick={() => setEditingName(false)} style={{ padding: "0.4rem 0.75rem" }}>
                  <X size={16} />
                  Cancel
                </button>
              </form>
            ) : (
              <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                <h2 style={{ margin: 0 }}>{family.name}</h2>
                <button className="secondary" onClick={() => setEditingName(true)} style={{ padding: "0.35rem 0.6rem" }}>
                  <Edit2 size={14} />
                  Rename
                </button>
              </div>
            )}
          </div>

          <div
            className="grid"
            style={{ gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", marginBottom: "1rem" }}
          >
            <div className="card">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.25rem" }}>
                <h3 style={{ margin: 0 }}><Users size={18} style={{ verticalAlign: "text-bottom" }} /> Admins &amp; Carers</h3>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowAddParent((v) => !v)}
                  style={{ padding: "0.35rem 0.65rem", fontSize: "0.84rem" }}
                >
                  <Plus size={14} />
                  {showAddParent ? "Close" : "Add parent"}
                </button>
              </div>
              <p style={{ color: "var(--muted)", fontSize: "0.84rem", margin: "0 0 0.75rem" }}>
                Parents and carers can sign in to this dashboard with their own email and password.
              </p>

              {parents.length === 0 ? (
                <p style={{ color: "var(--muted)" }}>No admins listed.</p>
              ) : (
                <ul className="list">
                  {parents.map((m) => (
                    <li key={m.id} style={{ flexWrap: "wrap", gap: "0.5rem" }}>
                      <div>
                        <span>
                          <strong>{m.name}</strong>{" "}
                          <span className="badge badge-amber">Admin</span>
                          {m.user_id === currentUserId && (
                            <span style={{ color: "var(--muted)", fontSize: "0.8rem", marginLeft: "0.35rem" }}>(You)</span>
                          )}
                        </span>
                        <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>{m.email}</div>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                        <select
                          aria-label={`Location sharing for ${m.name}`}
                          disabled={savingSharingMemberId === m.id}
                          value={m.location_sharing_mode || "off"}
                          onChange={(e) => updateLocationSharing(m.id, e.target.value as LocationSharingMode)}
                          style={{ padding: "0.25rem 0.5rem", fontSize: "0.78rem", width: "auto" }}
                        >
                          <option value="off">Location sharing: Off</option>
                          <option value="live_only">Location sharing: Live only</option>
                          <option value="live_and_history">Location sharing: Live + History</option>
                        </select>
                        {parents.length > 1 && m.user_id !== currentUserId && (
                          <button
                            type="button"
                            className="ghost-danger"
                            disabled={removingParentId === m.id}
                            onClick={() => removeParent(m.id, m.name)}
                            style={{ padding: "0.3rem 0.6rem", fontSize: "0.8rem" }}
                          >
                            <Trash2 size={14} />
                            {removingParentId === m.id ? "Removing…" : "Remove"}
                          </button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              {showAddParent && (
                <form
                  onSubmit={addParent}
                  style={{
                    marginTop: "0.85rem",
                    paddingTop: "0.85rem",
                    borderTop: "1px solid var(--border)",
                    display: "grid",
                    gap: "0.55rem",
                  }}
                >
                  <input
                    type="text"
                    placeholder="Name (e.g. Sarah)"
                    value={parentName}
                    onChange={(e) => setParentName(e.target.value)}
                    required
                  />
                  <input
                    type="email"
                    placeholder="Email address"
                    value={parentEmail}
                    onChange={(e) => setParentEmail(e.target.value)}
                    required
                  />
                  <input
                    type="password"
                    placeholder="Password (min 8 characters)"
                    minLength={8}
                    value={parentPassword}
                    onChange={(e) => setParentPassword(e.target.value)}
                    required
                  />
                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                    <button type="submit" disabled={addingParent} style={{ fontSize: "0.88rem" }}>
                      <Plus size={15} />
                      {addingParent ? "Adding…" : "Add parent login"}
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => {
                        setShowAddParent(false);
                        setParentName("");
                        setParentEmail("");
                        setParentPassword("");
                      }}
                      style={{ fontSize: "0.88rem" }}
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              )}
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>Protected members</h3>
              {protectedMembers.length === 0 ? (
                <p style={{ color: "var(--muted)" }}>No protected members added yet. Add a child, teen, or elderly family member to assign devices.</p>
              ) : (
                <ul className="list">
                  {protectedMembers.map((m) => (
                    <li key={m.id} style={{ flexWrap: "wrap", gap: "0.5rem" }}>
                      <span>
                        <strong>{m.name}</strong>{" "}
                        <span className="badge badge-green">{formatMemberRole(m.role)}</span>
                      </span>
                      <select
                        aria-label={`Location sharing for ${m.name}`}
                        disabled={savingSharingMemberId === m.id}
                        value={m.location_sharing_mode || "off"}
                        onChange={(e) => updateLocationSharing(m.id, e.target.value as LocationSharingMode)}
                        style={{ padding: "0.25rem 0.5rem", fontSize: "0.78rem", width: "auto" }}
                      >
                        <option value="off">Location sharing: Off</option>
                        <option value="live_only">Location sharing: Live only</option>
                        <option value="live_and_history">Location sharing: Live + History</option>
                      </select>
                    </li>
                  ))}
                </ul>
              )}
              <form onSubmit={addChild} style={{ display: "flex", gap: "0.5rem", marginTop: "1rem", flexWrap: "wrap" }}>
                <input
                  type="text"
                  placeholder="Name (e.g. Zac or Gran)"
                  value={childName}
                  onChange={(e) => setChildName(e.target.value)}
                  required
                  style={{ flex: "1 1 150px" }}
                />
                <select
                  aria-label="Member profile"
                  value={memberRole}
                  onChange={(e) => setMemberRole(e.target.value as "child" | "teen" | "elder")}
                  style={{ width: "auto", minWidth: 120 }}
                >
                  <option value="child">Child</option>
                  <option value="teen">Teen</option>
                  <option value="elder">Older Adult</option>
                </select>
                <button type="submit" disabled={addingChild}>
                  <Plus size={16} />
                  Add
                </button>
              </form>
            </div>
          </div>

          <div className="card" style={{ marginBottom: "1rem" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
              <div>
                <h3 style={{ margin: 0 }}>
                  <Globe size={18} style={{ verticalAlign: "text-bottom" }} /> Shared Web Profiles
                </h3>
                <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: "0.2rem 0 0" }}>
                  Share safe website rules across multiple children or older family members. Changes apply to every linked device automatically.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setProfileModalState({ open: true, profile: null })}
                style={{ padding: "0.4rem 0.75rem", fontSize: "0.86rem" }}
              >
                <Plus size={15} />
                New profile
              </button>
            </div>

            {profiles.length === 0 ? (
              <p style={{ color: "var(--muted)", marginBottom: 0 }}>No shared web profiles yet.</p>
            ) : (
              <ul className="list">
                {profiles.map((profile) => (
                  <li key={profile.id} style={{ flexWrap: "wrap", gap: "0.6rem" }}>
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                        <strong>{profile.name}</strong>
                        <span className="badge badge-green">
                          {profile.device_count} {profile.device_count === 1 ? "device" : "devices"}
                        </span>
                        {profile.web_rules.length > 0 && (
                          <span className="badge badge-amber">
                            {profile.web_rules.length} shared {profile.web_rules.length === 1 ? "rule" : "rules"}
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: "0.2rem" }}>
                        {formatPlainSafetySummary(profile.web_filtering)}
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: "0.4rem" }}>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => setProfileModalState({ open: true, profile })}
                        style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem" }}
                      >
                        <Edit2 size={14} />
                        Edit rules
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() => deleteProfile(profile)}
                        style={{ padding: "0.35rem 0.6rem", fontSize: "0.82rem" }}
                        aria-label={`Delete ${profile.name}`}
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>Devices</h3>
            {family.devices.length === 0 ? (
              <p style={{ color: "var(--muted)" }}>No devices paired yet.</p>
            ) : (
              <ul className="list">
                {family.devices.map((device) => (
                  <li key={device.id} style={{ flexWrap: "wrap", gap: "0.75rem" }}>
                    <div>
                      <strong>{device.name}</strong>
                      <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
                        {formatPlatform(device.platform)}
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
                        <label htmlFor={`assign-${device.id}`} style={{ margin: 0, fontSize: "0.85rem" }}>
                          Person
                        </label>
                        <select
                          id={`assign-${device.id}`}
                          className="input"
                          value={device.child_user_id || ""}
                          onChange={(e) => assignDevice(device.id, e.target.value)}
                          style={{ width: "auto", minWidth: 130 }}
                        >
                          <option value="">Unassigned</option>
                          {protectedMembers.map((member) => (
                            <option key={member.user_id} value={member.user_id}>
                              {member.name}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
                        <label htmlFor={`profile-${device.id}`} style={{ margin: 0, fontSize: "0.85rem" }}>
                          Web Profile
                        </label>
                        <select
                          id={`profile-${device.id}`}
                          className="input"
                          value={device.policy_profile_id || ""}
                          onChange={(e) => assignDeviceProfile(device.id, e.target.value)}
                          style={{ width: "auto", minWidth: 150 }}
                        >
                          <option value="">Standalone</option>
                          {profiles.map((profile) => (
                            <option key={profile.id} value={profile.id}>
                              {profile.name}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {profileModalState.open && (
            <SharedProfileEditorModal
              familyId={family.id}
              profile={profileModalState.profile}
              onClose={() => setProfileModalState({ open: false, profile: null })}
              onSaved={async () => {
                setProfileModalState({ open: false, profile: null });
                await refreshFamilyAndProfiles(family.id);
              }}
            />
          )}
        </>
      ) : (
        <div className="card" style={{ maxWidth: 500, margin: "0 auto" }}>
          <h2 style={{ marginTop: 0 }}>Create your family</h2>
          <form onSubmit={createFamily}>
            <div className="form-group">
              <label htmlFor="familyName">Family name</label>
              <input
                id="familyName"
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. The Smiths"
              />
            </div>
            <button type="submit" disabled={saving}>
              {saving ? "Creating…" : "Create family"}
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
