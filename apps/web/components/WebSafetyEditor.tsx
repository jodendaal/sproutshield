"use client";

import { useState } from "react";
import { Globe, X } from "lucide-react";
import { SharedWebRule, WebFilteringSettings } from "@/lib/api";
import {
  dnsProfileDescriptions,
  formatDnsSummary,
  formatPlainSafetySummary,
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
  rulesHeading = "Blocked & allowed websites",
  emptyRulesMessage = "No custom websites added yet. Category filtering still runs automatically.",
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

  function submitBlock() {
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
      <p style={{ margin: "0 0 0.45rem", fontSize: "0.83rem", color: "var(--muted)" }}>
        Start from a ready-made setup:
      </p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", marginBottom: "0.9rem" }}>
        {webPresets.map((preset) => (
          <button
            key={preset.id}
            type="button"
            className="secondary"
            title={preset.description}
            onClick={() =>
              onChangeWebFiltering({
                ...preset.settings,
                local_dns_server: webFiltering.local_dns_server ?? null,
              })
            }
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
          <strong>Enable website protection</strong> (blocks unsafe sites &amp; keeps searches safe automatically)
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
            Advanced Network &amp; SafeSearch Settings{" "}
            <span style={{ fontWeight: 400, color: "var(--muted)", marginLeft: "0.35rem" }}>
              ({formatPlainSafetySummary(webFiltering)})
            </span>
          </summary>

          <div style={{ marginTop: "0.85rem" }}>
            <p style={{ color: "var(--muted)", fontSize: "0.8rem", marginTop: 0, marginBottom: "0.75rem" }}>
              Active technical mode: {formatDnsSummary(webFiltering)}
            </p>

            <div
              style={{
                display: "grid",
                gap: "0.75rem",
                gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                marginBottom: "0.85rem",
              }}
            >
              <div>
                <label htmlFor="editor-dns-profile">Safety filter provider (DNS)</label>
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
                  <option value="off">Home Router / Network DNS (custom rules only)</option>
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
                  <option value="moderate">Moderate (hides mature videos)</option>
                  <option value="strict">Strict (curated child-safe only)</option>
                </select>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.35rem 0 0" }}>
                  Hides mature videos on YouTube using YouTube&apos;s Restricted Mode.
                </p>
              </div>
            </div>

            <div style={{ marginBottom: "0.85rem" }}>
              <label htmlFor="editor-local-dns">Home / Local DNS override (optional, e.g. Pi-hole)</label>
              <input
                id="editor-local-dns"
                type="text"
                value={webFiltering.local_dns_server ?? ""}
                onChange={(e) => {
                  const val = e.target.value.trim();
                  onChangeWebFiltering({ local_dns_server: val ? val : null });
                }}
                placeholder="e.g. 192.168.1.10 (leave blank for none)"
                style={{ maxWidth: 340 }}
              />
              <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.35rem 0 0" }}>
                Used when reachable on your home network (SproutShield rules &amp; SafeSearch still run first).
                Automatically falls back to the Safety filter provider above when away from home or offline.
              </p>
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
                    <strong>Keep search results safe</strong> (Google, Bing, DuckDuckGo)
                  </span>
                </label>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.15rem 0 0 1.5rem" }}>
                  Automatically enforces SafeSearch across major search engines.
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
                    <strong>Prevent browsers from bypassing filtering</strong> (locks browser Secure DNS)
                  </span>
                </label>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.15rem 0 0 1.5rem" }}>
                  Stops Edge, Chrome, and Firefox from skipping SproutShield or your home router DNS. Lookups still
                  leave the device encrypted via Cloudflare DoH — uncheck only if you want browsers to handle DNS on
                  their own.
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
                    <strong>Show popup when a site is blocked</strong>
                  </span>
                </label>
                <p style={{ color: "var(--muted)", fontSize: "0.8rem", margin: "0.15rem 0 0 1.5rem" }}>
                  Shows a gentle on-screen notice if a blocked site is visited and logs custom/category blocks.
                </p>
              </div>
            </div>
          </div>
        </details>
      </div>

      {/* Rendered as a div instead of nested <form> so WebSafetyEditor works cleanly inside modals */}
      <div
        style={{ paddingTop: "0.85rem", borderTop: "1px solid var(--border)" }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.target as HTMLElement)?.tagName === "INPUT") {
            e.preventDefault();
            submitBlock();
          }
        }}
      >
        <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: "0.45rem" }}>{rulesHeading}</div>
        <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
          <input
            type="text"
            placeholder="e.g. bbc.co.uk or khanacademy.org"
            value={hostInput}
            onChange={(e) => setHostInput(e.target.value)}
            style={{ flex: 1, minWidth: 210 }}
          />
          <button type="button" onClick={submitBlock}>
            <Globe size={16} />
            Block site
          </button>
          <button type="button" className="secondary" onClick={submitAllow}>
            Always allow
          </button>
        </div>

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
