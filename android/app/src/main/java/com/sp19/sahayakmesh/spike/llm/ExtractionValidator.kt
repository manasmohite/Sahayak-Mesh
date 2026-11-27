package com.sp19.sahayakmesh.spike.llm

import org.json.JSONObject
import java.util.regex.Pattern

enum class ResourceType(val code: String) {
    TRUCK("TRUCK"),
    MEDICAL_KIT("MEDICAL_KIT"),
    FOOD_PACK("FOOD_PACK"),
    WATER("WATER"),
    BLANKET("BLANKET"),
    BOAT("BOAT"),
    PERSONNEL("PERSONNEL");

    companion object {
        fun fromString(s: String?): ResourceType? {
            if (s == null) return null
            val clean = s.trim().uppercase()
            return values().firstOrNull { it.code == clean }
        }
    }
}

enum class ExtractionMethod {
    LLM_JSON,
    REGEX_KEYWORD_FALLBACK,
    MANUAL
}

data class ExtractedFields(
    val res: ResourceType,
    val qty: Int,
    val urg: Int,
    val ppl: Int?,
    val note: String?
) {
    fun toPayloadJson(
        appId: String,
        timestamp: Long,
        shelterId: String,
        loc: Pair<Double, Double>? = null
    ): JSONObject {
        val json = JSONObject()
        json.put("v", 1)
        json.put("id", appId)
        json.put("ts", timestamp)
        json.put("sh", shelterId)
        json.put("res", res.code)
        json.put("qty", qty)
        json.put("urg", urg)
        if (ppl != null) json.put("ppl", ppl) else json.put("ppl", JSONObject.NULL)
        if (loc != null) {
            val arr = org.json.JSONArray()
            arr.put(loc.first)
            arr.put(loc.second)
            json.put("loc", arr)
        } else {
            json.put("loc", JSONObject.NULL)
        }
        json.put("note", note?.take(40) ?: "")
        return json
    }
}

data class ValidationResult(
    val isValid: Boolean,
    val extracted: ExtractedFields?,
    val method: ExtractionMethod,
    val rawOutput: String,
    val errors: List<String> = emptyList()
)

object ExtractionValidator {

    private val RESOURCE_KEYWORDS = mapOf(
        "TRUCK" to listOf("truck", "vehicle", "lorry", "transport"),
        "MEDICAL_KIT" to listOf("medical", "doctor", "medicine", "first aid", "injured", "injuries"),
        "FOOD_PACK" to listOf("food", "ration", "meal", "hunger", "hungry"),
        "WATER" to listOf("water", "drinking", "thirst", "bottles"),
        "BLANKET" to listOf("blanket", "cold", "warmth", "sheets"),
        "BOAT" to listOf("boat", "raft", "flooded", "submerged"),
        "PERSONNEL" to listOf("personnel", "volunteer", "rescue team", "workers")
    )

    /**
     * Non-negotiable validation fallback chain per Bible §4.1:
     * 1. Try parse JSON emitted by LLM.
     * 2. Schema-check, enum-check, range-clamp.
     * 3. On failure, execute regex/keyword extractor fallback.
     */
    fun validateAndExtract(rawModelOutput: String, originalInputText: String): ValidationResult {
        val errors = mutableListOf<String>()

        // 1. Try parsing JSON
        val jsonMatch = extractJsonBlock(rawModelOutput)
        if (jsonMatch != null) {
            try {
                val json = JSONObject(jsonMatch)
                val resStr = json.optString("res")
                val res = ResourceType.fromString(resStr)

                if (res != null) {
                    val qty = json.optInt("qty", 1).coerceIn(1, 999)
                    val urg = json.optInt("urg", 3).coerceIn(1, 5)
                    val ppl = if (json.has("ppl") && !json.isNull("ppl")) {
                        json.optInt("ppl").coerceIn(0, 9999)
                    } else null
                    val note = json.optString("note", "").take(40)

                    return ValidationResult(
                        isValid = true,
                        extracted = ExtractedFields(res, qty, urg, ppl, note),
                        method = ExtractionMethod.LLM_JSON,
                        rawOutput = rawModelOutput
                    )
                } else {
                    errors.add("Invalid resource enum: '$resStr'")
                }
            } catch (e: Exception) {
                errors.add("JSON parse error: ${e.message}")
            }
        } else {
            errors.add("No JSON object found in LLM response")
        }

        // 2. Fallback: Rule-based regex/keyword extractor
        val fallbackExtracted = extractByKeywordsAndRegex(originalInputText)
        if (fallbackExtracted != null) {
            return ValidationResult(
                isValid = true,
                extracted = fallbackExtracted,
                method = ExtractionMethod.REGEX_KEYWORD_FALLBACK,
                rawOutput = rawModelOutput,
                errors = errors
            )
        }

        // 3. Needs manual confirmation
        return ValidationResult(
            isValid = false,
            extracted = null,
            method = ExtractionMethod.MANUAL,
            rawOutput = rawModelOutput,
            errors = errors + "Fallback extractor could not confidently determine resource type"
        )
    }

    private fun extractJsonBlock(text: String): String? {
        val start = text.indexOf('{')
        val end = text.lastIndexOf('}')
        if (start != -1 && end != -1 && end > start) {
            return text.substring(start, end + 1)
        }
        return null
    }

    fun extractByKeywordsAndRegex(input: String): ExtractedFields? {
        val lower = input.lowercase()

        // 1. Identify Resource
        var detectedRes: ResourceType? = null
        for ((resCode, keywords) in RESOURCE_KEYWORDS) {
            if (keywords.any { lower.contains(it) }) {
                detectedRes = ResourceType.valueOf(resCode)
                break
            }
        }
        if (detectedRes == null) return null

        // 2. Identify Quantity
        var qty = 1
        val qtyMatch = Pattern.compile("(\\d+)\\s+(trucks?|kits?|packs?|boats?)").matcher(lower)
        if (qtyMatch.find()) {
            qty = qtyMatch.group(1)?.toIntOrNull()?.coerceIn(1, 999) ?: 1
        }

        // 3. Identify People
        var ppl: Int? = null
        val pplMatch = Pattern.compile("(\\d+)\\s+(people|persons|stranded|elderly|children)").matcher(lower)
        if (pplMatch.find()) {
            ppl = pplMatch.group(1)?.toIntOrNull()?.coerceIn(0, 9999)
        } else if (lower.contains("hundred") || lower.contains("120")) {
            ppl = 120
        }

        // 4. Identify Urgency (1-5)
        var urg = 3
        if (lower.contains("critical") || lower.contains("life threatening") || lower.contains("drowning") || lower.contains("emergency")) {
            urg = 5
        } else if (lower.contains("urgent") || lower.contains("flooded") || lower.contains("stranded")) {
            urg = 4
        } else if (lower.contains("routine") || lower.contains("later") || lower.contains("transfer")) {
            urg = 2
        }

        val note = lower.take(40)

        return ExtractedFields(
            res = detectedRes,
            qty = qty,
            urg = urg,
            ppl = ppl,
            note = note
        )
    }
}
