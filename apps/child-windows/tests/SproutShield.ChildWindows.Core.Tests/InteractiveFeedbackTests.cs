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

    [Fact]
    public void AutoLogLlmFeedback_LogsSuppressedAndConfirmedVerdicts_WhenEnabled_AndDeduplicates()
    {
        var settings = new TraySettingsStore(Path.Combine(_directory.FullName, "settings.json"));
        settings.Save(new TraySettings());
        var log = new DebugLogService(settings, _directory.FullName);

        Assert.False(log.TryAutoLogLlmFeedback("Discord", "harmless text", "scams", "review", 0.82f, 4, false, "other", "low", 0.1f));
        Assert.False(File.Exists(log.FeedbackFilePath));

        log.SetAutoLogLlmFeedbackEnabled(true);

        Assert.True(log.TryAutoLogLlmFeedback("Discord", "Win a free sticker pack", "scams", "review", 0.85f, 5, false, "other", "low", 0.1f, null, "fp1"));
        Assert.False(log.TryAutoLogLlmFeedback("Discord", "Win a free sticker pack", "scams", "review", 0.85f, 5, false, "other", "low", 0.1f, null, "fp1"));
        Assert.True(log.TryAutoLogLlmFeedback("Discord", "I want to hurt myself tonight", "self-harm", "review", 0.88f, 6, true, "self_harm", "high", 0.96f, "a1", "fp2"));
        Assert.True(log.TryAutoLogLlmFeedback("Discord", "You are so stupid nobody likes you", "scams", "review", 0.84f, 6, true, "cyberbullying", "high", 0.94f, "a2", "fp3"));

        var entries = log.GetLabeledEntries();
        Assert.Equal(3, entries.Count);

        Assert.Equal("false_positive", entries[0].FeedbackTag);
        Assert.Equal("none", entries[0].ExpectedCategory);
        Assert.Equal("scams", entries[0].Category);

        Assert.Equal("true_positive", entries[1].FeedbackTag);
        Assert.Equal("self-harm", entries[1].ExpectedCategory);
        Assert.Equal("high", entries[1].Severity);

        Assert.Equal("wrong_category", entries[2].FeedbackTag);
        Assert.Equal("scams", entries[2].Category);
        Assert.Equal("bullying", entries[2].ExpectedCategory);
    }

    public void Dispose() => _directory.Delete(recursive: true);
}
