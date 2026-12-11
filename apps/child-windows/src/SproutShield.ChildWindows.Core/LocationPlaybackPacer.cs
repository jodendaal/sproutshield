using System;
using System.Collections.Generic;
using System.Globalization;

namespace SproutShield.ChildWindows.Core;

public enum DistanceUnit
{
    Km,
    Mi
}

/// <summary>
/// Drives even-paced point-to-point location history playback in segment-index space.
/// </summary>
public static class LocationPlaybackPacer
{
    public const int TickMs = 50;
    public const double SegmentsPerSecondAt1x = 1.0;
    public const double StationaryRadiusMeters = 25.0;
    private const double MetersPerMile = 1609.344;
    private const double FeetPerMeter = 3.28084;

    public static string FormatDistance(double meters, DistanceUnit unit)
    {
        var safeMeters = double.IsFinite(meters) && meters > 0 ? meters : 0.0;
        if (unit == DistanceUnit.Mi)
        {
            var miles = safeMeters / MetersPerMile;
            if (miles >= 0.1)
            {
                return $"{miles.ToString("0.0", CultureInfo.InvariantCulture)} mi";
            }
            return $"{Math.Round(safeMeters * FeetPerMeter).ToString("0", CultureInfo.InvariantCulture)} ft";
        }

        if (safeMeters >= 1000.0)
        {
            return $"{(safeMeters / 1000.0).ToString("0.0", CultureInfo.InvariantCulture)} km";
        }
        return $"{Math.Round(safeMeters).ToString("0", CultureInfo.InvariantCulture)} m";
    }

    private static double HaversineMeters(double lat1, double lon1, double lat2, double lon2)
    {
        const double r = 6_371_000.0;
        var dLat = (lat2 - lat1) * Math.PI / 180.0;
        var dLon = (lon2 - lon1) * Math.PI / 180.0;
        var sinLat = Math.Sin(dLat / 2.0);
        var sinLon = Math.Sin(dLon / 2.0);
        var a = sinLat * sinLat +
                Math.Cos(lat1 * Math.PI / 180.0) * Math.Cos(lat2 * Math.PI / 180.0) * sinLon * sinLon;
        return 2.0 * r * Math.Atan2(Math.Sqrt(a), Math.Sqrt(Math.Max(0.0, 1.0 - a)));
    }

    public static List<long> BuildStepTimestamps(
        IEnumerable<IEnumerable<(double Latitude, double Longitude, long TimestampMs, bool IsCheckIn)>> devicePointStreams,
        double stationaryRadiusMeters = StationaryRadiusMeters)
    {
        var timestampSet = new HashSet<long>();
        foreach (var stream in devicePointStreams)
        {
            var valid = new List<(double Latitude, double Longitude, long TimestampMs, bool IsCheckIn)>();
            foreach (var pt in stream)
            {
                if (pt.TimestampMs > 0)
                {
                    valid.Add(pt);
                }
            }

            if (valid.Count == 0) continue;

            var lastKept = valid[0];
            timestampSet.Add(lastKept.TimestampMs);

            for (var i = 1; i < valid.Count; i++)
            {
                var curr = valid[i];
                var isLast = i == valid.Count - 1;
                var distFromLast = HaversineMeters(lastKept.Latitude, lastKept.Longitude, curr.Latitude, curr.Longitude);
                var hasNext = !isLast;
                var nextMovesAway = hasNext &&
                    HaversineMeters(lastKept.Latitude, lastKept.Longitude, valid[i + 1].Latitude, valid[i + 1].Longitude) >= stationaryRadiusMeters;

                if (isLast || curr.IsCheckIn || distFromLast >= stationaryRadiusMeters || nextMovesAway)
                {
                    timestampSet.Add(curr.TimestampMs);
                    lastKept = curr;
                }
            }
        }

        var sorted = new List<long>(timestampSet);
        sorted.Sort();
        return sorted;
    }

    public static long TimestampAtProgress(IReadOnlyList<long> stepTimestamps, double progress)
    {
        if (stepTimestamps.Count == 0) return 0L;
        var maxIndex = stepTimestamps.Count - 1;
        if (maxIndex <= 0) return stepTimestamps[0];

        var clamped = Math.Clamp(progress, 0.0, maxIndex);
        var idx = (int)Math.Floor(clamped);
        if (idx >= maxIndex)
        {
            return stepTimestamps[maxIndex];
        }

        var frac = clamped - idx;
        var t0 = stepTimestamps[idx];
        var t1 = stepTimestamps[idx + 1];
        return t0 + (long)Math.Round((t1 - t0) * frac);
    }

    public static double ProgressFromTimestamp(IReadOnlyList<long> stepTimestamps, long timestampMs)
    {
        if (stepTimestamps.Count <= 1) return 0.0;
        var maxIndex = stepTimestamps.Count - 1;
        if (timestampMs <= stepTimestamps[0]) return 0.0;
        if (timestampMs >= stepTimestamps[maxIndex]) return maxIndex;

        var lo = 0;
        var hi = maxIndex;
        while (lo + 1 < hi)
        {
            var mid = (lo + hi) >> 1;
            if (stepTimestamps[mid] <= timestampMs) lo = mid;
            else hi = mid;
        }

        var t0 = stepTimestamps[lo];
        var t1 = stepTimestamps[lo + 1];
        var span = Math.Max(1L, t1 - t0);
        return lo + (double)(timestampMs - t0) / span;
    }

    public static (double Progress, bool Finished) AdvanceProgress(
        double currentProgress,
        int maxIndex,
        double speed,
        int tickMs = TickMs,
        double segmentsPerSecondAt1x = SegmentsPerSecondAt1x)
    {
        if (maxIndex <= 0)
        {
            return (0.0, true);
        }

        var delta = (tickMs / 1000.0) * segmentsPerSecondAt1x * Math.Max(0.1, speed);
        var next = currentProgress + delta;
        if (next >= maxIndex)
        {
            return (maxIndex, true);
        }

        return (Math.Max(0.0, next), false);
    }

    public static (int? PrevIndex, int? NextIndex) GetAdjacentIndices(double progress, int maxIndex)
    {
        if (maxIndex <= 0)
        {
            return (null, null);
        }

        var clamped = Math.Clamp(progress, 0.0, maxIndex);
        const double eps = 1e-6;
        int? prevIndex = clamped <= eps ? null : Math.Max(0, (int)Math.Ceiling(clamped - eps) - 1);
        int? nextIndex = clamped >= maxIndex - eps ? null : Math.Min(maxIndex, (int)Math.Floor(clamped + eps) + 1);
        return (prevIndex, nextIndex);
    }
}
