"use client";

import { ExternalLink, HeartHandshake } from "lucide-react";
import { getGuidanceForCategory } from "@/lib/safetyGuidance";

export default function ParentGuidanceCard({ category }: { category: string }) {
  const guidance = getGuidanceForCategory(category);
  if (!guidance) return null;

  return (
    <div
      style={{
        marginTop: "0.75rem",
        marginBottom: "1rem",
        padding: "0.9rem 1rem",
        borderRadius: "0.55rem",
        border: "1px solid var(--border)",
        background: "var(--bg)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", marginBottom: "0.4rem" }}>
        <HeartHandshake size={16} style={{ color: "var(--primary)" }} />
        <strong style={{ fontSize: "0.92rem" }}>{guidance.title}</strong>
      </div>

      <p style={{ margin: "0 0 0.65rem", fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.45 }}>
        {guidance.reassurance}
      </p>

      {guidance.conversationStarters.length > 0 && (
        <div style={{ marginBottom: "0.65rem" }}>
          <div style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.25rem" }}>
            Conversation starters
          </div>
          <ul style={{ margin: 0, paddingLeft: "1.1rem", fontSize: "0.83rem", display: "grid", gap: "0.25rem" }}>
            {guidance.conversationStarters.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </div>
      )}

      {guidance.nextSteps.length > 0 && (
        <div style={{ marginBottom: guidance.resources.length > 0 ? "0.65rem" : 0 }}>
          <div style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.25rem" }}>
            Recommended next steps
          </div>
          <ul style={{ margin: 0, paddingLeft: "1.1rem", fontSize: "0.83rem", display: "grid", gap: "0.25rem" }}>
            {guidance.nextSteps.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ul>
        </div>
      )}

      {guidance.resources.length > 0 && (
        <div style={{ paddingTop: "0.5rem", borderTop: "1px solid var(--border)" }}>
          <div style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--muted)", marginBottom: "0.3rem" }}>
            Support &amp; reporting resources
          </div>
          <div style={{ display: "grid", gap: "0.3rem" }}>
            {guidance.resources.map((res) => (
              <div key={res.label} style={{ fontSize: "0.82rem", display: "flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}>
                {res.url ? (
                  <a
                    href={res.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    style={{ fontWeight: 600, display: "inline-flex", alignItems: "center", gap: "0.25rem" }}
                  >
                    {res.label}
                    <ExternalLink size={12} />
                  </a>
                ) : (
                  <strong>{res.label}</strong>
                )}
                <span style={{ color: "var(--muted)" }}>— {res.detail}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
