"use client";

import { useState } from "react";
import { Check, Clock, X } from "lucide-react";
import { api, TimeRequest } from "@/lib/api";
import { formatFriendlyAppTarget } from "@/lib/webFilteringPresets";

interface TimeRequestsBannerProps {
  requests: TimeRequest[];
  onResolved: () => void;
}

function formatScopeLabel(req: TimeRequest): string {
  if (req.scope === "app" && req.target) return `App: ${formatFriendlyAppTarget(req.target).label}`;
  if (req.scope === "schedule") return req.target ? `Schedule: ${req.target}` : "Current schedule";
  return "Daily screen time";
}

export default function TimeRequestsBanner({ requests, onResolved }: TimeRequestsBannerProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!requests.length) return null;

  async function handleResolve(req: TimeRequest, action: "approve" | "deny", minutes?: number) {
    setBusyId(req.id);
    setError(null);
    try {
      await api.resolveTimeRequest(req.device_id, req.id, action, minutes ?? req.requested_minutes);
      onResolved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update time request");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div
      className="card"
      style={{
        marginBottom: "1rem",
        background: "#fffbeb",
        borderColor: "#fde68a",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.65rem" }}>
        <Clock size={18} style={{ color: "#b45309" }} />
        <strong style={{ fontSize: "0.98rem" }}>
          Pending Time {requests.length === 1 ? "Request" : `Requests (${requests.length})`}
        </strong>
      </div>

      {error && (
        <p style={{ color: "var(--danger)", fontSize: "0.84rem", margin: "0 0 0.5rem" }}>{error}</p>
      )}

      <div style={{ display: "grid", gap: "0.65rem" }}>
        {requests.map((req) => {
          const isBusy = busyId === req.id;
          return (
            <div
              key={req.id}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: "0.75rem",
                padding: "0.7rem 0.85rem",
                borderRadius: "0.5rem",
                background: "var(--surface)",
                border: "1px solid var(--border)",
              }}
            >
              <div>
                <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>
                  {req.device_name || "Device"} asked for +{req.requested_minutes}m
                  <span style={{ fontWeight: 400, color: "var(--muted)", marginLeft: "0.45rem", fontSize: "0.84rem" }}>
                    ({formatScopeLabel(req)})
                  </span>
                </div>
                {req.reason && (
                  <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginTop: "0.2rem" }}>
                    &ldquo;{req.reason}&rdquo;
                  </div>
                )}
              </div>

              <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => handleResolve(req, "approve", req.requested_minutes)}
                >
                  <Check size={14} />
                  {isBusy ? "Saving…" : `Approve +${req.requested_minutes}m`}
                </button>
                {req.requested_minutes !== 15 && (
                  <button
                    type="button"
                    className="secondary"
                    disabled={isBusy}
                    onClick={() => handleResolve(req, "approve", 15)}
                  >
                    +15m
                  </button>
                )}
                <button
                  type="button"
                  className="ghost-danger"
                  disabled={isBusy}
                  onClick={() => handleResolve(req, "deny")}
                >
                  <X size={14} />
                  Deny
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
