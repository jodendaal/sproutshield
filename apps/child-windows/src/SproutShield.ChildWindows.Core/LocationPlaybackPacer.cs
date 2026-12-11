using System;
using System.Collections.Generic;

namespace SproutShield.ChildWindows.Core;

/// <summary>
/// Drives even-paced point-to-point location history playback in segment-index space.
/// </summary>
public static class LocationPlaybackPacer
{
    public const int TickMs = 50;
    public const double SegmentsPerSecondAt1x = 1.0;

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
