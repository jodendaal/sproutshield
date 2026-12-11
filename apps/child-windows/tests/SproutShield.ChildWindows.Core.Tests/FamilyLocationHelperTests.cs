using System.Collections.Generic;
using SproutShield.ChildWindows.Core.Models;
using Xunit;

namespace SproutShield.ChildWindows.Core.Tests;

public class FamilyLocationHelperTests
{
    [Fact]
    public void SelectPrimaryDevice_FiltersDesktopsByDefaultAndPicksMostRecent()
    {
        var olderPhone = new FamilyMemberLocationDevice
        {
            DeviceId = "phone-1",
            DeviceName = "Pixel",
            Platform = "android",
            Latitude = 51.5,
            Longitude = -0.1,
            UpdatedAt = "2026-12-11T10:00:00Z",
        };
        var newerPhone = new FamilyMemberLocationDevice
        {
            DeviceId = "phone-2",
            DeviceName = "Pixel 9",
            Platform = "android",
            Latitude = 51.51,
            Longitude = -0.11,
            UpdatedAt = "2026-12-11T11:00:00Z",
        };
        var newerDesktop = new FamilyMemberLocationDevice
        {
            DeviceId = "pc-1",
            DeviceName = "Home PC",
            Platform = "windows",
            Latitude = 51.52,
            Longitude = -0.12,
            UpdatedAt = "2026-12-11T12:00:00Z",
        };

        var devices = new List<FamilyMemberLocationDevice> { olderPhone, newerDesktop, newerPhone };

        var mobileOnly = FamilyLocationHelper.SelectPrimaryDevice(devices, showDesktops: false);
        Assert.NotNull(mobileOnly);
        Assert.Equal("phone-2", mobileOnly!.DeviceId);

        var withDesktops = FamilyLocationHelper.SelectPrimaryDevice(devices, showDesktops: true);
        Assert.NotNull(withDesktops);
        Assert.Equal("pc-1", withDesktops!.DeviceId);

        var desktopOnlyHidden = FamilyLocationHelper.SelectPrimaryDevice(new[] { newerDesktop }, showDesktops: false);
        Assert.Null(desktopOnlyHidden);
    }
}
