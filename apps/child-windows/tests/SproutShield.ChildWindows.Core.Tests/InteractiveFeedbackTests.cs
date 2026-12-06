using SproutShield.ChildWindows.Tray;

namespace SproutShield.ChildWindows.Core.Tests;

public sealed class InteractiveFeedbackTests : IDisposable
{
    private readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory();

    [Fact]
    public void InteractiveOnly_PromptsForReportedAlerts_AndPersistsOnlyTheRatedEntry()
    {
        var settings = new TraySettingsStore(Path.Combine(_directory.FullName, "settings.json"));
        settings.Save(new TraySettings());
        var log = new DebugLogService(settings, _directory.FullName);
        var prompts = new List<DebugLogEntry>();
        void Report(string text, bool sent) => log.Log("test", text, "scams", "review", .9f, 2, sent);

        log.AlertForReview += prompts.Add;
        Report("suppressed", false);
        Report("first alert", true);
        Report("second alert", true);
        Report(" FIRST \r\n alert ", true);
        log.AlertForReview -= prompts.Add;
        Report("mode disabled", true);

        Assert.Equal(new[] { "first alert", "second alert" }, prompts.Select(p => p.FullText));
        Assert.Empty(log.Entries);
        Assert.False(File.Exists(Path.Combine(_directory.FullName, "debug.log")));
        Assert.False(File.Exists(log.FeedbackFilePath));
        Assert.True(log.TrySetFeedback(prompts[0], "wrong_category", "privacy-threats", "test note"));
        var restarted = new DebugLogService(settings, _directory.FullName);
        restarted.AlertForReview += prompts.Add;
        restarted.Log("other source", " FIRST ALERT ", "violence", "high", 1, 2, true);
        Assert.Equal(2, prompts.Count);
        var saved = Assert.Single(restarted.GetLabeledEntries());
        Assert.Equal(prompts[0].Id, saved.Id);
        Assert.Equal("first alert", saved.FullText);
        Assert.Equal("wrong_category", saved.FeedbackTag);
        Assert.Equal("privacy-threats", saved.ExpectedCategory);
        Assert.Equal("test note", saved.FeedbackNote);
    }

    public void Dispose() => _directory.Delete(recursive: true);
}
