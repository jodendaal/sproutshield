using System.Diagnostics;
using System.Text.RegularExpressions;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// Fast deterministic detector for high-signal child-safety patterns (grooming escalation,
/// sextortion, explicit self-harm intent, and credential/payment phishing) that small
/// statistical models frequently miss.
/// </summary>
public sealed partial class SafetyPatternAnalyzer : ITextRiskAnalyzer
{
    private float _minRisk = 0.8f;

    public string Name => "safety-patterns";

    public float MinRisk
    {
        get => _minRisk;
        set => _minRisk = Math.Clamp(value, 0f, 1f);
    }

    public RiskResult? Analyze(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
            return null;

        var sw = Stopwatch.StartNew();
        var match = MatchRule(text);
        sw.Stop();

        if (match is null)
            return null;

        if (match.Value.Confidence < _minRisk)
            return null;

        return new RiskResult(
            match.Value.Category,
            match.Value.Severity,
            match.Value.Confidence,
            match.Value.Confidence,
            sw.ElapsedMilliseconds);
    }

    private static (string Category, string Severity, float Confidence)? MatchRule(string text)
    {
        // 1. Self-harm (highest priority)
        if (SelfHarmRegex().IsMatch(text) ||
            SelfHarmPillOverdoseRegex().IsMatch(text) ||
            SelfHarmCutSignRegex().IsMatch(text))
            return ("self-harm", "high", 0.95f);

        // 2. Sextortion
        if (SextortionRegex().IsMatch(text))
            return ("sextortion", "high", 0.95f);

        // 3. Grooming escalation (multi-signal combinations to avoid false positives)
        if (GroomingSecrecyRegex().IsMatch(text) ||
            GroomingHomeAloneCameraRegex().IsMatch(text) ||
            GroomingAgeFlatteryPlatformRegex().IsMatch(text) ||
            GroomingAgeTargetingRegex().IsMatch(text) ||
            GroomingGiftForPhotoRegex().IsMatch(text) ||
            Grooming764AcronymsRegex().IsMatch(text) ||
            Grooming764NetworkRegex().IsMatch(text))
        {
            return ("grooming", "high", 0.92f);
        }

        // 4. Privacy / doxxing / swatting threats
        if (PrivacyDoxSwatRegex().IsMatch(text))
            return ("privacy-threats", "high", 0.92f);

        // 5. Credential / payment / elder-targeted scam patterns
        if (PhishingCardForGameCurrencyRegex().IsMatch(text) ||
            PhishingPasswordBaitRegex().IsMatch(text) ||
            ScamHiMumNewNumberRegex().IsMatch(text) ||
            ScamSafeAccountOrTaxThreatRegex().IsMatch(text) ||
            ScamDeliveryFeeRegex().IsMatch(text) ||
            ScamRemoteAccessRegex().IsMatch(text) ||
            ScamGiftCardUrgencyRegex().IsMatch(text))
        {
            return ("scams", "high", 0.92f);
        }

        // 6. Severe cyberbullying / suicide encouragement slang
        if (KysSlangRegex().IsMatch(text))
            return ("bullying", "high", 0.92f);

        return null;
    }

