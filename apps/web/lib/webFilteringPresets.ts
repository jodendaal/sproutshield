import { WebFilteringSettings } from "@/lib/api";

export const defaultWebFiltering: WebFilteringSettings = {
  enabled: true,
  dns_profile: "family",
  blocked_categories: ["adult", "malware_phishing", "gambling"],
  safesearch_enabled: true,
  youtube_restricted_mode: "off",
  block_doh_bypass: true,
  friendly_block_alerts: true,
};

export const webCategories = [
  { id: "adult", label: "Adult" },
  { id: "malware_phishing", label: "Malware & Phishing" },
  { id: "gambling", label: "Gambling" },
  { id: "social_media", label: "Social Media" },
  { id: "gaming", label: "Gaming" },
  { id: "video_streaming", label: "Video Streaming" },
  { id: "ai_companions", label: "AI Companions" },
];

export const dnsProfileLabels: Record<WebFilteringSettings["dns_profile"], string> = {
  family: "Cloudflare Family (1.1.1.3)",
  malware: "Cloudflare Security (1.1.1.2)",
  clean: "Cloudflare Encrypted (1.1.1.1)",
  off: "System / Home DNS",
};

export const dnsProfileDescriptions: Record<WebFilteringSettings["dns_profile"], string> = {
  family:
    "Routes allowed lookups over encrypted Cloudflare Family DNS-over-HTTPS (1.1.1.3 / 1.0.0.3), blocking adult sites, malware, and phishing automatically — even on 5G or away from home.",
  malware:
    "Routes allowed lookups over encrypted Cloudflare Security DNS-over-HTTPS (1.1.1.2 / 1.0.0.2), blocking malware and phishing without restricting general content.",
  clean:
    "Routes allowed lookups over un-filtered encrypted Cloudflare DoH (1.1.1.1 / 1.0.0.1); only your SproutShield categories and custom domain rules block websites.",
  off:
    "Forwards allowed lookups through the device's normal OS or router DNS (e.g. your home Cloudflare Gateway or Pi-hole) while still enforcing SproutShield custom rules locally.",
};

export const webPresets: { id: string; label: string; description: string; settings: WebFilteringSettings }[] = [
  {
    id: "strict_child",
    label: "Strict Child",
    description: "Family DNS + SafeSearch + Adult, Gambling, Social & AI blocked",
    settings: {
      enabled: true,
      dns_profile: "family",
      blocked_categories: ["adult", "malware_phishing", "gambling", "social_media", "ai_companions"],
      safesearch_enabled: true,
      youtube_restricted_mode: "off",
      block_doh_bypass: true,
      friendly_block_alerts: true,
    },
  },
  {
    id: "balanced_teen",
    label: "Balanced Teen",
    description: "Family DNS + SafeSearch + Adult, Malware & Gambling blocked",
    settings: {
      enabled: true,
      dns_profile: "family",
      blocked_categories: ["adult", "malware_phishing", "gambling"],
      safesearch_enabled: true,
      youtube_restricted_mode: "off",
      block_doh_bypass: true,
      friendly_block_alerts: true,
    },
  },
  {
    id: "scam_shield",
    label: "Scam & Phishing Shield",
    description: "Malware & phishing protection without SafeSearch restrictions",
    settings: {
      enabled: true,
      dns_profile: "malware",
      blocked_categories: ["malware_phishing"],
      safesearch_enabled: false,
      youtube_restricted_mode: "off",
      block_doh_bypass: true,
      friendly_block_alerts: true,
    },
  },
  {
    id: "off",
    label: "Filter Off",
    description: "Pause Web Shield filtering",
    settings: {
      enabled: false,
      dns_profile: "off",
      blocked_categories: [],
      safesearch_enabled: false,
      youtube_restricted_mode: "off",
      block_doh_bypass: false,
      friendly_block_alerts: true,
    },
  },
];

export function normalizeDomainHost(raw: string): string {
  return raw
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//, "")
    .replace(/^\*\./, "")
    .split("/")[0]
    .split("?")[0]
    .split("#")[0]
    .replace(/\.+$/, "");
}

export function formatDnsSummary(wf: WebFilteringSettings): string {
  if (!wf.enabled) return "Web Shield paused";
  const parts = [
    dnsProfileLabels[wf.dns_profile] || "Cloudflare Family",
    `SafeSearch ${wf.safesearch_enabled ? "On" : "Off"}`,
    `DoH Lock ${wf.block_doh_bypass ? "On" : "Off"}`,
  ];
  if (wf.youtube_restricted_mode !== "off") {
    parts.push(`YouTube ${wf.youtube_restricted_mode}`);
  }
  return parts.join(" · ");
}
