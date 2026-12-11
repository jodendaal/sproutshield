const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export function getPublicServerUrl(): string {
  const raw = API_URL.replace(/\/$/, "");
  if (raw.startsWith("http://") || raw.startsWith("https://")) {
    return raw.endsWith("/api") ? raw.slice(0, -4) : raw;
  }
  if (typeof window !== "undefined") {
    const resolved = new URL(raw || "/", window.location.origin).toString().replace(/\/$/, "");
    return resolved.endsWith("/api") ? resolved.slice(0, -4) : resolved;
  }
  return raw;
}

function buildUrl(path: string): string {
  const base = API_URL.replace(/\/$/, "");
  // If the base already ends with /api and the path starts with /api,
  // strip the duplicate segment so /api + /api/v1/... becomes /api/v1/...
  if (base.endsWith("/api") && path.startsWith("/api/")) {
    return `${base}${path.slice(4)}`;
  }
  return `${base}${path}`;
}

async function fetchJson(path: string, options: RequestInit = {}) {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };

  const res = await fetch(buildUrl(path), { ...options, headers, credentials: "include" });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  // Auth
  register: (data: { email: string; password: string; name: string }) =>
    fetchJson("/api/v1/auth/register", { method: "POST", body: JSON.stringify(data) }),
  login: (email: string, password: string) =>
    fetchJson("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ username: email, password }),
    }),
  me: () => fetchJson("/api/v1/auth/me") as Promise<{ id: string; email: string; name: string }>,
  logout: () => fetchJson("/api/v1/auth/logout", { method: "POST" }) as Promise<{ ok: boolean }>,
  changePassword: (current_password: string, new_password: string) =>
    fetchJson("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),

  // Families
  createFamily: (name: string) =>
    fetchJson("/api/v1/families", { method: "POST", body: JSON.stringify({ name }) }),
  getFamily: (id: string) => fetchJson(`/api/v1/families/${id}`),
  listFamilies: () => fetchJson("/api/v1/families"),
  updateFamily: (id: string, name: string) =>
    fetchJson(`/api/v1/families/${id}`, { method: "PUT", body: JSON.stringify({ name }) }),
  addChild: (familyId: string, name: string, role: "child" | "teen" | "elder" = "child") =>
    fetchJson(`/api/v1/families/${familyId}/children`, {
      method: "POST",
      body: JSON.stringify({ name, role }),
    }),
  addParent: (familyId: string, data: { name: string; email: string; password: string }) =>
    fetchJson(`/api/v1/families/${familyId}/parents`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  removeParent: (familyId: string, memberId: string) =>
    fetchJson(`/api/v1/families/${familyId}/parents/${memberId}`, { method: "DELETE" }),

  // Shared Policy Profiles
  listFamilyProfiles: (familyId: string) =>
    fetchJson(`/api/v1/families/${familyId}/profiles`) as Promise<PolicyProfile[]>,
  createFamilyProfile: (
    familyId: string,
    data: {
      name: string;
      description?: string | null;
      web_filtering?: WebFilteringSettings;
      web_rules?: SharedWebRule[];
      copy_from_device_id?: string | null;
    }
  ) =>
    fetchJson(`/api/v1/families/${familyId}/profiles`, {
      method: "POST",
      body: JSON.stringify(data),
    }) as Promise<PolicyProfile>,
  updateFamilyProfile: (
    familyId: string,
    profileId: string,
    data: {
      name?: string;
      description?: string | null;
      web_filtering?: WebFilteringSettings;
      web_rules?: SharedWebRule[];
    }
  ) =>
    fetchJson(`/api/v1/families/${familyId}/profiles/${profileId}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }) as Promise<PolicyProfile>,
  deleteFamilyProfile: (familyId: string, profileId: string) =>
    fetchJson(`/api/v1/families/${familyId}/profiles/${profileId}`, { method: "DELETE" }),

  // Family Saved Places (Geofencing)
  listFamilyPlaces: (familyId: string) =>
    fetchJson(`/api/v1/families/${familyId}/places`) as Promise<FamilyPlace[]>,
  createFamilyPlace: (familyId: string, data: FamilyPlacePayload) =>
    fetchJson(`/api/v1/families/${familyId}/places`, {
      method: "POST",
      body: JSON.stringify(data),
    }) as Promise<FamilyPlace>,
  updateFamilyPlace: (familyId: string, placeId: string, data: Partial<FamilyPlacePayload>) =>
    fetchJson(`/api/v1/families/${familyId}/places/${placeId}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }) as Promise<FamilyPlace>,
  deleteFamilyPlace: (familyId: string, placeId: string) =>
    fetchJson(`/api/v1/families/${familyId}/places/${placeId}`, { method: "DELETE" }),

  // Location History & Retention Settings
  getFamilyLocationHistory: (
    familyId: string,
    params?: {
      from_date?: string;
      to_date?: string;
      device_ids?: string[];
      precision?: "all" | "precise" | "approximate" | "check_in" | "ip";
      include_geoip?: boolean;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.from_date) qs.set("from_date", params.from_date);
    if (params?.to_date) qs.set("to_date", params.to_date);
    if (params?.device_ids && params.device_ids.length > 0) qs.set("device_ids", params.device_ids.join(","));
    if (params?.precision) qs.set("precision", params.precision);
    if (params?.include_geoip) qs.set("include_geoip", "true");
    const suffix = qs.toString();
    return fetchJson(`/api/v1/families/${familyId}/locations/history${suffix ? `?${suffix}` : ""}`) as Promise<
      LocationHistoryResponse
    >;
  },
  updateFamilyLocationSettings: (familyId: string, retentionDays: number | null) =>
    fetchJson(`/api/v1/families/${familyId}/location-settings`, {
      method: "PUT",
      body: JSON.stringify({ retention_days: retentionDays }),
    }) as Promise<{ retention_days: number | null }>,
  updateMemberLocationSharing: (
    familyId: string,
    memberId: string,
    locationSharingMode: LocationSharingMode
  ) =>
    fetchJson(`/api/v1/families/${familyId}/members/${memberId}/location-sharing`, {
      method: "PUT",
      body: JSON.stringify({ location_sharing_mode: locationSharingMode }),
    }) as Promise<{ id: string; user_id: string; location_sharing_mode: LocationSharingMode }>,
  clearFamilyLocationHistory: (
    familyId: string,
    params?: { device_id?: string; before_date?: string }
  ) => {
    const qs = new URLSearchParams();
    if (params?.device_id) qs.set("device_id", params.device_id);
    if (params?.before_date) qs.set("before_date", params.before_date);
    const suffix = qs.toString();
    return fetchJson(`/api/v1/families/${familyId}/locations/history${suffix ? `?${suffix}` : ""}`, {
      method: "DELETE",
    }) as Promise<{ deleted: number }>;
  },

  // Devices
  generatePairingCode: (data: {
    family_id: string;
    name: string;
    platform: string;
    child_user_id?: string | null;
    policy_profile_id?: string | null;
  }) => fetchJson("/api/v1/devices/pairing-code", { method: "POST", body: JSON.stringify(data) }),
  assignDeviceProfile: (id: string, policyProfileId: string | null) =>
    fetchJson(`/api/v1/devices/${id}/profile`, {
      method: "PUT",
      body: JSON.stringify({ policy_profile_id: policyProfileId }),
    }),
  getDevice: (id: string) => fetchJson(`/api/v1/devices/${id}`),
  getDevicePolicy: (id: string) => fetchJson(`/api/v1/devices/${id}/policy/parent`),
  updateDevicePolicy: (id: string, policy: Policy) =>
    fetchJson(`/api/v1/devices/${id}/policy`, { method: "PUT", body: JSON.stringify(policy) }),
  pauseDeviceInternet: (id: string, paused: boolean, durationMinutes?: number | null) =>
    fetchJson(`/api/v1/devices/${id}/pause`, {
      method: "POST",
      body: JSON.stringify({
        paused,
        duration_minutes: durationMinutes ?? null,
      }),
    }) as Promise<DevicePauseResponse>,
  getFamilyTimeRequests: (familyId: string, status: "pending" | "all" = "pending") =>
    fetchJson(`/api/v1/families/${familyId}/time-requests?status=${status}`) as Promise<TimeRequest[]>,
  resolveTimeRequest: (
    deviceId: string,
    requestId: string,
    action: "approve" | "deny",
    grantedMinutes?: number | null,
    note?: string | null
  ) =>
    fetchJson(`/api/v1/devices/${deviceId}/time-requests/${requestId}/resolve`, {
      method: "POST",
      body: JSON.stringify({
        action,
        granted_minutes: grantedMinutes ?? null,
        note: note ?? null,
      }),
    }) as Promise<TimeRequest>,
  grantBonusTime: (
    deviceId: string,
    bonusMinutes: number,
    scope: "device" | "app" | "schedule" = "device",
    target?: string | null,
    note?: string | null
  ) =>
    fetchJson(`/api/v1/devices/${deviceId}/bonus-time`, {
      method: "POST",
      body: JSON.stringify({
        scope,
        target: target ?? null,
        bonus_minutes: bonusMinutes,
        note: note ?? null,
      }),
    }) as Promise<BonusTimeGrantResponse>,
  revokeBonusTime: (deviceId: string, grantId: string) =>
    fetchJson(`/api/v1/devices/${deviceId}/bonus-time/${grantId}`, {
      method: "DELETE",
    }) as Promise<{ revoked: boolean; policy_version: number }>,
  getDeviceLocation: (id: string) => fetchJson(`/api/v1/devices/${id}/location`),
  getDeviceGeofences: (id: string) =>
    fetchJson(`/api/v1/devices/${id}/geofences`) as Promise<SavedPlace[]>,
  updateDeviceGeofences: (id: string, places: SavedPlace[]) =>
    fetchJson(`/api/v1/devices/${id}/geofences`, {
      method: "PUT",
      body: JSON.stringify({ places }),
    }) as Promise<SavedPlace[]>,
  searchLocations: (q: string, limit = 5, signal?: AbortSignal) => {
    const params = new URLSearchParams({ q, limit: String(limit) });
    return fetchJson(`/api/v1/geocode/search?${params.toString()}`, { signal }) as Promise<{
      items: GeocodeResult[];
    }>;
  },
  revokeDevice: (id: string) =>
    fetchJson(`/api/v1/devices/${id}/revoke`, { method: "POST" }),
  deleteDevice: (id: string) => fetchJson(`/api/v1/devices/${id}`, { method: "DELETE" }),
  getDeviceUsage: (id: string, fromDate?: string, toDate?: string) => {
    const params = new URLSearchParams();
    if (fromDate) params.set("from_date", fromDate);
    if (toDate) params.set("to_date", toDate);
    const qs = params.toString();
    return fetchJson(`/api/v1/devices/${id}/usage/parent${qs ? `?${qs}` : ""}`) as Promise<
      UsageAppAggregate[]
    >;
  },
  assignDeviceChild: (id: string, childUserId: string | null) =>
    fetchJson(`/api/v1/devices/${id}/child`, {
      method: "PUT",
      body: JSON.stringify({ child_user_id: childUserId }),
    }),

  // Alerts
  listAlerts: (
    familyId: string,
    params?: {
      skip?: number;
      limit?: number;
      category?: string;
      severity?: string;
      device_id?: string;
      confidence_min?: number;
      confidence_max?: number;
      from_date?: string;
      to_date?: string;
      sort_by?: string;
      sort_order?: "asc" | "desc";
      q?: string;
      unacknowledged_only?: boolean;
      bucket?: "safety" | "location" | "blocked" | "all";
    }
  ) => {
    const query = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value !== undefined && value !== null && value !== "") {
          query.set(key, String(value));
        }
      });
    }
    return fetchJson(`/api/v1/families/${familyId}/alerts?${query.toString()}`) as Promise<{
      items: Alert[];
      total: number;
    }>;
  },
  acknowledgeAlert: (familyId: string, alertId: string) =>
    fetchJson(`/api/v1/families/${familyId}/alerts/${alertId}/acknowledge`, { method: "PUT" }),
  bulkAcknowledgeAlerts: (familyId: string, alertIds?: string[]) =>
    fetchJson(`/api/v1/families/${familyId}/alerts/acknowledge`, {
      method: "PUT",
      body: JSON.stringify(alertIds ? { alert_ids: alertIds } : {}),
    }),
  bulkDeleteAlerts: (familyId: string, alertIds?: string[], deleteAll = false) =>
    fetchJson(`/api/v1/families/${familyId}/alerts${deleteAll ? "?delete_all=true" : ""}`, {
      method: "DELETE",
      body: JSON.stringify(alertIds ? { alert_ids: alertIds } : {}),
    }),

  // Usage
  getUsageSummary: (
    familyId: string,
    params?: {
      device_id?: string;
      device_ids?: string;
      child_user_id?: string;
      from_date?: string;
      to_date?: string;
    }
  ) => {
    const query = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value !== undefined && value !== null && value !== "") {
          query.set(key, String(value));
        }
      });
    }
    return fetchJson(`/api/v1/families/${familyId}/usage/summary?${query.toString()}`) as Promise<UsageSummary>;
  },

  listUsage: (
    familyId: string,
    params?: {
      skip?: number;
      limit?: number;
      process_name?: string;
      window_title?: string;
      device_id?: string;
      from_date?: string;
      to_date?: string;
      sort_by?: string;
      sort_order?: "asc" | "desc";
      q?: string;
    }
  ) => {
    const query = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value !== undefined && value !== null && value !== "") {
          query.set(key, String(value));
        }
      });
    }
    return fetchJson(`/api/v1/families/${familyId}/usage?${query.toString()}`) as Promise<{
      items: UsageEntry[];
      total: number;
    }>;
  },

  listUsageApps: (
    familyId: string,
    params?: {
      skip?: number;
      limit?: number;
      device_id?: string;
      device_ids?: string;
      child_user_id?: string;
      from_date?: string;
      to_date?: string;
      sort_by?: string;
      sort_order?: "asc" | "desc";
      q?: string;
    }
  ) => {
    const query = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value !== undefined && value !== null && value !== "") {
          query.set(key, String(value));
        }
      });
    }
    return fetchJson(`/api/v1/families/${familyId}/usage/apps?${query.toString()}`) as Promise<{
      items: UsageAppAggregate[];
      total: number;
    }>;
  },

  // LLM
  getLlmStatus: () => fetchJson("/api/v1/llm/status") as Promise<LlmStatus>,
  testLlmConnection: () =>
    fetchJson("/api/v1/llm/test", { method: "POST" }) as Promise<LlmTestResult>,
  getTrainingFeedbackStats: (familyId?: string) =>
    fetchJson(
      `/api/v1/llm/training-feedback/stats${familyId ? `?family_id=${encodeURIComponent(familyId)}` : ""}`
    ) as Promise<TrainingFeedbackStats>,
  clearTrainingFeedback: (familyId?: string) =>
    fetchJson(
      `/api/v1/llm/training-feedback${familyId ? `?family_id=${encodeURIComponent(familyId)}` : ""}`,
      { method: "DELETE" }
    ) as Promise<{ removed: number }>,
  downloadTrainingFeedbackJsonl: async (familyId?: string, anonymized = false): Promise<void> => {
    const params = new URLSearchParams();
    if (familyId) params.set("family_id", familyId);
    if (anonymized) params.set("anonymized", "true");
    const qs = params.toString();
    const res = await fetch(
      buildUrl(`/api/v1/llm/training-feedback/export${qs ? `?${qs}` : ""}`),
      { credentials: "include" }
    );
    if (!res.ok) {
      throw new Error(`Export failed (${res.status})`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    try {
      const a = document.createElement("a");
      a.href = url;
      a.download = anonymized ? "feedback-anonymized.jsonl" : "feedback.jsonl";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } finally {
      URL.revokeObjectURL(url);
    }
  },

  // Updates
  getLatestUpdate: (platform: "windows" | "android", currentVersion?: string) => {
    const query = new URLSearchParams({ platform });
    if (currentVersion) query.set("current_version", currentVersion);
    return fetchJson(`/api/v1/updates/latest?${query.toString()}`) as Promise<UpdateManifest>;
  },

  // Push Notifications
  getVapidPublicKey: () =>
    fetchJson("/api/v1/notifications/vapid-public-key") as Promise<{ public_key: string }>,
  listPushSubscriptions: () =>
    fetchJson("/api/v1/notifications/subscriptions") as Promise<PushSubscriptionRecord[]>,
  subscribePush: (data: {
    endpoint: string;
    keys: { p256dh: string; auth: string };
    min_severity?: "low" | "medium" | "review" | "high";
    user_agent?: string;
  }) =>
    fetchJson("/api/v1/notifications/subscriptions", {
      method: "POST",
      body: JSON.stringify(data),
    }) as Promise<PushSubscriptionRecord>,
  unsubscribePush: (endpoint: string) =>
    fetchJson(`/api/v1/notifications/subscriptions?endpoint=${encodeURIComponent(endpoint)}`, {
      method: "DELETE",
    }) as Promise<{ removed: boolean }>,
  sendTestPush: () =>
    fetchJson("/api/v1/notifications/test", { method: "POST" }) as Promise<{
      sent: number;
      removed_stale: number;
    }>,
};

export interface PushSubscriptionRecord {
  id: string;
  endpoint: string;
  min_severity: "low" | "medium" | "review" | "high";
  user_agent?: string | null;
  created_at: string;
}

export interface UpdateManifest {
  platform: string;
  latest_version: string;
  min_supported_version: string;
  current_version: string | null;
  update_available: boolean;
  required: boolean;
  download_url: string | null;
  sha256: string | null;
  release_url: string | null;
  release_notes: string | null;
}

export interface LlmStatus {
  enabled: boolean;
  model: string | null;
  supports_vision: boolean;
  training_feedback_logging_enabled?: boolean;
}

export interface TrainingFeedbackStats {
  enabled: boolean;
  total_entries: number;
  false_positives: number;
  true_positives: number;
  wrong_category: number;
  anonymized_entries?: number;
}

export interface LlmTestResult {
  ok: boolean;
  model: string | null;
  latency_ms: number | null;
  error: string | null;
}

export interface PolicyRule {
  type: "app" | "web" | "time" | "location";
  action: "block" | "allow" | "alert";
  target?: string;
  details?: Record<string, unknown>;
}

export interface CategoryRiskSetting {
  enabled: boolean;
  threshold: number | null;
}

export interface MlSettings {
  screen_text_analysis_enabled: boolean;
  scan_mode: string;
  scan_packages: string[];
  scan_interval_seconds: number;
  max_text_length: number;
  pause_on_low_battery: boolean;
  pause_when_screen_off: boolean;
  risk_threshold: number;
  category_settings?: Record<string, CategoryRiskSetting>;
  show_scam_warning_banner?: boolean;
  llm_analysis_enabled?: boolean;
  llm_mode?: "escalate" | "periodic";
  llm_pre_threshold?: number;
  llm_include_screenshot?: boolean;
  llm_suppress_false_positives?: boolean;
  llm_cooldown_seconds?: number;
  auto_update_mode?: "all" | "required_only" | "off";
  ml_model?: "standard" | "keeper_v1";
}

export interface SavedPlace {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
  radius_meters: number;
  notify_on_enter: boolean;
  notify_on_exit: boolean;
}

export interface FamilyPlacePayload {
  name: string;
  latitude: number;
  longitude: number;
  radius_meters: number;
  notify_on_enter: boolean;
  notify_on_exit: boolean;
  apply_to_all_mobile: boolean;
  device_ids: string[];
}

export interface FamilyPlace extends FamilyPlacePayload {
  id: string;
  family_id: string;
  assigned_device_ids: string[];
  updated_at?: string | null;
}

export interface GeocodeResult {
  name: string;
  display_name: string;
  latitude: number;
  longitude: number;
}

export interface ChildCheckInResponse {
  received: boolean;
  alert_id: string;
  matched_place?: string | null;
  summary: string;
}

export interface WebFilteringSettings {
  enabled: boolean;
  dns_profile: "off" | "malware" | "family" | "clean";
  blocked_categories: string[];
  safesearch_enabled: boolean;
  youtube_restricted_mode: "off" | "moderate" | "strict";
  block_doh_bypass: boolean;
  friendly_block_alerts: boolean;
  local_dns_server?: string | null;
}

export interface ProtectionStatus {
  web_shield: "active" | "off" | "error" | "unknown";
  accessibility?: "active" | "off" | "unknown";
  notification_listener?: "active" | "off" | "unknown";
  private_dns_conflict?: boolean;
  private_dns_mode?: string | null;
  always_on_vpn?: boolean;
  browser_doh_locked?: boolean;
  nrpt_active?: boolean;
  parent_pin_set?: boolean;
  location_services?: "active" | "off" | "no_permission" | "unknown";
  updated_at?: string | null;
}

export interface SharedWebRule {
  host: string;
  action: "block" | "allow";
  details?: Record<string, unknown>;
}

export interface PolicyProfile {
  id: string;
  family_id: string;
  name: string;
  description?: string | null;
  web_filtering: WebFilteringSettings;
  web_rules: SharedWebRule[];
  device_count: number;
  device_ids: string[];
  updated_at?: string | null;
}

export interface ScheduleRoutine {
  id: string;
  name: string;
  enabled: boolean;
  days_of_week: number[];
  start_time: string;
  end_time: string;
  mode: "pause_internet" | "block_selected" | "allow_only";
  blocked_apps: string[];
  allowed_apps: string[];
  blocked_categories: string[];
  blocked_domains: string[];
}

export interface AppDailyLimit {
  target: string;
  daily_minutes: number;
}

export interface TimeGrant {
  id: string;
  scope: "device" | "app" | "schedule";
  target: string | null;
  bonus_minutes: number;
  granted_at: string;
  expires_at: string;
  note: string | null;
}

export interface ScreenTimeSettings {
  internet_paused: boolean;
  pause_until: string | null;
  daily_limit_minutes: number | null;
  app_limits: AppDailyLimit[];
  schedules: ScheduleRoutine[];
  allow_time_requests?: boolean;
  time_grants?: TimeGrant[];
}

export interface TimeRequest {
  id: string;
  device_id: string;
  device_name: string | null;
  family_id: string;
  scope: "device" | "app" | "schedule";
  target: string | null;
  requested_minutes: number;
  granted_minutes: number | null;
  reason: string | null;
  status: "pending" | "approved" | "denied" | "expired";
  parent_note: string | null;
  created_at: string;
  resolved_at: string | null;
  resolved_by_user_id: string | null;
}

export interface BonusTimeGrantResponse {
  device_id: string;
  grant: TimeGrant;
  policy_version: number;
}

export interface DevicePauseResponse {
  device_id: string;
  internet_paused: boolean;
  pause_until: string | null;
  policy_version: number;
}

export interface LocationSettings {
  high_detail_trail: boolean;
}

export interface LocationHistoryPoint {
  id: string;
  latitude: number;
  longitude: number;
  timestamp: string;
  source: string;
  precision: string;
  accuracy_meters?: number | null;
  place_name?: string | null;
  note?: string | null;
}

export interface LocationHistoryStop {
  id: string;
  device_id: string;
  latitude: number;
  longitude: number;
  place_name?: string | null;
  started_at: string;
  ended_at: string;
  duration_seconds: number;
  point_count: number;
  has_check_in: boolean;
  check_in_notes: string[];
}

export interface LocationHistorySummary {
  total_distance_meters: number;
  stop_count: number;
  point_count: number;
  moving_seconds: number;
}

export interface DeviceLocationHistory {
  device_id: string;
  device_name: string;
  person_name?: string | null;
  platform: string;
  points: LocationHistoryPoint[];
  stops: LocationHistoryStop[];
  summary: LocationHistorySummary;
}

export interface LocationHistoryResponse {
  retention_days: number | null;
  from_date: string;
  to_date: string;
  devices: DeviceLocationHistory[];
  places: SavedPlace[];
}

export interface Policy {
  version: number;
  rules: PolicyRule[];
  app_rules: Record<string, unknown>[];
  web_rules: Record<string, unknown>[];
  time_rules: Record<string, unknown>[];
  location_rules?: Record<string, unknown>[];
  ml_settings: MlSettings;
  web_filtering?: WebFilteringSettings;
  screen_time?: ScreenTimeSettings;
  location_settings?: LocationSettings;
  policy_profile_id?: string | null;
  override_shared_web_filtering?: boolean;
  policy_profile?: PolicyProfile | null;
}

export type LocationSharingMode = "off" | "live_only" | "live_and_history";

export interface Family {
  id: string;
  name: string;
  location_history_retention_days?: number | null;
  members: {
    id: string;
    user_id: string;
    role: string;
    name: string;
    email: string;
    location_sharing_mode?: LocationSharingMode;
  }[];
  devices: {
    id: string;
    name: string;
    platform: string;
    app_version?: string | null;
    child_user_id?: string;
    policy_profile_id?: string | null;
    policy_profile_name?: string | null;
    is_paired?: boolean;
    last_check_in?: string;
    protection_status?: ProtectionStatus | null;
    internet_paused?: boolean;
    pause_until?: string | null;
    active_time_grants?: TimeGrant[];
    last_location?: {
      latitude: number;
      longitude: number;
      updated_at: string;
      source?: string | null;
      precision?: string | null;
      accuracy_meters?: number | null;
    };
  }[];
}

export interface Alert {
  id: string;
  category: string;
  severity: string;
  summary: string;
  app_name?: string | null;
  details?: string | null;
  llm_triaged?: boolean;
  local_override?: boolean;
  confidence: number | null;
  created_at: string;
  device_id: string;
  acknowledged_at?: string | null;
}

export interface UsageEntry {
  id: string;
  device_id: string;
  device_name: string;
  process_name: string;
  display_name?: string | null;
  window_title: string | null;
  started_at: string;
  duration_seconds: number;
  created_at: string;
}

export interface UsageAppAggregate {
  process_name: string;
  display_name?: string | null;
  total_seconds: number;
  sessions: number;
}

export interface UsageSummary {
  total_seconds: number;
  total_sessions: number;
  top_apps: { process_name: string; total_seconds: number; sessions: number }[];
  daily_totals: { date: string; total_seconds: number }[];
  device_totals: { device_id: string; device_name: string; total_seconds: number; sessions: number }[];
}
