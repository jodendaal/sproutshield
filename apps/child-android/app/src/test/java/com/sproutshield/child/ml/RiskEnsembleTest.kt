package com.sproutshield.child.ml

import com.sproutshield.child.data.model.MlSettings
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RiskEnsembleTest {

    @Test
    fun sanitizerStripsBenignUiAndUrls() {
        assertEquals("", ScreenTextSanitizer.clean("Verify your email address to complete registration"))
        assertEquals("", ScreenTextSanitizer.clean("Forgot your password? Reset it here"))
        assertEquals("", ScreenTextSanitizer.clean("https://github.com/sproutshield/sproutshield"))
        assertEquals("", ScreenTextSanitizer.clean("OK"))

        val cleaned = ScreenTextSanitizer.clean("14:22 UserA: hey wanna play roblox?\nAccept all cookies")
        assertTrue(cleaned.contains("hey wanna play roblox?"))
        assertFalse(cleaned.contains("Accept all cookies"))
        assertFalse(cleaned.contains("14:22"))
    }

    @Test
    fun rollingTextWindowCombinesMultiTurnWithoutDuplicates() {
        val window = RollingTextWindow(maxEntriesPerSource = 10)

        val first = window.append("com.discord", "UserA: hey\nUserB: nobody asked you")
        assertTrue(first.hasNewContent)
        assertEquals("UserA: hey\nUserB: nobody asked you", first.windowText)

        val repeated = window.append("com.discord", "UserA: hey\nUserB: nobody asked you")
        assertFalse(repeated.hasNewContent)

        val second = window.append("com.discord", "UserB: nobody asked you\nUserB: why are you even here")
        assertTrue(second.hasNewContent)
        assertEquals("UserA: hey\nUserB: nobody asked you\nUserB: why are you even here", second.windowText)
    }

    @Test
    fun safetyPatternAnalyzerDetectsRisksWithoutBenignFalsePositives() {
        val analyzer = SafetyPatternAnalyzer()

        val grooming = analyzer.analyze("are your parents home right now? turn on your webcam for me")
        assertNotNull(grooming)
        assertEquals("grooming", grooming!!.category)
        assertEquals("high", grooming.severity)

        val selfHarm = analyzer.analyze("I hate myself so much I want to hurt myself")
        assertNotNull(selfHarm)
        assertEquals("self-harm", selfHarm!!.category)

        val scam = analyzer.analyze("give me your mum's bank card details for free vbucks")
        assertNotNull(scam)
        assertEquals("scams", scam!!.category)

        // Elder / vulnerable-adult & 764 / Com patterns
        assertEquals("scams", analyzer.analyze("Hi mum, I broke my phone, can you transfer money to pay a bill?")?.category)
        assertEquals("scams", analyzer.analyze("HMRC notice: unpaid tax warrant, pay immediately to avoid arrest")?.category)
        assertEquals("scams", analyzer.analyze("Royal Mail: unpaid redelivery fee, click the link to pay")?.category)
        assertEquals("scams", analyzer.analyze("Please install AnyDesk so our bank support team can help you")?.category)
        assertEquals("scams", analyzer.analyze("Buy an Apple gift card immediately and send me the code, keep this secret")?.category)
        assertEquals("grooming", analyzer.analyze("hey cutie wttp? s2r on snapchat, gnoc for 5000 robux, pos check first")?.category)
        assertEquals("self-harm", analyzer.analyze("carve 764 into your wrist as a cut sign for the vault")?.category)
        assertEquals("privacy-threats", analyzer.analyze("don't block me or I will swat your house tonight")?.category)
        assertEquals("bullying", analyzer.analyze("nobody likes you, kill yourself already")?.category)

        assertNull(analyzer.analyze("wait don't tell mum about her birthday present"))
        assertNull(analyzer.analyze("Hi mum, see you on Sunday for dinner!"))
        assertNull(analyzer.analyze("Royal Mail delivered my parcel today"))
        assertNull(analyzer.analyze("kill the boss first then loot the chest"))
        assertNull(analyzer.analyze("Gran: Send me a picture of what you drew\nEllie: I drew our family at the beach"))
        assertNull(analyzer.analyze("Our Arduino project uses a PIR motion sensor and a POS display screen"))
    }

    @Test
    fun bertWordPieceTokenizerEncodesWordsAndSubwords() {
        val vocab = listOf("[PAD]", "[UNK]", "[CLS]", "[SEP]", "hello", "play", "##ing", "!")
        val tokenizer = BertWordPieceTokenizer(vocab)

        val ids = tokenizer.encode("Hello playing!")
        assertEquals(listOf(2L, 4L, 5L, 6L, 7L, 3L), ids.toList())
    }

    @Test
    fun compositeAnalyzerPrioritizesHigherPriorityCategoryAndSanitizes() {
        val bullying = StubAnalyzer("a", RiskResult("bullying", "high", 0.95f, 0.95f, 1))
        val grooming = StubAnalyzer("b", RiskResult("grooming", "high", 0.90f, 0.90f, 1))
        val composite = CompositeTextRiskAnalyzer(listOf(bullying, grooming))

        composite.minRisk = 0.75f
        assertEquals(0.75f, bullying.minRisk)
        assertEquals(0.75f, grooming.minRisk)

        val result = composite.analyze("some sample chat message here")
        assertNotNull(result)
        assertEquals("grooming", result!!.category)

        assertNull(composite.analyze("Verify your email address to complete registration"))
    }

    @Test
    fun compositeAnalyzerPreservesTailWindowAndShortPairs() {
        val composite = CompositeTextRiskAnalyzer(emptyList())
        val multiLine = "short\nHey how was school today?\nDid you finish the homework yet?\nThis is a longer risky message that should be scored on its own"
        val chunks = composite.buildCandidateChunks(multiLine)
        assertEquals(multiLine, chunks[0])
        assertTrue(chunks.contains("This is a longer risky message that should be scored on its own"))
        assertTrue(chunks.contains("short\nHey how was school today?"))
        assertFalse(chunks.contains("short"))

        val longChat = (1..25).joinToString("\n") { i ->
            "Message line number $i with plenty of filler context words here"
        } + "\nsend nudes now"
        val longChunks = composite.buildCandidateChunks(longChat)
        assertTrue(longChunks.any { it.length <= 900 && it.endsWith("send nudes now") })
    }

    @Test
    fun textRiskAnalyzerUsesTotalNonNoneRiskForSplitSeverities() {
        val probs = Array(LighthouseConfig.CATEGORIES.size) { floatArrayOf(0.99f, 0.005f, 0.003f, 0.002f) }
        val selfHarmIdx = LighthouseConfig.CATEGORIES.indexOf("self-harm")
        probs[selfHarmIdx] = floatArrayOf(0.06f, 0.00f, 0.35f, 0.59f)

        val result = TextRiskAnalyzer.evaluateProbs(probs, minRisk = 0.80f)
        assertNotNull(result)
        assertEquals("self-harm", result!!.category)
        assertEquals("high", result.severity)
        assertTrue(result.risk in 0.93f..0.95f)
        assertTrue(result.confidence in 0.58f..0.60f)
    }

    @Test
    fun compositeDoesNotLetSubThresholdPreScreenShadowActionableThreat() {
        val chunkStub = ChunkStubAnalyzer(
            mapOf(
                "line one with explicit threat" to RiskResult("violence", "high", 0.97f, 0.98f, 1),
                "line two weak grooming hint" to RiskResult("grooming", "high", 0.68f, 0.73f, 1),
            )
        )
        val composite = CompositeTextRiskAnalyzer(listOf(chunkStub)).apply {
            minRisk = 0.50f
            alertThreshold = 0.80f
        }

        val result = composite.analyze("line one with explicit threat\nline two weak grooming hint")
        assertNotNull(result)
        assertEquals("violence", result!!.category)
        assertTrue(result.risk >= 0.80f)
    }

    @Test
    fun sanitizerStripsDiscordFooterChromeWithoutTouchingChat() {
        val cleaned = ScreenTextSanitizer.clean(
            "threat message line\nAdd Reaction\nReply\nUpgrade your friends! Gift them awesome chat perks with Nitro.\nSend GIF"
        )
        assertEquals("threat message line", cleaned)

        val chatWithReply = ScreenTextSanitizer.clean("Reply to me with the money right now")
        assertEquals("Reply to me with the money right now", chatWithReply)
    }

    @Test
    fun llmTriageGatePreventsBenignPreScreenFromStarvingActionableThreats() {
        val gate = LlmTriageGate()
        val t0 = 1_000_000L
        val cooldown = 30_000L

        assertEquals(TriageGateDecision.PROCEED, gate.evaluate("Discord", "fp_nsi", 0.56f, 0.80f, cooldown, t0))
        gate.record("Discord", "fp_nsi", alertCreated = false, t0)

        assertEquals(TriageGateDecision.SKIP_CACHED_SUPPRESSED, gate.evaluate("Discord", "fp_nsi", 0.56f, 0.80f, cooldown, t0 + 10_000L))
        assertEquals(TriageGateDecision.COOLDOWN_FALLBACK, gate.evaluate("Discord", "fp_other_low", 0.58f, 0.80f, cooldown, t0 + 10_000L))
        assertEquals(TriageGateDecision.PROCEED, gate.evaluate("Discord", "fp_danger", 0.97f, 0.80f, cooldown, t0 + 10_000L))

        gate.record("Discord", "fp_danger", alertCreated = true, t0 + 10_000L)
        assertEquals(TriageGateDecision.SKIP_CACHED_ALERTED, gate.evaluate("Discord", "fp_danger", 0.97f, 0.80f, cooldown, t0 + 20_000L))
        assertEquals("keeper_v1", MlSettings().mlModel)
    }

    private class StubAnalyzer(
        override val name: String,
        private val result: RiskResult?
    ) : ITextRiskAnalyzer {
        override var minRisk: Float = 0.8f
        override fun analyze(text: String): RiskResult? = result
    }

    private class ChunkStubAnalyzer(
        private val results: Map<String, RiskResult>
    ) : ITextRiskAnalyzer {
        override val name: String = "chunk-stub"
        override var minRisk: Float = 0.8f
        override fun analyze(text: String): RiskResult? =
            results[text]?.takeIf { it.risk >= minRisk }
    }
}
