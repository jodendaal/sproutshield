"use client";

import { useState } from "react";
import { Globe, X } from "lucide-react";
import { SharedWebRule, WebFilteringSettings } from "@/lib/api";
import {
  dnsProfileDescriptions,
  formatDnsSummary,
  normalizeDomainHost,
  webCategories,
  webPresets,
} from "@/lib/webFilteringPresets";

interface WebSafetyEditorProps {
  webFiltering: WebFilteringSettings;
  webRules: SharedWebRule[];
  onChangeWebFiltering: (patch: Partial<WebFilteringSettings>) => void;
  onAddWebRule: (host: string, action: "block" | "allow") => void;
  onRemoveWebRule: (host: string) => void;
  rulesHeading?: string;
  emptyRulesMessage?: string;
  overriddenHosts?: Set<string>;
}

export default function WebSafetyEditor({
  webFiltering,
  webRules,
  onChangeWebFiltering,
  onAddWebRule,
  onRemoveWebRule,
  rulesHeading = "Custom website rules (Always Block & Always Allow)",
  emptyRulesMessage = "No custom domain overrides yet. Categories and Cloudflare protection apply automatically.",
  overriddenHosts,
}: WebSafetyEditorProps) {
  const [hostInput, setHostInput] = useState("");

  function toggleCategory(categoryId: string) {
    const exists = webFiltering.blocked_categories.includes(categoryId);
    const next = exists
      ? webFiltering.blocked_categories.filter((c) => c !== categoryId)
      : [...webFiltering.blocked_categories, categoryId];
    onChangeWebFiltering({ blocked_categories: next });
  }

  function submitBlock(e: React.FormEvent) {
    e.preventDefault();
    const host = normalizeDomainHost(hostInput);
    if (!host) return;
    onAddWebRule(host, "block");
    setHostInput("");
  }

  function submitAllow() {
    const host = normalizeDomainHost(hostInput);
    if (!host) return;
    onAddWebRule(host, "allow");
    setHostInput("");
  }

  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", marginBottom: "0.9rem" }}>
        {webPresets.map((preset) => (
          <button
            key={preset.id}
            type="button"
            className="secondary"
            title={preset.description}
            onClick={() => onChangeWebFiltering(preset.settings)}
            style={{ padding: "0.35rem 0.7rem", fontSize: "0.84rem" }}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.9rem", cursor: "pointer" }}>
        <input
          type="checkbox"
          checked={webFiltering.enabled}
          onChange={(e) => onChangeWebFiltering({ enabled: e.target.checked })}
          style={{ width: "auto" }}
        />
        <span>
          <strong>Enable Web Shield</strong> (on-device filter + encrypted Cloudflare DoH)
        </span>
      </label>

      <div style={{ opacity: webFiltering.enabled ? 1 : 0.55 }}>
        <div style={{ marginBottom: "1rem" }}>
          <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.45rem" }}>Blocked categories</div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem" }}>
            {webCategories.map((cat) => {
              const active = webFiltering.blocked_categories.includes(cat.id);
              return (
                <button
                  key={cat.id}
                  type="button"
                  className={active ? "" : "secondary"}
                  onClick={() => toggleCategory(cat.id)}
                  style={{ padding: "0.3rem 0.65rem", fontSize: "0.82rem" }}
                >
                  {active ? "✓ " : ""}
                  {cat.label}
                </button>
              );
            })}
          </div>
        </div>

        <details
          style={{
            border: "1px solid var(--border)",
            borderRadius: "0.5rem",
            padding: "0.65rem 0.85rem",
            marginBottom: "1rem",
            background: "var(--bg)",
          }}
        >
          <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.88rem" }}>
            Advanced DNS, SafeSearch &amp; Notifications{" "}
            <span style={{ fontWeight: 400, color: "var(--muted)", marginLeft: "0.35rem" }}>
              ({formatDnsSummary(webFiltering)})
            </span>
          </summary>

          <div style={{ marginTop: "0.85rem" }}>
            <div
              style={{
                display: "grid",
                gap: "0.75rem",
                gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                marginBottom: "0.85rem",
              }}
            >
              <div>
                <label htmlFor="editor-dns-profile">Protective DNS level</label>
                <select
                  id="editor-dns-profile"
                  value={webFiltering.dns_profile}
                  onChange={(e) =>
                    onChangeWebFiltering({
                      dns_profile: e.target.value as WebFilteringSettings["dns_profile"],
                    })
                  }
                >
                  <option value="family">Cloudflare Family (blocks adult, malware &amp; phishing)</option>
                  <option value="malware">Cloudflare Security (blocks malware &amp; phishing only)</option>
                  <option value="clean">Cloudflare Encrypted (custom rules &amp; categories only)</option>
                  <option value="off">System / Home DNS (custom rules only)</option>
                </select>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.35rem 0 0" }}>
                  {dnsProfileDescriptions[webFiltering.dns_profile] || dnsProfileDescriptions.family}
                </p>
              </div>

              <div>
                <label htmlFor="editor-youtube-restricted">YouTube Restricted Mode</label>
                <select
                  id="editor-youtube-restricted"
                  value={webFiltering.youtube_restricted_mode}
                  onChange={(e) =>
                    onChangeWebFiltering({
                      youtube_restricted_mode: e.target.value as WebFilteringSettings["youtube_restricted_mode"],
                    })
                  }
                >
                  <option value="off">Off (default)</option>
                  <option value="moderate">Moderate (blocks mature videos)</option>
                  <option value="strict">Strict (curated child-safe only)</option>
                </select>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.35rem 0 0" }}>
                  Maps YouTube via DNS SafeSearch CNAME (<code>restrict.youtube.com</code> /{" "}
                  <code>restrictmoderate.youtube.com</code>).
                </p>
              </div>
            </div>

            <div style={{ display: "grid", gap: "0.6rem" }}>
              <div>
                <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={webFiltering.safesearch_enabled}
                    onChange={(e) => onChangeWebFiltering({ safesearch_enabled: e.target.checked })}
                    style={{ width: "auto" }}
                  />
                  <span>
                    <strong>Enforce SafeSearch</strong> (Google, Bing, DuckDuckGo)
                  </span>
                </label>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.15rem 0 0 1.5rem" }}>
                  Forces SafeSearch at the DNS layer for supported search engines.
                </p>
              </div>

              <div>
                <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={webFiltering.block_doh_bypass}
                    onChange={(e) => onChangeWebFiltering({ block_doh_bypass: e.target.checked })}
                    style={{ width: "auto" }}
                  />
                  <span>
                    <strong>Prevent browser Secure DNS (DoH) bypass</strong>
                  </span>
                </label>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.15rem 0 0 1.5rem" }}>
                  Locks built-in browser Secure DNS off in Edge, Chrome, and Firefox so apps cannot skip Web Shield or your
                  home router DNS. Off-device lookups stay encrypted via Cloudflare DoH — uncheck to allow browser-managed
                  DoH directly.
                </p>
              </div>

              <div>
                <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={webFiltering.friendly_block_alerts}
                    onChange={(e) => onChangeWebFiltering({ friendly_block_alerts: e.target.checked })}
                    style={{ width: "auto" }}
                  />
                  <span>
                    <strong>Notify on blocked sites</strong>
                  </span>
                </label>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.15rem 0 0 1.5rem" }}>
                  Shows a gentle on-device popup when a blocked site is stopped and sends category/custom block alerts.
                </p>
              </div>
            </div>
          </div>
        </details>
      </div>

      <div style={{ paddingTop: "0.85rem", borderTop: "1px solid var(--border)" }}>
        <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.45rem" }}>{rulesHeading}</div>
        <form onSubmit={submitBlock} style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
          <input
            type="text"
            placeholder="e.g. bbc.co.uk or khanacademy.org"
            value={hostInput}
            onChange={(e) => setHostInput(e.target.value)}
            style={{ flex: 1, minWidth: 210 }}
          />
          <button type="submit">
            <Globe size={16} />
            Block site
          </button>
          <button type="button" className="secondary" onClick={submitAllow}>
            Always allow
          </button>
        </form>

        {webRules.length === 0 ? (
          <p style={{ color: "var(--muted)", fontSize: "0.88rem", marginBottom: 0 }}>{emptyRulesMessage}</p>
        ) : (
          <ul className="list">
            {webRules.map((rule) => (
              <li key={rule.host}>
                <span>
                  <span className={`badge ${rule.action === "allow" ? "badge-green" : "badge-red"}`}>
                    {rule.action}
                  </span>{" "}
                  {rule.host}
                  {overriddenHosts?.has(rule.host) && (
                    <span style={{ color: "var(--muted)", fontSize: "0.8rem", marginLeft: "0.4rem" }}>
                      (overrides shared profile)
                    </span>
                  )}
                </span>
                <button
                  type="button"
                  onClick={() => onRemoveWebRule(rule.host)}
                  className="danger"
                  style={{ padding: "0.3rem 0.6rem", fontSize: "0.82rem" }}
                >
                  <X size={14} />
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
