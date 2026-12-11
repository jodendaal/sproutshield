using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

public sealed class LocationHistoryPoint
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("timestamp")]
    public string Timestamp { get; set; } = string.Empty;

    [JsonPropertyName("source")]
    public string Source { get; set; } = "gps";

    [JsonPropertyName("precision")]
    public string Precision { get; set; } = "unknown";

    [JsonPropertyName("accuracy_meters")]
    public double? AccuracyMeters { get; set; }

    [JsonPropertyName("place_name")]
    public string? PlaceName { get; set; }

    [JsonPropertyName("note")]
    public string? Note { get; set; }
}

public sealed class LocationHistoryStop
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("device_id")]
    public string DeviceId { get; set; } = string.Empty;

    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("place_name")]
    public string? PlaceName { get; set; }

    [JsonPropertyName("started_at")]
    public string StartedAt { get; set; } = string.Empty;

    [JsonPropertyName("ended_at")]
    public string EndedAt { get; set; } = string.Empty;

    [JsonPropertyName("duration_seconds")]
    public int DurationSeconds { get; set; }

    [JsonPropertyName("point_count")]
    public int PointCount { get; set; }

    [JsonPropertyName("has_check_in")]
    public bool HasCheckIn { get; set; }

    [JsonPropertyName("check_in_notes")]
    public List<string> CheckInNotes { get; set; } = new();
}

public sealed class LocationHistorySummary
{
    [JsonPropertyName("total_distance_meters")]
    public double TotalDistanceMeters { get; set; }

    [JsonPropertyName("stop_count")]
    public int StopCount { get; set; }

    [JsonPropertyName("point_count")]
    public int PointCount { get; set; }

    [JsonPropertyName("moving_seconds")]
    public int MovingSeconds { get; set; }
}

public sealed class DeviceLocationHistory
{
    [JsonPropertyName("device_id")]
    public string DeviceId { get; set; } = string.Empty;

    [JsonPropertyName("device_name")]
    public string DeviceName { get; set; } = string.Empty;

    [JsonPropertyName("person_id")]
    public string? PersonId { get; set; }

    [JsonPropertyName("person_name")]
    public string? PersonName { get; set; }

    [JsonPropertyName("is_self")]
    public bool IsSelf { get; set; }

    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "android";

    [JsonPropertyName("points")]
    public List<LocationHistoryPoint> Points { get; set; } = new();

    [JsonPropertyName("stops")]
    public List<LocationHistoryStop> Stops { get; set; } = new();

    [JsonPropertyName("summary")]
    public LocationHistorySummary Summary { get; set; } = new();
}

public sealed class LocationSavedPlace
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("radius_meters")]
    public double RadiusMeters { get; set; } = 150.0;
}

public sealed class LocationHistoryResponse
{
    [JsonPropertyName("retention_days")]
    public int? RetentionDays { get; set; }

    [JsonPropertyName("from_date")]
    public string FromDate { get; set; } = string.Empty;

    [JsonPropertyName("to_date")]
    public string ToDate { get; set; } = string.Empty;

    [JsonPropertyName("devices")]
    public List<DeviceLocationHistory> Devices { get; set; } = new();

    [JsonPropertyName("places")]
    public List<LocationSavedPlace> Places { get; set; } = new();
}

public sealed class FamilyMemberLocationDevice
{
    [JsonPropertyName("device_id")]
    public string DeviceId { get; set; } = string.Empty;

    [JsonPropertyName("device_name")]
    public string DeviceName { get; set; } = string.Empty;

    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "android";

    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("updated_at")]
    public string UpdatedAt { get; set; } = string.Empty;

    [JsonPropertyName("source")]
    public string? Source { get; set; }

    [JsonPropertyName("precision")]
    public string Precision { get; set; } = "unknown";

    [JsonPropertyName("accuracy_meters")]
    public double? AccuracyMeters { get; set; }

    [JsonPropertyName("place_name")]
    public string? PlaceName { get; set; }
}

public sealed class FamilyMemberLiveLocation
{
    [JsonPropertyName("member_id")]
    public string MemberId { get; set; } = string.Empty;

