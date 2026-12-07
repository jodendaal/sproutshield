import { WebFilteringSettings } from "@/lib/api";

export const defaultWebFiltering: WebFilteringSettings = {
  enabled: true,
  dns_profile: "family",
  blocked_categories: ["adult", "malware_phishing", "gambling"],
  safesearch_enabled: true,
  youtube_restricted_mode: "off",
  block_doh_bypass: true,
  friendly_block_alerts: true,
  local_dns_server: null,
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

export const plainDnsProfileLabels: Record<WebFilteringSettings["dns_profile"], string> = {
  family: "Kid-safe web filter",
  malware: "Scam & malware shield",
  clean: "Custom site filter",
  off: "Home router DNS",
};

export const dnsProfileDescriptions: Record<WebFilteringSettings["dns_profile"], string> = {
  family:
    "Uses encrypted Cloudflare Family DNS (1.1.1.3 / 1.0.0.3) to block adult sites, malware, and phishing automatically — even away from home.",
  malware:
    "Uses encrypted Cloudflare Security DNS (1.1.1.2 / 1.0.0.2) to block malware and phishing without restricting general content.",
  clean:
    "Uses un-filtered encrypted Cloudflare DoH (1.1.1.1 / 1.0.0.1); only your selected categories and custom domain rules block sites.",
  off:
    "Defers lookups to the device's normal OS or router DNS (such as your home Cloudflare Gateway or Pi-hole) while applying custom rules locally.",
};

export const webPresets: { id: string; label: string; description: string; settings: WebFilteringSettings }[] = [
  {
    id: "strict_child",
    label: "Strict Child",
    description: "Kid-safe filter + SafeSearch + Adult, Gambling, Social & AI blocked",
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
    description: "Kid-safe filter + SafeSearch + Adult, Malware & Gambling blocked",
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

export function formatPlainSafetySummary(wf: WebFilteringSettings): string {
  if (!wf.enabled) return "Web protection paused";
  const parts = [
    plainDnsProfileLabels[wf.dns_profile] || "Kid-safe web filter",
    `Safe search ${wf.safesearch_enabled ? "on" : "off"}`,
    `Bypass protection ${wf.block_doh_bypass ? "on" : "off"}`,
  ];
  if (wf.youtube_restricted_mode !== "off") {
    parts.push(`YouTube ${wf.youtube_restricted_mode}`);
  }
  if (wf.local_dns_server) {
    parts.push(`Home DNS (${wf.local_dns_server}) with fallback`);
  }
  return parts.join(" · ");
}

export function formatDnsSummary(wf: WebFilteringSettings): string {
  if (!wf.enabled) return "Web Shield paused";
  const providerLabel = wf.local_dns_server
    ? `Home DNS ${wf.local_dns_server} → ${dnsProfileLabels[wf.dns_profile] || "Cloudflare Family"}`
    : dnsProfileLabels[wf.dns_profile] || "Cloudflare Family";
  const parts = [
    providerLabel,
    `SafeSearch ${wf.safesearch_enabled ? "On" : "Off"}`,
    `DoH Lock ${wf.block_doh_bypass ? "On" : "Off"}`,
  ];
  if (wf.youtube_restricted_mode !== "off") {
    parts.push(`YouTube ${wf.youtube_restricted_mode}`);
  }
  return parts.join(" · ");
}

const FRIENDLY_APP_NAMES: Record<string, string> = {
  discord: "Discord",
  "discord.exe": "Discord",
  "com.discord": "Discord",
  youtube: "YouTube",
  "com.google.android.youtube": "YouTube",
  tiktok: "TikTok",
  "com.zhiliaoapp.musically": "TikTok",
  roblox: "Roblox",
  "robloxplayerbeta.exe": "Roblox",
  "com.roblox.client": "Roblox",
  instagram: "Instagram",
  "com.instagram.android": "Instagram",
  snapchat: "Snapchat",
  "com.snapchat.android": "Snapchat",
  msedge: "Microsoft Edge",
  "msedge.exe": "Microsoft Edge",
  chrome: "Google Chrome",
  "chrome.exe": "Google Chrome",
};

export function formatFriendlyAppTarget(target?: string | null): { label: string; technical: string | null } {
  const raw = (target || "").trim();
  if (!raw) return { label: "Unknown app", technical: null };
  const mapped = FRIENDLY_APP_NAMES[raw.toLowerCase()];
  if (mapped && mapped.toLowerCase() !== raw.toLowerCase()) {
    return { label: mapped, technical: raw };
  }
  if (mapped) return { label: mapped, technical: null };
  return { label: raw, technical: null };
}
