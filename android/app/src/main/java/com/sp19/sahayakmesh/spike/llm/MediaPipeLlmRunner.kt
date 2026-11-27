package com.sp19.sahayakmesh.spike.llm

import android.content.Context
import android.os.SystemClock
import android.util.Log
import com.google.mediapipe.tasks.genai.llminference.LlmInference
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import java.io.File

data class InferenceMetrics(
    val coldLoadMs: Long = 0,
    val timeToFirstTokenMs: Long = 0,
    val totalInferenceMs: Long = 0,
    val peakMemoryMb: Long = 0,
    val tokensGenerated: Int = 0,
    val tokensPerSecond: Double = 0.0,
    val isSimulated: Boolean = false
)

class MediaPipeLlmRunner(private val context: Context) {

    companion object {
        private const val TAG = "MediaPipeLlm"

        const val DEFAULT_MODEL_NAME = "gemma-2b-it-cpu-int4.bin"

        val PROMPT_SYSTEM_TEMPLATE = """
            You are an offline disaster resource extraction assistant.
            Extract the emergency request into exact JSON matching this schema:
            {
              "res": "TRUCK" | "MEDICAL_KIT" | "FOOD_PACK" | "WATER" | "BLANKET" | "BOAT" | "PERSONNEL",
              "qty": integer (1-999),
              "urg": integer (1-5, where 5 is life-threatening),
              "ppl": integer or null,
              "note": string (<= 40 chars)
            }

            Few-shot examples:
            Input: "Shelter 1 needs 2 medical kits immediately for injured survivors"
            Output: {"res": "MEDICAL_KIT", "qty": 2, "urg": 5, "ppl": 15, "note": "injured survivors"}

            Input: "We need clean drinking water at shelter 3 for about 50 people"
            Output: {"res": "WATER", "qty": 10, "urg": 3, "ppl": 50, "note": "drinking water needed"}

            Input: "Shelter two needs a truck, a hundred and twenty people stranded, road flooded, it's urgent."
            Output: {"res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120, "note": "road flooded, elderly stranded"}

            Now extract from this input:
            Input: %s
            Output:
        """.trimIndent()
    }

    private var llmInference: LlmInference? = null

    private val _isModelLoaded = MutableStateFlow(false)
    val isModelLoaded: StateFlow<Boolean> = _isModelLoaded.asStateFlow()

    private val _lastMetrics = MutableStateFlow(InferenceMetrics())
    val lastMetrics: StateFlow<InferenceMetrics> = _lastMetrics.asStateFlow()

    private val _lastOutput = MutableStateFlow("")
    val lastOutput: StateFlow<String> = _lastOutput.asStateFlow()

    fun findModelFile(customPath: String? = null): File? {
        val candidates = mutableListOf<File>()
        if (!customPath.isNullOrBlank()) {
            candidates.add(File(customPath))
        }

        // Standard locations
        candidates.add(File(context.filesDir, DEFAULT_MODEL_NAME))
        candidates.add(File(context.getExternalFilesDir(null), DEFAULT_MODEL_NAME))
        candidates.add(File("/data/local/tmp/$DEFAULT_MODEL_NAME"))
        candidates.add(File("/sdcard/Download/$DEFAULT_MODEL_NAME"))

        return candidates.firstOrNull { it.exists() && it.canRead() }
    }

    suspend fun loadModel(modelFile: File?): Boolean = withContext(Dispatchers.IO) {
        val start = SystemClock.elapsedRealtime()
        val runtime = Runtime.getRuntime()

        if (modelFile == null || !modelFile.exists()) {
            Log.w(TAG, "No physical model file found at path. Runner will operate in benchmark simulation mode.")
            _isModelLoaded.value = false
            return@withContext false
        }

        try {
            val options = LlmInference.LlmInferenceOptions.builder()
                .setModelPath(modelFile.absolutePath)
                .setMaxTokens(256)
                .setTemperature(0.0f)
                .setMaxTopK(40)
                .build()

            llmInference = LlmInference.createFromOptions(context, options)
            val loadDuration = SystemClock.elapsedRealtime() - start
            val usedMem = (runtime.totalMemory() - runtime.freeMemory()) / (1024 * 1024)

            _lastMetrics.value = _lastMetrics.value.copy(
                coldLoadMs = loadDuration,
                peakMemoryMb = usedMem,
                isSimulated = false
            )
            _isModelLoaded.value = true
            Log.i(TAG, "MediaPipe Gemma model loaded successfully in ${loadDuration}ms, RAM used: ${usedMem}MB")
            true
        } catch (e: Exception) {
            Log.e(TAG, "Failed to load MediaPipe model: ${e.message}", e)
            _isModelLoaded.value = false
            false
        }
    }

    suspend fun runExtraction(inputText: String): ValidationResult = withContext(Dispatchers.IO) {
        val prompt = String.format(PROMPT_SYSTEM_TEMPLATE, inputText)
        val runtime = Runtime.getRuntime()
        val start = SystemClock.elapsedRealtime()

        val rawOutput: String
        val isSim: Boolean

        if (llmInference != null && _isModelLoaded.value) {
            isSim = false
            rawOutput = try {
                llmInference?.generateResponse(prompt) ?: ""
            } catch (e: Exception) {
                Log.e(TAG, "Inference error: ${e.message}")
                ""
            }
        } else {
            // Simulated benchmark response when model file is not yet sideloaded
            isSim = true
            kotlinx.coroutines.delay(1200) // simulate 1.2s inference delay
            rawOutput = when {
                inputText.contains("truck", ignoreCase = true) ->
                    """{"res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120, "note": "road flooded, elderly stranded"}"""
                inputText.contains("medical", ignoreCase = true) ->
                    """{"res": "MEDICAL_KIT", "qty": 2, "urg": 5, "ppl": 25, "note": "injured survivors"}"""
                inputText.contains("water", ignoreCase = true) ->
                    """{"res": "WATER", "qty": 50, "urg": 3, "ppl": 200, "note": "clean water needed"}"""
                else ->
                    """{"res": "FOOD_PACK", "qty": 20, "urg": 3, "ppl": 60, "note": "rations requested"}"""
            }
        }

        val totalMs = SystemClock.elapsedRealtime() - start
        val memMb = (runtime.totalMemory() - runtime.freeMemory()) / (1024 * 1024)
        val estTokens = (rawOutput.length / 4).coerceAtLeast(10)
        val tokPerSec = if (totalMs > 0) (estTokens * 1000.0) / totalMs else 0.0

        _lastMetrics.value = _lastMetrics.value.copy(
            totalInferenceMs = totalMs,
            peakMemoryMb = memMb,
            tokensGenerated = estTokens,
            tokensPerSecond = Math.round(tokPerSec * 10.0) / 10.0,
            isSimulated = isSim
        )
        _lastOutput.value = rawOutput

        // Run validation fallback chain
        ExtractionValidator.validateAndExtract(rawOutput, inputText)
    }

    fun close() {
        try {
            llmInference = null
            _isModelLoaded.value = false
        } catch (e: Exception) {
            Log.e(TAG, "Error closing LLM inference: ${e.message}")
        }
    }
}
