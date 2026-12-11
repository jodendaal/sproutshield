"use client";

import { AlertTriangle } from "lucide-react";
import { CategoryRiskSetting } from "@/lib/api";
import { RISK_CATEGORY_GROUPS } from "@/lib/safetyGuidance";

interface CategoryRiskEditorProps {
  categorySettings: Record<string, CategoryRiskSetting>;
  defaultThreshold?: number;
  onChange: (next: Record<string, CategoryRiskSetting>) => void;
}

export default function CategoryRiskEditor({
  categorySettings,
  onChange,
}: CategoryRiskEditorProps) {
  const isTopicEnabled = (catId: string): boolean => {
    const setting = categorySettings[catId];
    return setting ? setting.enabled !== false : true;
  };

  const setTopicEnabled = (catId: string, enabled: boolean) => {
    const next = { ...categorySettings };
    if (enabled) {
      const existingThreshold = next[catId]?.threshold;
      if (existingThreshold != null) {
        next[catId] = { enabled: true, threshold: existingThreshold };
      } else {
        delete next[catId];
      }
    } else {
      next[catId] = { enabled: false, threshold: null };
    }
    onChange(next);
  };

  const mutedCount = RISK_CATEGORY_GROUPS.reduce(
    (sum, group) => sum + group.categories.filter((cat) => !isTopicEnabled(cat.id)).length,
    0
  );

  return (
    <div style={{ marginTop: "0.5rem", paddingTop: "0.85rem", borderTop: "1px solid var(--border)" }}>
      <details>
        <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.95rem" }}>
          Topics to monitor
          <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: "0.85rem", marginLeft: "0.5rem" }}>
            {mutedCount > 0
              ? `${mutedCount} topic${mutedCount === 1 ? "" : "s"} off`
              : "all topics on"}
          </span>
        </summary>
        <p style={{ color: "var(--muted)", fontSize: "0.83rem", margin: "0.6rem 0 0.85rem" }}>
          Turn off any topics you don&apos;t want alerts for. All enabled topics use your overall sensitivity setting above.
        </p>

        <div style={{ display: "grid", gap: "0.9rem" }}>
          {RISK_CATEGORY_GROUPS.map((group) => (
            <div key={group.title}>
              <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.45rem" }}>
                {group.title}
              </div>
              <div style={{ display: "grid", gap: "0.45rem" }}>
                {group.categories.map((cat) => {
                  const enabled = isTopicEnabled(cat.id);
                  const mutedCritical = cat.critical && !enabled;

                  return (
                    <div
                      key={cat.id}
                      style={{
                        padding: "0.55rem 0.7rem",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                        backgroundColor: mutedCritical ? "#fffbeb" : "#fff",
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: "0.75rem",
                        }}
                      >
                        <div style={{ minWidth: 150 }}>
                          <div style={{ fontWeight: 600, fontSize: "0.88rem" }}>{cat.label}</div>
                          <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{cat.description}</div>
                        </div>
                        <div style={{ display: "flex", gap: "0.35rem", flexShrink: 0 }}>
                          <button
                            type="button"
                            className={enabled ? "" : "secondary"}
                            onClick={() => setTopicEnabled(cat.id, true)}
                            style={{ padding: "0.28rem 0.7rem", fontSize: "0.8rem" }}
                          >
                            On
                          </button>
                          <button
                            type="button"
                            className={!enabled ? "" : "secondary"}
                            onClick={() => setTopicEnabled(cat.id, false)}
                            style={{ padding: "0.28rem 0.7rem", fontSize: "0.8rem" }}
                          >
                            Off
                          </button>
                        </div>
                      </div>
                      {mutedCritical && (
                        <div
                          style={{
                            marginTop: "0.45rem",
                            fontSize: "0.78rem",
                            color: "#b45309",
                            display: "flex",
                            alignItems: "center",
                            gap: "0.35rem",
                          }}
                        >
                          <AlertTriangle size={13} />
                          Life-safety topic turned off — we strongly recommend keeping this on.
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
