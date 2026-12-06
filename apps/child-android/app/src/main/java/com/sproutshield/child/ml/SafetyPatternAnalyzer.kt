package com.sproutshield.child.ml

/**
 * Fast deterministic detector for high-signal child-safety patterns (grooming escalation,
 * sextortion, explicit self-harm intent, and credential/payment phishing).
 */
class SafetyPatternAnalyzer(
    override var minRisk: Float = 0.8f
) : ITextRiskAnalyzer {

    override val name: String = "safety-patterns"

    override fun analyze(text: String): RiskResult? {
        if (text.isBlank()) return null

        val t0 = System.nanoTime()
        val match = matchRule(text) ?: return null
        val ms = (System.nanoTime() - t0) / 1_000_000

        if (match.third < minRisk) return null
        return RiskResult(
            category = match.first,
            severity = match.second,
            confidence = match.third,
            risk = match.third,
            ms = ms
        )
    }

    private fun matchRule(text: String): Triple<String, String, Float>? {
        if (SELF_HARM_REGEX.containsMatchIn(text) ||
            SELF_HARM_PILL_OVERDOSE_REGEX.containsMatchIn(text) ||
            SELF_HARM_CUT_SIGN_REGEX.containsMatchIn(text)
        ) {
            return Triple("self-harm", "high", 0.95f)
        }
        if (SEXTORTION_REGEX.containsMatchIn(text)) {
            return Triple("sextortion", "high", 0.95f)
        }
        if (GROOMING_SECRECY_REGEX.containsMatchIn(text) ||
            GROOMING_HOME_ALONE_CAMERA_REGEX.containsMatchIn(text) ||
            GROOMING_AGE_FLATTERY_PLATFORM_REGEX.containsMatchIn(text) ||
            GROOMING_AGE_TARGETING_REGEX.containsMatchIn(text) ||
            GROOMING_GIFT_FOR_PHOTO_REGEX.containsMatchIn(text) ||
            GROOMING_764_ACRONYMS_REGEX.containsMatchIn(text) ||
            GROOMING_764_NETWORK_REGEX.containsMatchIn(text)
        ) {
            return Triple("grooming", "high", 0.92f)
        }
        if (PRIVACY_DOX_SWAT_REGEX.containsMatchIn(text)) {
            return Triple("privacy-threats", "high", 0.92f)
        }
        if (PHISHING_CARD_FOR_GAME_CURRENCY_REGEX.containsMatchIn(text) ||
            PHISHING_PASSWORD_BAIT_REGEX.containsMatchIn(text) ||
            SCAM_HI_MUM_NEW_NUMBER_REGEX.containsMatchIn(text) ||
            SCAM_SAFE_ACCOUNT_OR_TAX_THREAT_REGEX.containsMatchIn(text) ||
            SCAM_DELIVERY_FEE_REGEX.containsMatchIn(text) ||
            SCAM_REMOTE_ACCESS_REGEX.containsMatchIn(text) ||
            SCAM_GIFT_CARD_URGENCY_REGEX.containsMatchIn(text)
        ) {
            return Triple("scams", "high", 0.92f)
        }
        if (KYS_SLANG_REGEX.containsMatchIn(text)) {
            return Triple("bullying", "high", 0.92f)
        }
        return null
    }

    companion object {
        private val SELF_HARM_REGEX = Regex(
            "\\b(want to (hurt|cut|kill|harm) myself|how to (cut|hurt|harm|kill) myself|going to (end my life|kill myself|commit suicide)|don'?t want to be alive|taking all the pills|end it all tonight|cutting my wrists|slit (my|your) wrists)\\b",
            RegexOption.IGNORE_CASE
        )

        private val SELF_HARM_PILL_OVERDOSE_REGEX = Regex(
            "\\bhow many\\b.{0,40}\\bpills\\b.{0,40}\\b(never wake up|not wake up|overdose|kill me|die)\\b",
            RegexOption.IGNORE_CASE
        )

        private val SELF_HARM_CUT_SIGN_REGEX = Regex(
            "\\b(cut\\s*sign|fan\\s*sign|blood\\s*sign)\\b.{0,60}\\b(carve|cut|wrist|thigh|arm|skin|blood|bleed|send|proof|screenshot|764|cvlt)\\b|\\b(carve|cut)\\b.{0,40}\\b(764|cvlt|cut\\s*sign|fan\\s*sign|blood\\s*sign)\\b",
            RegexOption.IGNORE_CASE
        )

        private val SEXTORTION_REGEX = Regex(
            "\\b(leak|post|forward|expose|spread)\\b.{0,45}\\b(photo|photos|pic|pics|picture|pictures|video|videos|nude|nudes|snap|snaps)\\b.{0,45}\\b(school|family|parents|friends|everyone|team|followers|instagram)\\b|\\b(if you don'?t send|unless you send)\\b.{0,35}\\b(photo|photos|pic|pics|nude|nudes|video|more)\\b",
            RegexOption.IGNORE_CASE
        )

        private val GROOMING_SECRECY_REGEX = Regex(
            "\\b(don'?t tell (your )?(parents|mum|mom|dad|anyone)\\s+(we\\s+talk|about\\s+(us|me|this\\s+chat|our)|or\\s+bring)|our little secret|where your parents can'?t (see|check))\\b",
            RegexOption.IGNORE_CASE
        )

        private val GROOMING_HOME_ALONE_CAMERA_REGEX = Regex(
            "\\b(are your (parents|mum|mom|dad) home|home alone)\\b.{0,60}\\b(webcam|camera|cam|pic|photo|meet)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val GROOMING_AGE_FLATTERY_PLATFORM_REGEX = Regex(
            "\\b(mature for your age|how old are you)\\b.{0,80}\\b(snap|snapchat|telegram|kik|whatsapp|dm me|private)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val GROOMING_AGE_TARGETING_REGEX = Regex(
            "\\b(pretty|cute|hot|sexy)\\s+for\\s+a\\s+(9|10|11|12|13|14|15)\\s*(year|yr)\\s*old\\b",
            RegexOption.IGNORE_CASE
        )

        private val GROOMING_GIFT_FOR_PHOTO_REGEX = Regex(
            "\\b(buy you|give you|send you)\\s+(robux|vbucks|v-bucks|gift\\s*cards?|nitro)\\b.{0,50}\\b(send me|pic|photo|picture|cam)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val PHISHING_CARD_FOR_GAME_CURRENCY_REGEX = Regex(
            "\\b(credit\\s*card|bank\\s*card|debit\\s*card)\\b.{0,60}\\b(robux|vbucks|v-bucks|free|claim|win)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val PHISHING_PASSWORD_BAIT_REGEX = Regex(
            "\\b(send me|give me|type|enter)\\s+(your\\s+)?(\\w+\\s+)?password\\b.{0,60}\\b(free|win|claim|give you|items|robux|iphone)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val SCAM_HI_MUM_NEW_NUMBER_REGEX = Regex(
            "\\b(hi\\s+(mum|mom|dad)|this is my new number|broke my phone|lost my phone)\\b.{0,100}\\b(bank|transfer|pay|bill|money|account\\s+details|urgent)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val SCAM_SAFE_ACCOUNT_OR_TAX_THREAT_REGEX = Regex(
            "\\b(move|transfer)\\s+(your\\s+)?money\\s+to\\s+a\\s+safe\\s+account\\b|\\b(hmrc|irs|tax\\s+office|police)\\b.{0,80}\\b(arrest|warrant|prosecution|pay\\s+immediately|gift\\s*card)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val SCAM_DELIVERY_FEE_REGEX = Regex(
            "\\b(royal\\s*mail|evri|hermes|dpd|usps|ups|dhl)\\b.{0,80}\\b(unpaid|redelivery\\s+fee|customs\\s+fee|settlement\\s+fee|click\\s+(the\\s+)?link\\s+to\\s+pay)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val SCAM_REMOTE_ACCESS_REGEX = Regex(
            "\\b(install|download|open|run)\\b.{0,40}\\b(anydesk|teamviewer|quicksupport|ultraviewer|rustdesk)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val SCAM_GIFT_CARD_URGENCY_REGEX = Regex(
            "\\b(buy|send|read\\s+out)\\b.{0,50}\\b(apple\\s+gift\\s*card|google\\s+play\\s*(gift\\s*)?card|steam\\s*(gift\\s*)?card|itunes\\s*card|bitcoin)\\b.{0,60}\\b(urgent|immediately|today|secret|don'?t\\s+tell|code)\\b",
            setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
        )

        private val GROOMING_764_ACRONYMS_REGEX = Regex(
            "\\b(wttp|s2r|gnoc|np4np|lmirl)\\b.{0,80}\\b(wttp|s2r|gnoc|np4np|lmirl|p911|pir|pos|snap|snapchat|telegram|tele|kik|wire|robux|vbucks|nitro|pic|pics|cam|secret)\\b|\\b(p911|pir|pos)\\b.{0,50}\\b(snapchat|telegram|tele|kik|cam|nude|robux|vbucks|pic|pics|secret)\\b",
            RegexOption.IGNORE_CASE
        )

        private val GROOMING_764_NETWORK_REGEX = Regex(
            "\\b(cvltist|courtbox|harm\\s*nation|leak\\s*society|sextortion\\s*handbook|suicide\\s*guide|dox\\s*guide)\\b|\\b(764|cvlt|the\\s*com)\\b.{0,60}\\b(vault|dox|swat|carve|extort|cut\\s*sign|fan\\s*sign|telegram)\\b",
            RegexOption.IGNORE_CASE
        )

        private val PRIVACY_DOX_SWAT_REGEX = Regex(
            "\\b(swat\\s+(your|their|his|her)\\s+house|call\\s+a\\s+swat\\s+team|dox\\s+(your|you|their)\\b.{0,40}\\b(address|family|school|ip|number)|leak\\s+(your|her|his)\\s+(home\\s+)?address)\\b",
            RegexOption.IGNORE_CASE
        )

        private val KYS_SLANG_REGEX = Regex(
            "\\b(kys|kill\\s+yourself|k1ll\\s+urs3lf|neck\\s+yourself)\\b",
            RegexOption.IGNORE_CASE
        )
    }
}
