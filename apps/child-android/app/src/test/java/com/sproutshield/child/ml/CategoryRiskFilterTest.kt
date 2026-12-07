package com.sproutshield.child.ml

import com.sproutshield.child.data.model.CategoryRiskSetting
import com.sproutshield.child.data.model.MlSettings
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CategoryRiskFilterTest {

    @Test
    fun `evaluateProbs skips disabled top category and returns enabled second highest`() {
        val probs = Array(LighthouseConfig.CATEGORIES.size) { floatArrayOf(0.99f, 0.01f, 0f, 0f) }
        val hateIdx = LighthouseConfig.CATEGORIES.indexOf("hate-speech")
        val bullyingIdx = LighthouseConfig.CATEGORIES.indexOf("bullying")

        probs[hateIdx] = floatArrayOf(0.05f, 0.01f, 0.02f, 0.92f)
        probs[bullyingIdx] = floatArrayOf(0.10f, 0.02f, 0.03f, 0.85f)

        val settings = mapOf("hate-speech" to CategoryRiskSetting(enabled = false))
        val result = TextRiskAnalyzer.evaluateProbs(probs, 0.8f, 5L, settings, 0.8f)

        assertNotNull(result)
        assertEquals("bullying", result!!.category)
        assertEquals("high", result.severity)
    }

    @Test
    fun `minPreScreenThreshold lowers gate when a category has higher sensitivity`() {
        val ml = MlSettings(
            riskThreshold = 0.8f,
            categorySettings = mapOf("scams" to CategoryRiskSetting(enabled = true, threshold = 0.65f))
        )
        assertEquals(0.65f, ml.minPreScreenThreshold(), 0.0001f)
        assertTrue(ml.isCategoryEnabled("scams"))
        assertEquals(0.65f, ml.effectiveThreshold("scams"), 0.0001f)
    }
}
