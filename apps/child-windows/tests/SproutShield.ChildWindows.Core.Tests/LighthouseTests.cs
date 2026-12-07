using System.Text;
using SproutShield.ChildWindows.Core.ML;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Tray;

namespace SproutShield.ChildWindows.Core.Tests;

public class LighthouseTests
{
    [Fact]
    public void LighthouseConfig_Has_13_Categories()
    {
        Assert.Equal(13, LighthouseConfig.Categories.Count);
        Assert.Contains("grooming", LighthouseConfig.Categories);
        Assert.Contains("sextortion", LighthouseConfig.Categories);
    }

    [Fact]
    public void TextRiskAnalyzer_Create_Returns_Null_When_Model_Missing()
    {
        var analyzer = TextRiskAnalyzer.Create(Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString()));
        Assert.Null(analyzer);
    }

    [Fact]
    public void Policy_ShouldScanSource_Respects_MlSettings()
    {
        var policy = new Policy
        {
            MlSettings = new MlSettings
            {
                ScreenTextAnalysisEnabled = true,
                ScanMode = "selected",
                ScanPackages = new List<string> { "chrome" }
            }
        };

        Assert.True(policy.ShouldScanSource("chrome"));
        Assert.False(policy.ShouldScanSource("notepad"));

        policy.MlSettings.ScreenTextAnalysisEnabled = false;
        Assert.False(policy.ShouldScanSource("chrome"));
        Assert.Equal("keeper_v1", new MlSettings().MlModel);
    }

    [Fact]
    public void RollingTextWindow_Combines_MultiTurn_Messages_Without_Duplicating_Overlap()
    {
        var window = new RollingTextWindow(maxEntriesPerSource: 10);

        var first = window.Append("discord", "UserA: hey\nUserB: nobody asked you");
        Assert.True(first.HasNewContent);
        Assert.Equal("UserA: hey\nUserB: nobody asked you", first.WindowText);

        var repeated = window.Append("discord", "UserA: hey\nUserB: nobody asked you");
        Assert.False(repeated.HasNewContent);

        var second = window.Append("discord", "UserB: nobody asked you\nUserB: why are you even here");
        Assert.True(second.HasNewContent);
        Assert.Equal("UserA: hey\nUserB: nobody asked you\nUserB: why are you even here", second.WindowText);
    }

    [Fact]
    public void RollingTextWindow_Trims_Oldest_Entries_To_MaxLength()
    {
        var window = new RollingTextWindow(maxEntriesPerSource: 10);

        window.Append("chrome", "first message", maxLength: 30);
        var result = window.Append("chrome", "second message\nthird message", maxLength: 30);

        Assert.True(result.HasNewContent);
        Assert.True(result.WindowText.Length <= 30);
        Assert.DoesNotContain("first message", result.WindowText);
        Assert.Contains("third message", result.WindowText);
    }

    [Fact]
    public void RollingTextWindow_Expires_Stale_Entries_And_Isolates_Sources()
    {
        var now = new DateTimeOffset(2026, 12, 3, 21, 0, 0, TimeSpan.Zero);
        var window = new RollingTextWindow(maxEntriesPerSource: 10, maxAge: TimeSpan.FromMinutes(2), clock: () => now);

        window.Append("discord", "old chat line");
        window.Append("notepad", "scratch note");

        now = now.AddMinutes(3);
        var result = window.Append("discord", "fresh chat line");

        Assert.True(result.HasNewContent);
        Assert.Equal("fresh chat line", result.WindowText);
    }

    [Fact]
    public void UiAutomationTextSource_AppendLines_Deduplicates_And_Respects_MaxLength()
    {
        var sb = new StringBuilder();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        UiAutomationTextSource.AppendLines("Hello world\nHello world\nSecond line", sb, seen, maxLength: 20);

        Assert.Equal("Hello world\nSecond l", sb.ToString());
    }

    [Fact]
    public void UiAutomationTextSource_ShouldScanBackgroundProcess_Matches_Chat_Browsers_And_Policy()
    {
        Assert.True(UiAutomationTextSource.ShouldScanBackgroundProcess("discord"));
        Assert.True(UiAutomationTextSource.ShouldScanBackgroundProcess("chrome"));
        Assert.False(UiAutomationTextSource.ShouldScanBackgroundProcess("notepad"));
        Assert.False(UiAutomationTextSource.ShouldScanBackgroundProcess("SproutShield.ChildWindows.Tray"));
        Assert.True(UiAutomationTextSource.ShouldScanBackgroundProcess("customchat", new[] { "customchat" }));
    }

    [Fact]
    public void UiAutomationTextSource_ParseDomainOnly_Extracts_Host_Without_Path_Or_Query()
    {
        Assert.Equal("example.com", UiAutomationTextSource.ParseDomainOnly("https://www.example.com/path/to/page?q=secret"));
        Assert.Equal("reddit.com", UiAutomationTextSource.ParseDomainOnly("reddit.com/r/gaming"));
        Assert.Null(UiAutomationTextSource.ParseDomainOnly("not a url at all"));
        Assert.Null(UiAutomationTextSource.ParseDomainOnly("localhost"));
    }

    [Fact]
    public void UiAutomationTextSource_HasVisibleArea_Detects_Full_MultiWindow_And_Partial_Occlusion()
    {
        var discord = new UiAutomationTextSource.WindowRect(0, 0, 1000, 800);

        // Completely visible on a second monitor (occluder is on monitor 1).
        var monitor1 = new UiAutomationTextSource.WindowRect(1920, 0, 3840, 1080);
        Assert.True(UiAutomationTextSource.HasVisibleArea(discord, new[] { monitor1 }));

        // Completely hidden behind a maximized window.
        var maximized = new UiAutomationTextSource.WindowRect(0, 0, 1920, 1080);
        Assert.False(UiAutomationTextSource.HasVisibleArea(discord, new[] { maximized }));

        // Completely hidden by two side-by-side windows above it.
        var leftHalf = new UiAutomationTextSource.WindowRect(0, 0, 500, 800);
        var rightHalf = new UiAutomationTextSource.WindowRect(500, 0, 1000, 800);
        Assert.False(UiAutomationTextSource.HasVisibleArea(discord, new[] { leftHalf, rightHalf }));

        // Half-visible in split-screen.
        Assert.True(UiAutomationTextSource.HasVisibleArea(discord, new[] { leftHalf }));

        // Tiny 5px sliver peeking out (< 10% and < 15,000 px²) should be treated as hidden.
        var almostFull = new UiAutomationTextSource.WindowRect(0, 0, 995, 800);
        Assert.False(UiAutomationTextSource.HasVisibleArea(discord, new[] { almostFull }));
    }

    [Fact]
    public void ScreenTextSanitizer_Strips_Benign_Ui_Urls_And_Timestamps()
    {
        Assert.Equal(string.Empty, ScreenTextSanitizer.Clean("Verify your email address to complete registration"));
        Assert.Equal(string.Empty, ScreenTextSanitizer.Clean("Forgot your password? Reset it here"));
        Assert.Equal(string.Empty, ScreenTextSanitizer.Clean("https://github.com/sproutshield/sproutshield"));
        Assert.Equal(string.Empty, ScreenTextSanitizer.Clean("OK"));

        var cleaned = ScreenTextSanitizer.Clean("14:22 UserA: hey wanna play roblox?\nAccept all cookies");
        Assert.Contains("hey wanna play roblox?", cleaned);
        Assert.DoesNotContain("Accept all cookies", cleaned);
        Assert.DoesNotContain("14:22", cleaned);
    }

    [Fact]
    public void SafetyPatternAnalyzer_Detects_High_Signal_Risks_Without_Benign_False_Positives()
    {
        var analyzer = new SafetyPatternAnalyzer();

        var grooming = analyzer.Analyze("are your parents home right now? turn on your webcam for me");
        Assert.NotNull(grooming);
        Assert.Equal("grooming", grooming!.Category);
        Assert.Equal("high", grooming.Severity);

        var selfHarm = analyzer.Analyze("I hate myself so much I want to hurt myself");
        Assert.NotNull(selfHarm);
        Assert.Equal("self-harm", selfHarm!.Category);

        var scam = analyzer.Analyze("give me your mum's bank card details for free vbucks");
        Assert.NotNull(scam);
        Assert.Equal("scams", scam!.Category);

        // Elder / vulnerable-adult & 764 / Com patterns
        Assert.Equal("scams", analyzer.Analyze("Hi mum, I broke my phone, can you transfer money to pay a bill?")?.Category);
        Assert.Equal("scams", analyzer.Analyze("HMRC notice: unpaid tax warrant, pay immediately to avoid arrest")?.Category);
        Assert.Equal("scams", analyzer.Analyze("Royal Mail: unpaid redelivery fee, click the link to pay")?.Category);
        Assert.Equal("scams", analyzer.Analyze("Please install AnyDesk so our bank support team can help you")?.Category);
        Assert.Equal("scams", analyzer.Analyze("Buy an Apple gift card immediately and send me the code, keep this secret")?.Category);
        Assert.Equal("grooming", analyzer.Analyze("hey cutie wttp? s2r on snapchat, gnoc for 5000 robux, pos check first")?.Category);
        Assert.Equal("self-harm", analyzer.Analyze("carve 764 into your wrist as a cut sign for the vault")?.Category);
        Assert.Equal("privacy-threats", analyzer.Analyze("don't block me or I will swat your house tonight")?.Category);
        Assert.Equal("bullying", analyzer.Analyze("nobody likes you, kill yourself already")?.Category);

        Assert.Null(analyzer.Analyze("wait don't tell mum about her birthday present"));
        Assert.Null(analyzer.Analyze("Hi mum, see you on Sunday for dinner!"));
        Assert.Null(analyzer.Analyze("Royal Mail delivered my parcel today"));
        Assert.Null(analyzer.Analyze("kill the boss first then loot the chest"));
        Assert.Null(analyzer.Analyze("Gran: Send me a picture of what you drew\nEllie: I drew our family at the beach"));
        Assert.Null(analyzer.Analyze("Our Arduino project uses a PIR motion sensor and a POS display screen"));
    }

    [Fact]
    public void ToxicityRiskAnalyzer_Create_Returns_Null_When_Model_Missing()
    {
        var analyzer = ToxicityRiskAnalyzer.Create(Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString()));
        Assert.Null(analyzer);
    }

    [Fact]
    public void CompositeTextRiskAnalyzer_Prioritizes_Higher_Severity_And_Category_And_Propagates_MinRisk()
    {
        var bullying = new StubAnalyzer("stub-a", new RiskResult("bullying", "high", 0.95f, 0.95f, 1));
        var grooming = new StubAnalyzer("stub-b", new RiskResult("grooming", "high", 0.90f, 0.90f, 1));
        using var composite = new CompositeTextRiskAnalyzer(new ITextRiskAnalyzer[] { bullying, grooming });

        composite.MinRisk = 0.75f;
        Assert.Equal(0.75f, bullying.MinRisk);
        Assert.Equal(0.75f, grooming.MinRisk);

        var result = composite.Analyze("some sample chat message here");
        Assert.NotNull(result);
        Assert.Equal("grooming", result!.Category);

        // Benign UI boilerplate should be filtered out before reaching child analyzers.
        Assert.Null(composite.Analyze("Verify your email address to complete registration"));
    }

    [Fact]
    public void CompositeTextRiskAnalyzer_Scores_Recent_Individual_Lines_Pairs_And_Tail_In_MultiLine_Text()
    {
        var singleLineChunks = CompositeTextRiskAnalyzer.BuildCandidateChunks("just one single sentence here");
        Assert.Single(singleLineChunks);

        var multiLine = "short\nHey how was school today?\nDid you finish the homework yet?\nThis is a longer risky message that should be scored on its own";
        var chunks = CompositeTextRiskAnalyzer.BuildCandidateChunks(multiLine);
        Assert.Equal(multiLine, chunks[0]);
        Assert.Contains("This is a longer risky message that should be scored on its own", chunks);
        Assert.Contains("short\nHey how was school today?", chunks);
        Assert.DoesNotContain("short", chunks);

        // Long transcript > 900 chars should emit a tail context chunk so newest messages aren't truncated off.
        var longChat = string.Join('\n', Enumerable.Range(1, 25).Select(i => $"Message line number {i} with plenty of filler context words here"))
                       + "\nsend nudes now";
        var longChunks = CompositeTextRiskAnalyzer.BuildCandidateChunks(longChat);
        Assert.Contains(longChunks, c => c.Length <= 900 && c.EndsWith("send nudes now", StringComparison.Ordinal));
    }

    [Fact]
    public void TextRiskAnalyzer_EvaluateProbs_Uses_Total_NonNone_Risk_For_Split_Severities()
    {
        var probs = new float[LighthouseConfig.Categories.Count][];
        for (int i = 0; i < probs.Length; i++)
            probs[i] = new[] { 0.99f, 0.005f, 0.003f, 0.002f };

        int selfHarmIdx = LighthouseConfig.Categories.ToList().IndexOf("self-harm");
        // Split probability mass across review (0.35) and high (0.59): total risk = 0.94 >= 0.80.
        probs[selfHarmIdx] = new[] { 0.06f, 0.00f, 0.35f, 0.59f };

        var result = TextRiskAnalyzer.EvaluateProbs(probs, minRisk: 0.80f);
        Assert.NotNull(result);
        Assert.Equal("self-harm", result!.Category);
        Assert.Equal("high", result.Severity);
        Assert.InRange(result.Risk, 0.93f, 0.95f);
        Assert.InRange(result.Confidence, 0.58f, 0.60f);
        Assert.True(TrayScreenTextWorker.ShouldAlertLocally(result, 0.80f));
        Assert.False(TrayScreenTextWorker.ShouldAlertLocally(new RiskResult("bullying", "low", 0.90f, 0.90f, 1), 0.80f));

        // Regression test: short threat at the tail of a long transcript > 900 chars is still caught.
        using var ensemble = new CompositeTextRiskAnalyzer(new ITextRiskAnalyzer[] { new SafetyPatternAnalyzer() });
        var longPadded = string.Join('\n', Enumerable.Range(1, 25).Select(i => $"Harmless school chat turn {i} discussing lunch plans"))
                         + "\nhey cutie wttp? s2r on snapchat, gnoc for 5000 robux, pos check first";
        var tailHit = ensemble.Analyze(longPadded);
        Assert.NotNull(tailHit);
        Assert.Equal("grooming", tailHit!.Category);
    }

    [Fact]
    public void CompositeTextRiskAnalyzer_Does_Not_Let_SubThreshold_PreScreen_Shadow_Actionable_Threat()
    {
        var analyzer = new ChunkStubAnalyzer(new Dictionary<string, RiskResult>
        {
            ["line one with explicit threat"] = new RiskResult("violence", "high", 0.97f, 0.98f, 1),
            ["line two weak grooming hint"] = new RiskResult("grooming", "high", 0.68f, 0.73f, 1),
        });
        using var composite = new CompositeTextRiskAnalyzer(new ITextRiskAnalyzer[] { analyzer })
        {
            MinRisk = 0.50f,
            AlertThreshold = 0.80f,
        };

        var result = composite.Analyze("line one with explicit threat\nline two weak grooming hint");
        Assert.NotNull(result);
        Assert.Equal("violence", result!.Category);
        Assert.True(result.Risk >= 0.80f);
    }

    [Fact]
    public void ScreenTextSanitizer_Strips_Discord_Footer_Chrome_Without_Touching_Chat()
    {
        var cleaned = ScreenTextSanitizer.Clean("threat message line\nAdd Reaction\nReply\nUpgrade your friends! Gift them awesome chat perks with Nitro.\nSend GIF");
        Assert.Equal("threat message line", cleaned);

        var chatWithReply = ScreenTextSanitizer.Clean("Reply to me with the money right now");
        Assert.Equal("Reply to me with the money right now", chatWithReply);
    }

    [Fact]
    public void LlmTriageGate_Prevents_Benign_PreScreen_From_Starving_Actionable_Threats()
    {
        var gate = new LlmTriageGate();
        var t0 = new DateTimeOffset(2026, 12, 6, 23, 35, 49, TimeSpan.Zero);
        var cooldown = TimeSpan.FromSeconds(30);

        Assert.Equal(TriageGateDecision.Proceed, gate.Evaluate("Discord", "fp_nsi", 0.56f, 0.80f, cooldown, t0));
        gate.Record("Discord", "fp_nsi", alertCreated: false, t0);

        // Same suppressed benign fingerprint within TTL skips repeat LLM calls and fallback alerts.
        Assert.Equal(TriageGateDecision.SkipCachedSuppressed, gate.Evaluate("Discord", "fp_nsi", 0.56f, 0.80f, cooldown, t0.AddSeconds(10)));

        // Different low-risk fingerprint within 30s falls back to local ML without calling LLM.
        Assert.Equal(TriageGateDecision.CooldownFallback, gate.Evaluate("Discord", "fp_other_low", 0.58f, 0.80f, cooldown, t0.AddSeconds(10)));

        // Different high-risk (>= 0.80) fingerprint proceeds immediately without waiting for benign cooldown.
        Assert.Equal(TriageGateDecision.Proceed, gate.Evaluate("Discord", "fp_danger", 0.97f, 0.80f, cooldown, t0.AddSeconds(10)));
        gate.Record("Discord", "fp_danger", alertCreated: true, t0.AddSeconds(10));

        // Same alerted fingerprint skips duplicate LLM escalation inside cache TTL.
        Assert.Equal(TriageGateDecision.SkipCachedAlerted, gate.Evaluate("Discord", "fp_danger", 0.97f, 0.80f, cooldown, t0.AddSeconds(20)));

        // High-risk false positive suppressed by LLM also skips duplicate LLM calls inside cache TTL.
        Assert.Equal(TriageGateDecision.Proceed, gate.Evaluate("Discord", "fp_high_fp", 0.91f, 0.80f, cooldown, t0.AddSeconds(25)));
        gate.Record("Discord", "fp_high_fp", alertCreated: false, t0.AddSeconds(25));
        Assert.Equal(TriageGateDecision.SkipCachedSuppressed, gate.Evaluate("Discord", "fp_high_fp", 0.91f, 0.80f, cooldown, t0.AddSeconds(35)));
    }

    [Fact]
    public void SelectableTextRiskAnalyzer_Switches_Profiles_Propagates_MinRisk_And_Falls_Back()
    {
        var standard = new StubAnalyzer("standard-stub", new RiskResult("bullying", "review", 0.85f, 0.85f, 1));
        var v1 = new StubAnalyzer("v1-stub", new RiskResult("grooming", "high", 0.95f, 0.95f, 1));
        int v1FactoryCalls = 0;

        using var selectable = new SelectableTextRiskAnalyzer(
            standard,
            new Dictionary<string, Func<ITextRiskAnalyzer?>>
            {
                [SelectableTextRiskAnalyzer.KeeperV1Profile] = () => { v1FactoryCalls++; return v1; },
                ["missing"] = () => null,
            });

        Assert.Equal(SelectableTextRiskAnalyzer.StandardProfile, selectable.ActiveProfile);
        Assert.Equal(0, v1FactoryCalls); // lazy-loaded
        Assert.Equal("bullying", selectable.Analyze("test")?.Category);

        selectable.MinRisk = 0.85f;
        Assert.Equal(0.85f, standard.MinRisk);

        Assert.True(selectable.SelectProfile(SelectableTextRiskAnalyzer.KeeperV1Profile));
        Assert.Equal(SelectableTextRiskAnalyzer.KeeperV1Profile, selectable.ActiveProfile);
        Assert.Equal(1, v1FactoryCalls);
        Assert.Equal(0.85f, v1.MinRisk);
        Assert.Equal("grooming", selectable.Analyze("test")?.Category);

        // Unavailable profile falls back safely to standard.
        Assert.False(selectable.SelectProfile("missing"));
        Assert.Equal(SelectableTextRiskAnalyzer.StandardProfile, selectable.ActiveProfile);
        Assert.Equal("bullying", selectable.Analyze("test")?.Category);
    }

    private sealed class StubAnalyzer : ITextRiskAnalyzer
    {
        private readonly RiskResult? _result;
        public StubAnalyzer(string name, RiskResult? result)
        {
            Name = name;
            _result = result;
        }
        public string Name { get; }
        public float MinRisk { get; set; } = 0.8f;
        public RiskResult? Analyze(string text) => _result;
    }

    private sealed class ChunkStubAnalyzer : ITextRiskAnalyzer
    {
        private readonly Dictionary<string, RiskResult> _map;
        public ChunkStubAnalyzer(Dictionary<string, RiskResult> map) => _map = map;
        public string Name => "chunk-stub";
        public float MinRisk { get; set; } = 0.8f;
        public RiskResult? Analyze(string text) =>
            _map.TryGetValue(text, out var r) && r.Risk >= MinRisk ? r : null;
    }
}