    [JsonPropertyName("user_id")]
    public string UserId { get; set; } = string.Empty;

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("role")]
    public string Role { get; set; } = string.Empty;

    [JsonPropertyName("location_sharing_mode")]
    public string LocationSharingMode { get; set; } = "off";

    [JsonPropertyName("is_self")]
    public bool IsSelf { get; set; }

    [JsonPropertyName("devices")]
    public List<FamilyMemberLocationDevice> Devices { get; set; } = new();
}

public sealed class FamilyLiveLocationsResponse
{
    [JsonPropertyName("members")]
    public List<FamilyMemberLiveLocation> Members { get; set; } = new();

    [JsonPropertyName("places")]
    public List<LocationSavedPlace> Places { get; set; } = new();
}

public static class FamilyLocationHelper
{
    public static bool IsDesktopPlatform(string? platform)
    {
        return (platform ?? string.Empty).Trim().ToLowerInvariant() switch
        {
            "windows" or "macos" or "linux" or "desktop" => true,
            _ => false,
        };
    }

    public static FamilyMemberLocationDevice? SelectPrimaryDevice(
        IEnumerable<FamilyMemberLocationDevice> devices,
        bool showDesktops)
    {
        var candidates = showDesktops
            ? devices
            : devices.Where(d => !IsDesktopPlatform(d.Platform));

        FamilyMemberLocationDevice? best = null;
        DateTimeOffset bestTs = DateTimeOffset.MinValue;
        foreach (var dev in candidates)
        {
            var ts = DateTimeOffset.TryParse(dev.UpdatedAt, out var parsed)
                ? parsed
                : DateTimeOffset.MinValue;
            if (best is null || ts > bestTs)
            {
                best = dev;
                bestTs = ts;
            }
        }
        return best;
    }

    public static string GetHistoryPersonKey(DeviceLocationHistory device)
    {
        if (!string.IsNullOrWhiteSpace(device.PersonId)) return device.PersonId!;
        if (!string.IsNullOrWhiteSpace(device.PersonName)) return device.PersonName!;
        return device.DeviceId;
    }

    public static List<(string PersonKey, string Label, bool IsSelf)> GetHistoryPeople(
        IEnumerable<DeviceLocationHistory> devices,
        string? currentDeviceId = null)
    {
        var map = new Dictionary<string, (string Label, bool IsSelf)>(StringComparer.Ordinal);
        foreach (var d in devices)
        {
            var key = GetHistoryPersonKey(d);
            var isSelf = d.IsSelf || (!string.IsNullOrEmpty(currentDeviceId) && d.DeviceId == currentDeviceId);
            var baseName = !string.IsNullOrWhiteSpace(d.PersonName) ? d.PersonName! : d.DeviceName;
            var label = isSelf ? "You" : baseName;
            if (map.TryGetValue(key, out var existing))
            {
                if (isSelf && !existing.IsSelf)
                    map[key] = ("You", true);
            }
            else
            {
                map[key] = (label, isSelf);
            }
        }

        return map
            .Select(kvp => (PersonKey: kvp.Key, kvp.Value.Label, kvp.Value.IsSelf))
            .OrderByDescending(x => x.IsSelf)
            .ThenBy(x => x.Label, StringComparer.OrdinalIgnoreCase)
            .ToList();
    }

    public static List<DeviceLocationHistory> ResolveVisibleHistoryDevices(
        IEnumerable<DeviceLocationHistory> devices,
        ISet<string>? selectedPersonKeys,
        string? currentDeviceId = null)
    {
        var list = devices.ToList();
        if (selectedPersonKeys is null)
        {
            var selfDevices = list
                .Where(d => d.IsSelf || (!string.IsNullOrEmpty(currentDeviceId) && d.DeviceId == currentDeviceId))
                .ToList();
            return selfDevices.Count > 0 ? selfDevices : list;
        }

        return list
            .Where(d => selectedPersonKeys.Contains(GetHistoryPersonKey(d)))
            .ToList();
    }
}
