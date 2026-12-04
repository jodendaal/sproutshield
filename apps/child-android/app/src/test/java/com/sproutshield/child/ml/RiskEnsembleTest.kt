package com.sproutshield.child.ml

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
        assertEquals("", ScreenTextSanitizer.clean("https://github.com/jodendaal/sproutshield"))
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

        // Elder / vulnerable-adult scam patterns
        assertEquals("scams", analyzer.analyze("Hi mum, I broke my phone, can you transfer money to pay a bill?")?.category)
        assertEquals("scams", analyzer.analyze("HMRC notice: unpaid tax warrant, pay immediately to avoid arrest")?.category)
        assertEquals("scams", analyzer.analyze("Royal Mail: unpaid redelivery fee, click the link to pay")?.category)
        assertEquals("scams", analyzer.analyze("Please install AnyDesk so our bank support team can help you")?.category)
        assertEquals("scams", analyzer.analyze("Buy an Apple gift card immediately and send me the code, keep this secret")?.category)

        assertNull(analyzer.analyze("wait don't tell mum about her birthday present"))
        assertNull(analyzer.analyze("Hi mum, see you on Sunday for dinner!"))
        assertNull(analyzer.analyze("Royal Mail delivered my parcel today"))
        assertNull(analyzer.analyze("kill the boss first then loot the chest"))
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

    private class StubAnalyzer(
        override val name: String,
        private val result: RiskResult?
    ) : ITextRiskAnalyzer {
        override var minRisk: Float = 0.8f
        override fun analyze(text: String): RiskResult? = result
    }
}
