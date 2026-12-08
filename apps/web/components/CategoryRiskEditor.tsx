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

  const customizedCount = Object.keys(categorySettings).length;

  return (
    <div style={{ marginTop: "0.5rem", paddingTop: "0.85rem", borderTop: "1px solid var(--border)" }}>
      <details>
        <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.95rem" }}>
          Fine-tune what gets flagged
          <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: "0.85rem", marginLeft: "0.5rem" }}>
            {customizedCount > 0
              ? `${customizedCount} topic${customizedCount === 1 ? "" : "s"} customized`
              : "all topics at recommended setting"}
          </span>
        </summary>
        <p style={{ color: "var(--muted)", fontSize: "0.83rem", margin: "0.6rem 0 0.85rem" }}>
          Choose how often to hear about each topic, or mute topics you don&apos;t need. &ldquo;Recommended&rdquo; uses
          your global sensitivity.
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
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "0.75rem",
                        flexWrap: "wrap",
                        padding: "0.5rem 0.65rem",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                        backgroundColor: mutedCritical ? "#fffbeb" : "#fff",
                      }}
                    >
                      <div style={{ minWidth: 150 }}>
                        <div style={{ fontWeight: 600, fontSize: "0.88rem" }}>{cat.label}</div>
                        <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{cat.description}</div>
                      </div>
                      <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                        {(
                          [
                            { mode: "high", label: "More alerts" },
                            { mode: "default", label: "Recommended" },
                            { mode: "low", label: "Fewer alerts" },
                            { mode: "off", label: "Mute" },
                          ] as { mode: PresetMode; label: string }[]
                        ).map((opt) => (
                          <button
                            key={opt.mode}
                            type="button"
                            className={mode === opt.mode ? "" : "secondary"}
                            onClick={() => setCategoryMode(cat.id, opt.mode)}
                            style={{ padding: "0.28rem 0.6rem", fontSize: "0.8rem" }}
                          >
                            {opt.label}
                          </button>
                        ))}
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
                          Life-safety topic muted - we strongly recommend keeping this enabled.
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}
