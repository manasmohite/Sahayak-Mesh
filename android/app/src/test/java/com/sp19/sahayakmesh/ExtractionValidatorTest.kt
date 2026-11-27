package com.sp19.sahayakmesh

import com.sp19.sahayakmesh.spike.llm.ExtractionMethod
import com.sp19.sahayakmesh.spike.llm.ExtractionValidator
import com.sp19.sahayakmesh.spike.llm.ResourceType
import org.junit.Assert.*
import org.junit.Test

class ExtractionValidatorTest {

    @Test
    fun testValidJsonExtraction() {
        val rawLlm = """
            Here is the extracted information:
            {"res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120, "note": "road flooded, elderly stranded"}
        """.trimIndent()
        val originalInput = "Shelter two needs a truck, a hundred and twenty people stranded, road flooded, it's urgent."

        val result = ExtractionValidator.validateAndExtract(rawLlm, originalInput)

        assertTrue(result.isValid)
        assertEquals(ExtractionMethod.LLM_JSON, result.method)
        assertNotNull(result.extracted)
        assertEquals(ResourceType.TRUCK, result.extracted?.res)
        assertEquals(1, result.extracted?.qty)
        assertEquals(4, result.extracted?.urg)
        assertEquals(120, result.extracted?.ppl)
        assertEquals("road flooded, elderly stranded", result.extracted?.note)
    }

    @Test
    fun testMalformedJsonTriggersRegexFallback() {
        val corruptedLlm = "Sorry, I am an AI and cannot format: We need a truck for 120 stranded people urgently!"
        val originalInput = "Shelter two needs a truck, a hundred and twenty people stranded, road flooded, it's urgent."

        val result = ExtractionValidator.validateAndExtract(corruptedLlm, originalInput)

        assertTrue(result.isValid)
        assertEquals(ExtractionMethod.REGEX_KEYWORD_FALLBACK, result.method)
        assertNotNull(result.extracted)
        assertEquals(ResourceType.TRUCK, result.extracted?.res)
        assertEquals(1, result.extracted?.qty)
        assertEquals(4, result.extracted?.urg)
        assertEquals(120, result.extracted?.ppl)
    }

    @Test
    fun testClampingOfRanges() {
        val outOfRangeLlm = """
            {"res": "FOOD_PACK", "qty": 1500, "urg": 8, "ppl": 20000, "note": "This is an extremely long note that exceeds forty characters and must be truncated properly"}
        """.trimIndent()
        val originalInput = "Rations needed"

        val result = ExtractionValidator.validateAndExtract(outOfRangeLlm, originalInput)

        assertTrue(result.isValid)
        assertEquals(999, result.extracted?.qty) // clamped to 999
        assertEquals(5, result.extracted?.urg)   // clamped to 5
        assertEquals(9999, result.extracted?.ppl)// clamped to 9999
        assertTrue((result.extracted?.note?.length ?: 0) <= 40)
    }
}
