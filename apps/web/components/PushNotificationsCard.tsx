"use client";

import { useEffect, useState } from "react";
import { Bell, BellOff, ChevronDown, ChevronUp, Send, Smartphone } from "lucide-react";
import { api } from "@/lib/api";

type MinSeverity = "low" | "medium" | "review" | "high";

function urlBase64ToUint8Array(base64String: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const buffer = new ArrayBuffer(rawData.length);
  const output = new Uint8Array(buffer);
  for (let i = 0; i < rawData.length; i += 1) {
    output[i] = rawData.charCodeAt(i);
  }
  return output;
}

function arrayBufferToBase64Url(buffer: ArrayBuffer | null): string {
  if (!buffer) return "";
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return window.btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const MIN_SEVERITY_LABELS: Record<MinSeverity, string> = {
  low: "All alerts & check-ins",
  medium: "Medium & above",
  review: "Review & high risk",
  high: "High risk only",
};

export default function PushNotificationsCard() {
  const [checking, setChecking] = useState<boolean>(true);
  const [expanded, setExpanded] = useState<boolean>(false);
  const [supported, setSupported] = useState<boolean>(true);
  const [needsIosInstall, setNeedsIosInstall] = useState<boolean>(false);
  const [insecureContext, setInsecureContext] = useState<boolean>(false);
  const [activeEndpoint, setActiveEndpoint] = useState<string | null>(null);
  const [minSeverity, setMinSeverity] = useState<MinSeverity>("low");
  const [busy, setBusy] = useState<boolean>(false);
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");

  useEffect(() => {
    let cancelled = false;

    async function init() {
      try {
        if (typeof window === "undefined") return;

        const ua = window.navigator.userAgent || "";
        const isIos = /iPad|iPhone|iPod/.test(ua);
        const isStandalone =
          window.matchMedia("(display-mode: standalone)").matches ||
          Boolean((window.navigator as Navigator & { standalone?: boolean }).standalone);
        if (isIos && !isStandalone) {
          if (!cancelled) setNeedsIosInstall(true);
        }

        if (!window.isSecureContext) {
          if (!cancelled) {
            setInsecureContext(true);
            setSupported(false);
          }
          return;
        }

        const hasApis =
          "serviceWorker" in window.navigator &&
          "PushManager" in window &&
          "Notification" in window;
        if (!hasApis) {
          if (!cancelled) setSupported(false);
          return;
        }

        try {
          const reg = await window.navigator.serviceWorker.getRegistration("/sw.js");
          const existingSub = reg ? await reg.pushManager.getSubscription() : null;
          if (existingSub && !cancelled) {
            setActiveEndpoint(existingSub.endpoint);
            const serverSubs = await api.listPushSubscriptions();
            const match = serverSubs.find((s) => s.endpoint === existingSub.endpoint);
            if (match && !cancelled) {
              setMinSeverity(match.min_severity);
            }
          }
        } catch {
          // Non-fatal: user can still re-subscribe via button.
        }
      } finally {
        if (!cancelled) setChecking(false);
      }
    }

    init();
    return () => {
      cancelled = true;
    };
  }, []);

  async function saveSubscription(sub: PushSubscription, nextSeverity: MinSeverity) {
    const p256dh = arrayBufferToBase64Url(sub.getKey("p256dh"));
    const auth = arrayBufferToBase64Url(sub.getKey("auth"));
    await api.subscribePush({
      endpoint: sub.endpoint,
      keys: { p256dh, auth },
      min_severity: nextSeverity,
      user_agent: window.navigator.userAgent.slice(0, 200),
    });
  }

  async function handleEnable() {
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const permission = await window.Notification.requestPermission();
      if (permission !== "granted") {
        setErrorMsg("Browser notification permission was denied.");
        return;
      }

      const registration = await window.navigator.serviceWorker.register("/sw.js");
      await window.navigator.serviceWorker.ready;

      let sub = await registration.pushManager.getSubscription();
      if (!sub) {
        const { public_key } = await api.getVapidPublicKey();
        sub = await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(public_key),
        });
      }

      await saveSubscription(sub, minSeverity);
      setActiveEndpoint(sub.endpoint);
      setStatusMsg("Push alerts enabled on this browser.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not enable push alerts.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSeverityChange(nextSeverity: MinSeverity) {
    setMinSeverity(nextSeverity);
    if (!activeEndpoint) return;
    setBusy(true);
    setErrorMsg("");
    try {
      const reg = await window.navigator.serviceWorker.getRegistration("/sw.js");
      const sub = reg ? await reg.pushManager.getSubscription() : null;
      if (sub) {
        await saveSubscription(sub, nextSeverity);
        setStatusMsg("Push alert preference updated.");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not update preference.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTestPush() {
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const res = await api.sendTestPush();
      setStatusMsg(res.sent > 0 ? "Test push sent — check your notifications." : "No active push subscriptions reached.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to send test push.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDisable() {
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const reg = await window.navigator.serviceWorker.getRegistration("/sw.js");
      const sub = reg ? await reg.pushManager.getSubscription() : null;
      const endpoint = sub?.endpoint || activeEndpoint;
      if (sub) {
        await sub.unsubscribe();
      }
      if (endpoint) {
        await api.unsubscribePush(endpoint);
      }
      setActiveEndpoint(null);
      setStatusMsg("Push alerts disabled on this browser.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to disable push alerts.");
    } finally {
      setBusy(false);
    }
  }

  if (checking) {
    return null;
  }

  if (activeEndpoint && !expanded) {
    return (
      <div
        className="card"
        style={{
          marginBottom: "0.75rem",
          padding: "0.5rem 0.85rem",
          display: "flex",
          flexDirection: "column",
          gap: "0.4rem",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", minWidth: 0, flexWrap: "wrap" }}>
            <Bell size={15} style={{ color: "var(--primary)", flexShrink: 0 }} />
            <span style={{ fontWeight: 600, fontSize: "0.875rem" }}>Push alerts active</span>
            <span style={{ fontSize: "0.8rem", color: "var(--muted)" }}>· {MIN_SEVERITY_LABELS[minSeverity]}</span>
          </div>
          <button
            type="button"
            className="secondary"
            onClick={() => setExpanded(true)}
            style={{ padding: "0.25rem 0.6rem", fontSize: "0.8rem", flexShrink: 0 }}
          >
            Manage
            <ChevronDown size={14} />
          </button>
        </div>
        {statusMsg && <div style={{ fontSize: "0.82rem", color: "var(--primary)" }}>{statusMsg}</div>}
        {errorMsg && <div className="error" style={{ fontSize: "0.82rem" }}>{errorMsg}</div>}
      </div>
    );
  }

  return (
    <div
      className="card"
      style={{
        marginBottom: "1rem",
        padding: "0.85rem 1rem",
        display: "flex",
        flexDirection: "column",
        gap: "0.55rem",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "0.6rem" }}>
          <Bell size={18} style={{ color: activeEndpoint ? "var(--primary)" : "var(--muted)" }} />
          <div>
            <div style={{ fontWeight: 600, fontSize: "0.95rem" }}>
              Instant Push Alerts {activeEndpoint ? "· Active on this browser" : ""}
            </div>
            <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
              Receive immediate alerts for high-risk detections, geofence arrivals, and child check-ins.
            </div>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
          <select
            aria-label="Push alert threshold"
            value={minSeverity}
            disabled={busy || !supported}
            onChange={(e) => handleSeverityChange(e.target.value as MinSeverity)}
            className="input"
            style={{ width: "auto", padding: "0.35rem 0.6rem", fontSize: "0.84rem" }}
          >
            <option value="low">All alerts & check-ins</option>
            <option value="review">Review & high risk only</option>
            <option value="high">High risk only</option>
          </select>

          {!activeEndpoint ? (
            <button
              type="button"
              onClick={handleEnable}
              disabled={busy || !supported || needsIosInstall}
              style={{ padding: "0.4rem 0.85rem", fontSize: "0.85rem" }}
            >
              <Bell size={14} />
              Enable Push Alerts
            </button>
          ) : (
            <>
              <button
                type="button"
                className="secondary"
                onClick={handleTestPush}
                disabled={busy}
                style={{ padding: "0.4rem 0.75rem", fontSize: "0.85rem" }}
              >
                <Send size={14} />
                Send Test
              </button>
              <button
                type="button"
                className="secondary"
                onClick={handleDisable}
                disabled={busy}
                style={{ padding: "0.4rem 0.75rem", fontSize: "0.85rem" }}
              >
                <BellOff size={14} />
                Disable
              </button>
              <button
                type="button"
                className="secondary"
                onClick={() => setExpanded(false)}
                style={{ padding: "0.4rem 0.75rem", fontSize: "0.85rem" }}
              >
                Done
                <ChevronUp size={14} />
              </button>
            </>
          )}
        </div>
      </div>

      {needsIosInstall && (
        <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontSize: "0.82rem", color: "#92400e", background: "#fffbeb", padding: "0.45rem 0.65rem", borderRadius: "0.45rem" }}>
          <Smartphone size={14} />
          On iPhone/iPad, tap Share → Add to Home Screen first to enable Push Alerts.
        </div>
      )}

      {insecureContext && (
        <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
          Web Push requires HTTPS (or <code>localhost</code>). Serve the dashboard over HTTPS to enable phone push alerts.
        </div>
      )}

      {!supported && !insecureContext && (
        <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
          This browser does not support Web Push notifications.
        </div>
      )}

      {statusMsg && <div style={{ fontSize: "0.82rem", color: "var(--primary)" }}>{statusMsg}</div>}
      {errorMsg && <div className="error" style={{ fontSize: "0.82rem" }}>{errorMsg}</div>}
    </div>
  );
}
