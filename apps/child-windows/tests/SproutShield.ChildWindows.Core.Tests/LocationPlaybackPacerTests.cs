using System.Collections.Generic;
using SproutShield.ChildWindows.Core;
using Xunit;

namespace SproutShield.ChildWindows.Core.Tests;

public class LocationPlaybackPacerTests
{
    [Fact]
    public void AdvanceProgress_MovesAtEvenPaceAcrossUnevenTimeGaps()
    {
        var timestamps = new List<long> { 0L, 6L * 3600_000L, 6L * 3600_000L + 60_000L };
        var ticksPerSegment = 1000 / LocationPlaybackPacer.TickMs;
        var progress = 0.0;

        for (var i = 0; i < ticksPerSegment; i++)
        {
            var (next, finished) = LocationPlaybackPacer.AdvanceProgress(progress, timestamps.Count - 1, speed: 1);
            Assert.False(finished);
            progress = next;
        }

        Assert.Equal(1.0, progress, precision: 6);
        Assert.Equal(timestamps[1], LocationPlaybackPacer.TimestampAtProgress(timestamps, progress));

        var finishedAtEnd = false;
        for (var i = 0; i < ticksPerSegment; i++)
        {
            var (next, finished) = LocationPlaybackPacer.AdvanceProgress(progress, timestamps.Count - 1, speed: 1);
            progress = next;
            finishedAtEnd = finished;
        }

        Assert.True(finishedAtEnd);
        Assert.Equal(2.0, progress, precision: 6);
        Assert.Equal(timestamps[2], LocationPlaybackPacer.TimestampAtProgress(timestamps, progress));
    }

    [Fact]
    public void TimestampAndProgress_RoundTripAndClamp()
    {
        var timestamps = new List<long> { 1000L, 11000L, 12000L };
        Assert.Equal(1000L, LocationPlaybackPacer.TimestampAtProgress(timestamps, -1.0));
        Assert.Equal(6000L, LocationPlaybackPacer.TimestampAtProgress(timestamps, 0.5));
        Assert.Equal(11500L, LocationPlaybackPacer.TimestampAtProgress(timestamps, 1.5));
        Assert.Equal(12000L, LocationPlaybackPacer.TimestampAtProgress(timestamps, 5.0));

        Assert.Equal(0.0, LocationPlaybackPacer.ProgressFromTimestamp(timestamps, 500L), precision: 6);
        Assert.Equal(0.5, LocationPlaybackPacer.ProgressFromTimestamp(timestamps, 6000L), precision: 6);
        Assert.Equal(1.5, LocationPlaybackPacer.ProgressFromTimestamp(timestamps, 11500L), precision: 6);
        Assert.Equal(2.0, LocationPlaybackPacer.ProgressFromTimestamp(timestamps, 20000L), precision: 6);
    }

    [Fact]
    public void AdvanceProgress_ScalesWithSpeedAndClampsAtMaxIndex()
    {
        var (pHalf, finHalf) = LocationPlaybackPacer.AdvanceProgress(0.0, maxIndex: 3, speed: 0.5);
        Assert.False(finHalf);
        Assert.Equal(0.025, pHalf, precision: 6);

        var (p2x, fin2x) = LocationPlaybackPacer.AdvanceProgress(0.0, maxIndex: 3, speed: 2.0);
        Assert.False(fin2x);
        Assert.Equal(0.10, p2x, precision: 6);

        var (p10x, fin10x) = LocationPlaybackPacer.AdvanceProgress(2.8, maxIndex: 3, speed: 10.0);
        Assert.True(fin10x);
        Assert.Equal(3.0, p10x, precision: 6);
    }

    [Fact]
    public void GetAdjacentIndices_HandlesIntegerAndFractionalProgress()
    {
        Assert.Equal((null, 1), LocationPlaybackPacer.GetAdjacentIndices(0.0, 3));
        Assert.Equal((0, 1), LocationPlaybackPacer.GetAdjacentIndices(0.4, 3));
        Assert.Equal((0, 2), LocationPlaybackPacer.GetAdjacentIndices(1.0, 3));
        Assert.Equal((2, null), LocationPlaybackPacer.GetAdjacentIndices(3.0, 3));
    }

    [Fact]
    public void BuildStepTimestamps_CollapsesStationaryRunsWhilePreservingArrivalDepartureCheckInAndMovingPoints()
    {
        var points = new List<(double, double, long, bool)>
        {
            (51.50000, -0.10000, 1000L, false),
            (51.50002, -0.10002, 2000L, false),
            (51.50003, -0.10001, 3000L, true),
            (51.50004, -0.10002, 4000L, false),
            (51.50004, -0.10003, 5000L, false),
            (51.50300, -0.10000, 6000L, false),
        };

        var steps = LocationPlaybackPacer.BuildStepTimestamps(new[] { points });
        Assert.Equal(new List<long> { 1000L, 3000L, 5000L, 6000L }, steps);
    }

    [Fact]
    public void FormatDistance_FormatsKmAndMilesCorrectly()
    {
        Assert.Equal("450 m", LocationPlaybackPacer.FormatDistance(450.0, DistanceUnit.Km));
        Assert.Equal("2.5 km", LocationPlaybackPacer.FormatDistance(2500.0, DistanceUnit.Km));
        Assert.Equal("328 ft", LocationPlaybackPacer.FormatDistance(100.0, DistanceUnit.Mi));
        Assert.Equal("1.0 mi", LocationPlaybackPacer.FormatDistance(1609.344, DistanceUnit.Mi));
    }
}
