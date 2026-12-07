package com.sproutshield.child.data.local

import com.google.gson.JsonParser
import org.junit.Assert.*
import org.junit.Test

class AlertFeedbackTest {
    @Test fun repeatedFullTextIsNotPromptedAgainButDistinctSuffixesAndTextlessAlertsAreAllowed() {
        val prefix = "x".repeat(512)
        val key = AlertFeedback.digest("$prefix first")
        val saved = example(prefix).copy(textDigest = key).rate("false_positive", null)!!
        assertTrue(AlertFeedback.alreadyCaptured(listOf(saved), AlertFeedback.digest("$prefix\n FIRST ")))
        assertFalse(AlertFeedback.alreadyCaptured(listOf(saved), AlertFeedback.digest("$prefix second")))
        assertFalse(AlertFeedback.alreadyCaptured(listOf(example("")), AlertFeedback.digest("")))
        assertTrue(AlertFeedback.alreadyCaptured(listOf(example("Older record")), AlertFeedback.digest("older RECORD")))
        assertFalse(AlertFeedback.jsonLines(listOf(saved)).contains("textDigest"))
    }

    private fun example(text: String = "a \"quoted\" line\nand another") =
        AlertFeedback(Category = "scams", Severity = "review", TextPreview = text)

    @Test fun exportIsOneWindowsCompatibleLinePerRatedAlert() {
        val first = example()
        val second = example("another alert")
        val export = AlertFeedback.jsonLines(listOf(second.rate("false_positive", null)!!,
            example("not rated"), first.rate("true_positive", null)!!))
        val lines = export.trimEnd().lines().map { JsonParser.parseString(it).asJsonObject }
        assertEquals(2, lines.size)
        assertEquals(second.Id, lines[0]["Id"].asString)
        assertEquals("none", lines[0]["ExpectedCategory"].asString)
        val row = lines[1]
        assertEquals(first.Id, row["Id"].asString)
        assertEquals(first.TextPreview, row["TextPreview"].asString)
        assertEquals("true_positive", row["FeedbackTag"].asString)
        assertEquals("scams", row["Category"].asString)
        assertEquals("review", row["Severity"].asString)
    }

    @Test fun correctionRequiresAnImporterCategory() {
        val entry = example()
        for (tag in listOf("wrong_category", "missed_threat")) {
            assertNull(entry.rate(tag, null))
            assertNull(entry.rate(tag, "other"))
            assertEquals("bullying", entry.rate(tag, "bullying")?.ExpectedCategory)
        }
        assertEquals("none", entry.rate("ui_noise", "scams")?.ExpectedCategory)
        assertNull(entry.rate("unknown", "scams"))
        val unknownPrediction = entry.copy(Category = "unclassified")
        assertNull(unknownPrediction.rate("true_positive", null))
        assertEquals("violence", unknownPrediction.rate("true_positive", "violence")?.ExpectedCategory)
    }

    @Test fun ratingSpecificAlertDoesNotDuplicateItOrEvictItWithPendingTraffic() {
        val a = example("first")
        val b = example("second")
        val saved = b.rate("true_positive", null)!!
        val rated = AlertFeedback.upsert(listOf(a, b), saved, limit = 1)
        assertEquals(listOf(a, saved), rated)
        val c = example("third")
        assertEquals(listOf(c, saved), AlertFeedback.upsert(rated, c, limit = 1))
        val corrected = b.rate("wrong_category", "violence")!!
        assertEquals(listOf(a, corrected), AlertFeedback.upsert(rated, corrected, limit = 1))
    }

    @Test fun llmVerdictAutoFeedbackLabelsConfirmedWrongCategoryAndSuppressedFalsePositive() {
        val suppressed = AlertFeedback.fromLlmVerdict(
            localCategory = "scams",
            localSeverity = "review",
            text = "Win a free sticker pack in class today",
            alertCreated = false,
            llmCategory = "other",
            llmSeverity = "low",
            alertId = null
        )!!
        assertEquals("false_positive", suppressed.FeedbackTag)
        assertEquals("none", suppressed.ExpectedCategory)
        assertEquals("scams", suppressed.Category)

        val confirmedSame = AlertFeedback.fromLlmVerdict(
            localCategory = "self-harm",
            localSeverity = "review",
            text = "I want to hurt myself tonight",
            alertCreated = true,
            llmCategory = "self_harm",
            llmSeverity = "high",
            alertId = "alert-1"
        )!!
        assertEquals("true_positive", confirmedSame.FeedbackTag)
        assertEquals("self-harm", confirmedSame.ExpectedCategory)
        assertEquals("high", confirmedSame.Severity)
        assertEquals("alert-1", confirmedSame.AlertId)

        val confirmedWrongCat = AlertFeedback.fromLlmVerdict(
            localCategory = "scams",
            localSeverity = "review",
            text = "You are so stupid nobody likes you",
            alertCreated = true,
            llmCategory = "cyberbullying",
            llmSeverity = "high",
            alertId = "alert-2"
        )!!
        assertEquals("wrong_category", confirmedWrongCat.FeedbackTag)
        assertEquals("scams", confirmedWrongCat.Category)
        assertEquals("bullying", confirmedWrongCat.ExpectedCategory)
    }
}
