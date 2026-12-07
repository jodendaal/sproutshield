"use client";

import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { Check, Copy, ExternalLink } from "lucide-react";
import { getPublicServerUrl } from "@/lib/api";

interface PairingInstructionsCardProps {
  code: string;
  deviceName: string;
  platform: string;
}

export default function PairingInstructionsCard({
  code,
  deviceName,
  platform,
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
    QRCode.toDataURL(pairUri, { width: 176, margin: 1 })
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
    <div className="success" style={{ marginTop: "1rem" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem" }}>
        <span>
          Pairing code: <strong style={{ fontSize: "1.5rem", letterSpacing: "0.1em" }}>{code}</strong>
        </span>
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
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", margin: "0.85rem 0 0.5rem" }}>
          <img
            src={qrDataUrl}
            alt={`QR code for pairing ${deviceName}`}
            width={176}
            height={176}
            style={{ borderRadius: 8, background: "#fff", padding: 4 }}
          />
          <span style={{ fontSize: "0.8rem", marginTop: "0.35rem" }}>
            {platform === "android"
              ? "Scan in the SproutShield Android app to connect automatically"
              : "Scan or copy the code/link below into SproutShield on their PC"}
          </span>
        </div>
      )}

      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.6rem" }}>
        <a
          href={pairUri}
          className="button"
          style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem", textDecoration: "none" }}
        >
          <ExternalLink size={14} />
          Open in SproutShield app
        </a>
        <button
          type="button"
          className="secondary"
          onClick={copyPairLink}
          style={{ padding: "0.35rem 0.65rem", fontSize: "0.82rem" }}
        >
          {copiedLink ? <Check size={14} /> : <Copy size={14} />}
          {copiedLink ? "Link copied" : "Copy link"}
        </button>
      </div>

      <p style={{ marginBottom: 0, marginTop: "0.6rem", fontSize: "0.82rem" }}>
        {platform === "windows"
          ? "Open SproutShield from the Windows system tray and enter this code (or click Open in SproutShield app on that PC). Code expires in 24 hours."
          : "Open the SproutShield app on their Android phone, tap Scan QR or enter this code, then follow the quick setup prompts. Code expires in 24 hours."}
      </p>
    </div>
  );
}
