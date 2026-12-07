"use client";

import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { Check, Copy, ExternalLink } from "lucide-react";
import { getPublicServerUrl } from "@/lib/api";

interface PairingInstructionsCardProps {
  code: string;
  deviceName: string;
  platform: string;
  embedded?: boolean;
}

export default function PairingInstructionsCard({
  code,
  deviceName,
  platform,
  embedded = false,
}: PairingInstructionsCardProps) {
  const [qrDataUrl, setQrDataUrl] = useState("");
  const [copiedCode, setCopiedCode] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);

  const pairUri = code
    ? `sproutshield://pair?code=${encodeURIComponent(code)}&server=${encodeURIComponent(getPublicServerUrl())}`
    : "";

  useEffect(() => {
    let active = true;
    if (!pairUri) {
      setQrDataUrl("");
      return;
    }
    QRCode.toDataURL(pairUri, { width: 156, margin: 1 })
      .then((url: string) => {
        if (active) setQrDataUrl(url);
      })
      .catch(() => {
        if (active) setQrDataUrl("");
      });
    return () => {
      active = false;
    };
  }, [pairUri]);

  async function copyCode() {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
      setCopiedCode(true);
      setTimeout(() => setCopiedCode(false), 2000);
    } catch {
      // Clipboard unavailable
    }
  }

  async function copyPairLink() {
    if (!pairUri) return;
    try {
      await navigator.clipboard.writeText(pairUri);
      setCopiedLink(true);
      setTimeout(() => setCopiedLink(false), 2000);
    } catch {
      // Clipboard unavailable
    }
  }

  return (
    <div
      className="success"
      style={{
        marginTop: embedded ? 0 : "1rem",
        height: embedded ? "100%" : undefined,
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        borderRadius: "0.875rem",
        border: "1px solid #bbf7d0",
        padding: "1rem 1.1rem",
      }}
    >
      <div>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", marginBottom: "0.55rem" }}>
          <span style={{ fontSize: "0.75rem", fontWeight: 600, letterSpacing: "0.04em", textTransform: "uppercase", color: "#166534" }}>
            Pairing code
          </span>
          <span style={{ fontSize: "0.72rem", fontWeight: 600, color: "#15803d", background: "#dcfce7", borderRadius: 9999, padding: "0.15rem 0.5rem" }}>
            Expires in 24h
          </span>
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "0.5rem",
            background: "#fff",
            border: "1px solid #bbf7d0",
            borderRadius: 10,
            padding: "0.45rem 0.7rem",
          }}
        >
          <strong
            style={{
              fontSize: "1.4rem",
              letterSpacing: "0.14em",
              fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
              color: "#14532d",
            }}
          >
            {code}
          </strong>
          <button
            type="button"
            className="secondary"
            onClick={copyCode}
            style={{ padding: "0.3rem 0.6rem", fontSize: "0.8rem" }}
          >
            {copiedCode ? <Check size={14} /> : <Copy size={14} />}
            {copiedCode ? "Copied" : "Copy"}
          </button>
        </div>

        {qrDataUrl && (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", margin: "0.85rem 0 0.6rem" }}>
            <div style={{ background: "#fff", border: "1px solid #dcfce7", borderRadius: 10, padding: 6, display: "inline-flex" }}>
              <img
                src={qrDataUrl}
                alt={`QR code for pairing ${deviceName}`}
                width={156}
                height={156}
                style={{ display: "block", borderRadius: 6 }}
              />
            </div>
            <span style={{ fontSize: "0.78rem", marginTop: "0.4rem", textAlign: "center", color: "#166534" }}>
              {platform === "android"
                ? "Scan in the SproutShield Android app to connect automatically"
                : "Scan or copy the code/link below into SproutShield on their PC"}
            </span>
          </div>
        )}
      </div>

      <div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.4rem" }}>
          <a
            href={pairUri}
            className="button"
            style={{ padding: "0.38rem 0.7rem", fontSize: "0.82rem", textDecoration: "none" }}
          >
            <ExternalLink size={14} />
            Open in SproutShield app
          </a>
          <button
            type="button"
            className="secondary"
            onClick={copyPairLink}
            style={{ padding: "0.38rem 0.7rem", fontSize: "0.82rem" }}
          >
            {copiedLink ? <Check size={14} /> : <Copy size={14} />}
            {copiedLink ? "Link copied" : "Copy link"}
          </button>
        </div>

        <p style={{ marginBottom: 0, marginTop: "0.55rem", fontSize: "0.78rem", color: "#166534" }}>
          {platform === "windows"
            ? "Open SproutShield from the Windows system tray and enter this code, or click Open in SproutShield app on that PC."
            : "Open SproutShield on their Android phone, tap Scan QR or enter this code, then follow the quick setup prompts."}
        </p>
      </div>
    </div>
  );
}
