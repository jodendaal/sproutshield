"use client";

import { AlertTriangle } from "lucide-react";
import { CategoryRiskSetting } from "@/lib/api";
import { RISK_CATEGORY_GROUPS } from "@/lib/safetyGuidance";

interface CategoryRiskEditorProps {
  categorySettings: Record<string, CategoryRiskSetting>;
  defaultThreshold: number;
  onChange: (next: Record<string, CategoryRiskSetting>) => void;
}

type PresetMode = "high" | "default" | "low" | "off";

function getModeForSetting(setting?: CategoryRiskSetting): PresetMode {
  if (!setting) return "default";
  if (!setting.enabled) return "off";
  if (setting.threshold == null) return "default";
  if (setting.threshold <= 0.7) return "high";
  if (setting.threshold >= 0.88) return "low";
  return "default";
}

export default function CategoryRiskEditor({
  categorySettings,
  defaultThreshold,
  onChange,
}: CategoryRiskEditorProps) {
  const setCategoryMode = (catId: string, mode: PresetMode) => {
    const next = { ...categorySettings };
    if (mode === "default") {
      delete next[catId];
    } else if (mode === "high") {
      next[catId] = { enabled: true, threshold: 0.65 };
    } else if (mode === "low") {
      next[catId] = { enabled: true, threshold: 0.9 };
    } else {
      next[catId] = { enabled: false, threshold: null };
    }
    onChange(next);
  };

  return (
    <div style={{ marginTop: "0.5rem", paddingTop: "0.85rem", borderTop: "1px solid var(--border)" }}>
      <h3 style={{ margin: "0 0 0.25rem", fontSize: "0.95rem" }}>Per-Category Alert Sensitivity</h3>
      <p style={{ color: "var(--muted)", fontSize: "0.83rem", margin: "0 0 0.85rem" }}>
        Fine-tune sensitivity per topic or mute categories you don&apos;t need. &ldquo;Default&rdquo; uses your global
        sensitivity ({Math.round(defaultThreshold * 100)}%).
      </p>

      <div style={{ display: "grid", gap: "0.9rem" }}>
        {RISK_CATEGORY_GROUPS.map((group) => (
          <div key={group.title}>
            <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.45rem" }}>
              {group.title}
            </div>
            <div style={{ display: "grid", gap: "0.45rem" }}>
              {group.categories.map((cat) => {
                const setting = categorySettings[cat.id];
                const mode = getModeForSetting(setting);
                const mutedCritical = cat.critical && mode === "off";

                return (
                  <div
                    key={cat.id}
                    style={{
                      border: "1px solid var(--border)",
                      borderRadius: "0.45rem",
                      padding: "0.55rem 0.75rem",
                      background: "var(--bg)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "0.65rem",
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ minWidth: 190, flex: 1 }}>
                        <div style={{ fontWeight: 600, fontSize: "0.88rem" }}>{cat.label}</div>
                        <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{cat.description}</div>
                      </div>

                      <div style={{ display: "flex", gap: "0.3rem", flexWrap: "wrap" }}>
                        {(
                          [
                            { id: "high", label: "High (65%)" },
                            { id: "default", label: "Default" },
                            { id: "low", label: "Fewer (90%)" },
                            { id: "off", label: "Off" },
                          ] as { id: PresetMode; label: string }[]
                        ).map((opt) => {
                          const active = mode === opt.id;
                          return (
                            <button
                              key={opt.id}
                              type="button"
                              className={active ? (opt.id === "off" ? "danger" : "") : "secondary"}
                              onClick={() => setCategoryMode(cat.id, opt.id)}
                              style={{ padding: "0.22rem 0.52rem", fontSize: "0.76rem" }}
                            >
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {mutedCritical && (
                      <div
                        style={{
                          marginTop: "0.4rem",
                          fontSize: "0.78rem",
                          color: "#b45309",
                          display: "flex",
                          alignItems: "center",
                          gap: "0.35rem",
                        }}
                      >
                        <AlertTriangle size={13} />
                        Life-safety category muted — we strongly recommend keeping this enabled.
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