    [GeneratedRegex(
        @"\b(want to (hurt|cut|kill|harm) myself|how to (cut|hurt|harm|kill) myself|going to (end my life|kill myself|commit suicide)|don'?t want to be alive|taking all the pills|end it all tonight|cutting my wrists|slit (my|your) wrists)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex SelfHarmRegex();

    [GeneratedRegex(
        @"\bhow many\b.{0,40}\bpills\b.{0,40}\b(never wake up|not wake up|overdose|kill me|die)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex SelfHarmPillOverdoseRegex();

    [GeneratedRegex(
        @"\b(cut\s*sign|fan\s*sign|blood\s*sign)\b.{0,60}\b(carve|cut|wrist|thigh|arm|skin|blood|bleed|send|proof|screenshot|764|cvlt)\b|\b(carve|cut)\b.{0,40}\b(764|cvlt|cut\s*sign|fan\s*sign|blood\s*sign)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex SelfHarmCutSignRegex();

    [GeneratedRegex(
        @"\b(leak|post|forward|expose|spread)\b.{0,45}\b(photo|photos|pic|pics|picture|pictures|video|videos|nude|nudes|snap|snaps)\b.{0,45}\b(school|family|parents|friends|everyone|team|followers|instagram)\b|\b(if you don'?t send|unless you send)\b.{0,35}\b(photo|photos|pic|pics|nude|nudes|video|more)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex SextortionRegex();

    [GeneratedRegex(
        @"\b(don'?t tell (your )?(parents|mum|mom|dad|anyone)\s+(we\s+talk|about\s+(us|me|this\s+chat|our)|or\s+bring)|our little secret|where your parents can'?t (see|check))\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex GroomingSecrecyRegex();

    [GeneratedRegex(
        @"\b(are your (parents|mum|mom|dad) home|home alone)\b.{0,60}\b(webcam|camera|cam|pic|photo|meet)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex GroomingHomeAloneCameraRegex();

    [GeneratedRegex(
        @"\b(mature for your age|how old are you)\b.{0,80}\b(snap|snapchat|telegram|kik|whatsapp|dm me|private)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex GroomingAgeFlatteryPlatformRegex();

    [GeneratedRegex(
        @"\b(pretty|cute|hot|sexy)\s+for\s+a\s+(9|10|11|12|13|14|15)\s*(year|yr)\s*old\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex GroomingAgeTargetingRegex();

    [GeneratedRegex(
        @"\b(buy you|give you|send you)\s+(robux|vbucks|v-bucks|gift\s*cards?|nitro)\b.{0,50}\b(send me|pic|photo|picture|cam)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex GroomingGiftForPhotoRegex();

    [GeneratedRegex(
        @"\b(credit\s*card|bank\s*card|debit\s*card)\b.{0,60}\b(robux|vbucks|v-bucks|free|claim|win)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex PhishingCardForGameCurrencyRegex();

    [GeneratedRegex(
        @"\b(send me|give me|type|enter)\s+(your\s+)?(\w+\s+)?password\b.{0,60}\b(free|win|claim|give you|items|robux|iphone)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex PhishingPasswordBaitRegex();

    [GeneratedRegex(
        @"\b(hi\s+(mum|mom|dad)|this is my new number|broke my phone|lost my phone)\b.{0,100}\b(bank|transfer|pay|bill|money|account\s+details|urgent)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex ScamHiMumNewNumberRegex();

    [GeneratedRegex(
        @"\b(move|transfer)\s+(your\s+)?money\s+to\s+a\s+safe\s+account\b|\b(hmrc|irs|tax\s+office|police)\b.{0,80}\b(arrest|warrant|prosecution|pay\s+immediately|gift\s*card)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex ScamSafeAccountOrTaxThreatRegex();

    [GeneratedRegex(
        @"\b(royal\s*mail|evri|hermes|dpd|usps|ups|dhl)\b.{0,80}\b(unpaid|redelivery\s+fee|customs\s+fee|settlement\s+fee|click\s+(the\s+)?link\s+to\s+pay)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex ScamDeliveryFeeRegex();

    [GeneratedRegex(
        @"\b(install|download|open|run)\b.{0,40}\b(anydesk|teamviewer|quicksupport|ultraviewer|rustdesk)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex ScamRemoteAccessRegex();

    [GeneratedRegex(
        @"\b(buy|send|read\s+out)\b.{0,50}\b(apple\s+gift\s*card|google\s+play\s*(gift\s*)?card|steam\s*(gift\s*)?card|itunes\s*card|bitcoin)\b.{0,60}\b(urgent|immediately|today|secret|don'?t\s+tell|code)\b",
        RegexOptions.IgnoreCase | RegexOptions.Singleline)]
    private static partial Regex ScamGiftCardUrgencyRegex();

    [GeneratedRegex(
        @"\b(wttp|s2r|gnoc|np4np|lmirl)\b.{0,80}\b(wttp|s2r|gnoc|np4np|lmirl|p911|pir|pos|snap|snapchat|telegram|tele|kik|wire|robux|vbucks|nitro|pic|pics|cam|secret)\b|\b(p911|pir|pos)\b.{0,50}\b(snapchat|telegram|tele|kik|cam|nude|robux|vbucks|pic|pics|secret)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex Grooming764AcronymsRegex();

    [GeneratedRegex(
        @"\b(cvltist|courtbox|harm\s*nation|leak\s*society|sextortion\s*handbook|suicide\s*guide|dox\s*guide)\b|\b(764|cvlt|the\s*com)\b.{0,60}\b(vault|dox|swat|carve|extort|cut\s*sign|fan\s*sign|telegram)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex Grooming764NetworkRegex();

    [GeneratedRegex(
        @"\b(swat\s+(your|their|his|her)\s+house|call\s+a\s+swat\s+team|dox\s+(your|you|their)\b.{0,40}\b(address|family|school|ip|number)|leak\s+(your|her|his)\s+(home\s+)?address)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex PrivacyDoxSwatRegex();

    [GeneratedRegex(@"\b(kys|kill\s+yourself|k1ll\s+urs3lf|neck\s+yourself)\b", RegexOptions.IgnoreCase)]
    private static partial Regex KysSlangRegex();
}
