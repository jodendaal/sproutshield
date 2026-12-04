"use client";

import { useEffect, useState } from "react";
import { Users, Plus, Edit2, Check, X } from "lucide-react";
import { api, Family } from "@/lib/api";
import { formatPlatform } from "@/lib/format";

export default function FamilyPage() {
  const [family, setFamily] = useState<Family | null>(null);
  const [name, setName] = useState("");
  const [childName, setChildName] = useState("");
  const [memberRole, setMemberRole] = useState<"child" | "teen" | "elder">("child");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [addingChild, setAddingChild] = useState(false);
  const [error, setError] = useState("");
  const [editingName, setEditingName] = useState(false);
  const [editedName, setEditedName] = useState("");

  useEffect(() => {
    async function load() {
      try {
        const families: Family[] = await api.listFamilies();
        if (families.length > 0) {
          const data = await api.getFamily(families[0].id);
          localStorage.setItem("sproutshield_family_id", data.id);
          setFamily(data);
          setEditedName(data.name);
          return;
        }
        const familyId = localStorage.getItem("sproutshield_family_id");
        if (familyId) {
          const data = await api.getFamily(familyId);
          setFamily(data);
          setEditedName(data.name);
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
      setFamily(data);
      setEditedName(data.name);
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
      const refreshed = await api.getFamily(family.id);
      setFamily(refreshed);
      setEditingName(false);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function addChild(e: React.FormEvent) {
    e.preventDefault();
    if (!family) return;
    setError("");
    setAddingChild(true);
    try {
      await api.addChild(family.id, childName, memberRole);
      const refreshed = await api.getFamily(family.id);
      setFamily(refreshed);
      setChildName("");
      setMemberRole("child");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setAddingChild(false);
    }
  }

  async function assignDevice(deviceId: string, childUserId: string) {
    if (!family) return;
    setError("");
    try {
      await api.assignDeviceChild(deviceId, childUserId || null);
      const refreshed = await api.getFamily(family.id);
      setFamily(refreshed);
    } catch (err: any) {
      setError(err.message);
    }
  }

  const parents = family?.members.filter((m) => m.role === "parent") || [];
  const protectedMembers = family?.members.filter((m) => m.role !== "parent") || [];

  function formatMemberRole(role: string): string {
    if (role === "elder") return "Elder / Adult";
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
              <h3 style={{ marginTop: 0 }}><Users size={18} style={{ verticalAlign: "text-bottom" }} /> Admins &amp; Carers</h3>
              {parents.length === 0 ? (
                <p style={{ color: "var(--muted)" }}>No admins listed.</p>
              ) : (
                <ul className="list">
                  {parents.map((m) => (
                    <li key={m.id}>
                      <span><strong>{m.name}</strong> <span className="badge badge-amber">Admin</span></span>
                      <span style={{ color: "var(--muted)" }}>{m.email}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>Protected members</h3>
              {protectedMembers.length === 0 ? (
                <p style={{ color: "var(--muted)" }}>No protected members added yet. Add a child, teen, or elderly family member to assign devices.</p>
              ) : (
                <ul className="list">
                  {protectedMembers.map((m) => (
                    <li key={m.id}>
                      <span>
                        <strong>{m.name}</strong>{" "}
                        <span className="badge badge-green">{formatMemberRole(m.role)}</span>
                      </span>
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
                  <option value="elder">Elder / Adult</option>
                </select>
                <button type="submit" disabled={addingChild}>
                  <Plus size={16} />
                  Add
                </button>
              </form>
            </div>
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>Devices</h3>
            {family.devices.length === 0 ? (
              <p style={{ color: "var(--muted)" }}>No devices paired yet.</p>
            ) : (
              <ul className="list">
                {family.devices.map((device) => (
                  <li key={device.id}>
                    <div>
                      <strong>{device.name}</strong>
                      <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
                        {formatPlatform(device.platform)}
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                      <label htmlFor={`assign-${device.id}`} style={{ margin: 0, fontSize: "0.85rem" }}>
                        Assigned to
                      </label>
                      <select
                        id={`assign-${device.id}`}
                        className="input"
                        value={device.child_user_id || ""}
                        onChange={(e) => assignDevice(device.id, e.target.value)}
                        style={{ width: "auto", minWidth: 140 }}
                      >
                        <option value="">Unassigned</option>
                        {protectedMembers.map((member) => (
                          <option key={member.user_id} value={member.user_id}>
                            {member.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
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
