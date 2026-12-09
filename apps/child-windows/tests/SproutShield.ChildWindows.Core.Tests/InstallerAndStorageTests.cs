using SproutShield.ChildWindows.Core.Configuration;

namespace SproutShield.ChildWindows.Core.Tests;

public class InstallerAndStorageTests
{
    [Fact]
    public void WebViewResolver_UsesLocalAppData_WhenNotElevated()
    {
        var root = Path.Combine(Path.GetTempPath(), $"ss-wv-test-{Guid.NewGuid():N}");
        var localAppData = Path.Combine(root, "local");
        var sharedBaseDir = Path.Combine(root, "shared");
        var tempDir = Path.Combine(root, "temp");

        try
        {
            var resolved = WebViewDataDirectoryResolver.Resolve(
                isElevated: false,
                localAppData: localAppData,
                sharedBaseDir: sharedBaseDir,
                tempDir: tempDir,
                userName: "alex");

            Assert.Equal(Path.Combine(localAppData, "SproutShield", "WebView2"), resolved);
            Assert.True(Directory.Exists(resolved));
        }
        finally
        {
            TryDeleteDirectory(root);
        }
    }

    [Fact]
    public void WebViewResolver_SkipsLocalAppDataAndUsesSharedElevatedDir_WhenElevated()
    {
        var root = Path.Combine(Path.GetTempPath(), $"ss-wv-test-{Guid.NewGuid():N}");
        var localAppData = Path.Combine(root, "local");
        var sharedBaseDir = Path.Combine(root, "shared");
        var tempDir = Path.Combine(root, "temp");

        try
        {
            var resolved = WebViewDataDirectoryResolver.Resolve(
                isElevated: true,
                localAppData: localAppData,
                sharedBaseDir: sharedBaseDir,
                tempDir: tempDir,
                userName: "justi");

            Assert.Equal(Path.Combine(sharedBaseDir, "WebView2", "elevated"), resolved);
            Assert.False(Directory.Exists(Path.Combine(localAppData, "SproutShield", "WebView2")));
        }
        finally
        {
            TryDeleteDirectory(root);
        }
    }

    [Fact]
    public void WebViewResolver_FallsBackWhenPrimaryCandidateIsUnwritable()
    {
        var root = Path.Combine(Path.GetTempPath(), $"ss-wv-test-{Guid.NewGuid():N}");
        var localAppData = Path.Combine(root, "local-file-blocker");
        var sharedBaseDir = Path.Combine(root, "shared");
        var tempDir = Path.Combine(root, "temp");

        try
        {
            Directory.CreateDirectory(root);
            // Creating a regular file at localAppData prevents Directory.CreateDirectory beneath it.
            File.WriteAllText(localAppData, "blocker");

            var resolved = WebViewDataDirectoryResolver.Resolve(
                isElevated: false,
                localAppData: localAppData,
                sharedBaseDir: sharedBaseDir,
                tempDir: tempDir,
                userName: "alex");

            Assert.Equal(Path.Combine(sharedBaseDir, "WebView2", "alex"), resolved);
        }
        finally
        {
            TryDeleteDirectory(root);
        }
    }

    [Fact]
    public void TryReadSharedServerUrl_ReturnsConfiguredUrl()
    {
        var path = Path.Combine(Path.GetTempPath(), $"ss-settings-{Guid.NewGuid():N}.json");
        try
        {
            File.WriteAllText(path, """{"ServerUrl": "https://family.example.com"}""");
            Assert.Equal("https://family.example.com", SharedStoragePaths.TryReadSharedServerUrl(path));
        }
        finally
        {
            TryDeleteFile(path);
        }
    }

    [Theory]
    [InlineData(null)]
    [InlineData("{not-json")]
    [InlineData("""{"ServerUrl": ""}""")]
    [InlineData("""{"ServerUrl": "http://localhost:8000"}""")]
    [InlineData("""{"ServerUrl": "HTTP://LOCALHOST:8000/"}""")]
    public void TryReadSharedServerUrl_ReturnsNull_ForMissingInvalidOrDefault(string? contents)
    {
        var path = Path.Combine(Path.GetTempPath(), $"ss-settings-{Guid.NewGuid():N}.json");
        try
        {
            if (contents is not null)
                File.WriteAllText(path, contents);

            Assert.Null(SharedStoragePaths.TryReadSharedServerUrl(path));
        }
        finally
        {
            TryDeleteFile(path);
        }
    }

    private static void TryDeleteDirectory(string path)
    {
        try
        {
            if (Directory.Exists(path))
                Directory.Delete(path, recursive: true);
        }
        catch
        {
            // Best-effort test cleanup.
        }
    }

    private static void TryDeleteFile(string path)
    {
        try
        {
            if (File.Exists(path))
                File.Delete(path);
        }
        catch
        {
            // Best-effort test cleanup.
        }
    }
}
