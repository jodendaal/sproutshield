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

    [Fact]
    public void ResolveVisibleHistoryDevices_DefaultsToSelfAndSupportsMultiSelect()
    {
        var selfPhone = new DeviceLocationHistory
        {
            DeviceId = "dev-self",
            DeviceName = "Justim Phone",
            PersonId = "user-self",
            PersonName = "Justim",
            IsSelf = true,
        };
        var momPhone = new DeviceLocationHistory
        {
            DeviceId = "dev-mom",
            DeviceName = "Joanna Phone",
            PersonId = "user-mom",
            PersonName = "Joanna",
            IsSelf = false,
        };
        var kidPhone = new DeviceLocationHistory
        {
            DeviceId = "dev-kid",
            DeviceName = "Zac Phone",
            PersonId = "user-kid",
            PersonName = "Zac",
            IsSelf = false,
        };

        var all = new List<DeviceLocationHistory> { selfPhone, momPhone, kidPhone };

        // Default (null selection) -> only self
        var defaultVisible = FamilyLocationHelper.ResolveVisibleHistoryDevices(all, null);
        Assert.Single(defaultVisible);
        Assert.Equal("dev-self", defaultVisible[0].DeviceId);

        // Multi-select self + Joanna
        var multi = FamilyLocationHelper.ResolveVisibleHistoryDevices(
            all,
            new HashSet<string> { "user-self", "user-mom" });
        Assert.Equal(2, multi.Count);
        Assert.Contains(multi, d => d.DeviceId == "dev-self");
        Assert.Contains(multi, d => d.DeviceId == "dev-mom");

        // Select only Zac
        var kidOnly = FamilyLocationHelper.ResolveVisibleHistoryDevices(
            all,
            new HashSet<string> { "user-kid" });
        Assert.Single(kidOnly);
        Assert.Equal("dev-kid", kidOnly[0].DeviceId);
    }
}
