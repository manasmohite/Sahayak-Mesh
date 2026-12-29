package com.sp19.sahayakmesh.spike.llm

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch

@Composable
fun LlmBenchmarkScreen(runner: MediaPipeLlmRunner) {
    val coroutineScope = rememberCoroutineScope()
    val isModelLoaded by runner.isModelLoaded.collectAsState()
    val metrics by runner.lastMetrics.collectAsState()
    val lastRawOutput by runner.lastOutput.collectAsState()

    var modelPathInput by remember { mutableStateOf("/data/local/tmp/gemma-2b-it-cpu-int4.bin") }
    var inputText by remember {
        mutableStateOf("Shelter two needs a truck, a hundred and twenty people stranded, road flooded, it's urgent.")
    }
    var validationResult by remember { mutableStateOf<ValidationResult?>(null) }
    var isRunningInference by remember { mutableStateOf(false) }
    var isLoadingModel by remember { mutableStateOf(false) }

    val scrollState = rememberScrollState()

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
            .verticalScroll(scrollState)
    ) {
        // Model Loader Card
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
            shape = RoundedCornerShape(12.dp)
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "MediaPipe Gemma 2B (Spike S1)",
                        fontWeight = FontWeight.Bold,
                        fontSize = 15.sp
                    )
                    SuggestionChip(
                        onClick = {},
                        label = {
                            Text(
                                if (isModelLoaded) "MODEL LOADED" else if (metrics.isSimulated) "SIMULATION BENCHMARK" else "NOT LOADED",
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold,
                                color = if (isModelLoaded) Color(0xFF00796B) else Color(0xFFE65100)
                            )
                        }
                    )
                }

                Spacer(modifier = Modifier.height(6.dp))

                OutlinedTextField(
                    value = modelPathInput,
                    onValueChange = { modelPathInput = it },
                    label = { Text("Model Sideload Path (.bin / .task)", fontSize = 11.sp) },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    textStyle = LocalTextStyle.current.copy(fontSize = 11.sp)
                )

                Spacer(modifier = Modifier.height(8.dp))

                Button(
                    onClick = {
                        isLoadingModel = true
                        coroutineScope.launch {
                            val file = runner.findModelFile(modelPathInput)
                            runner.loadModel(file)
                            isLoadingModel = false
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = !isLoadingModel
                ) {
                    if (isLoadingModel) {
                        CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("Loading Weights into RAM...")
                    } else {
                        Icon(Icons.Default.Download, contentDescription = null)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("Load MediaPipe Model")
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Performance Metrics Card (E2 Benchmark Criteria)
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
            shape = RoundedCornerShape(12.dp)
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                Text(
                    text = "Performance Budget (Bible §4.1 / E2)",
                    fontWeight = FontWeight.Bold,
                    fontSize = 13.sp
                )
                Spacer(modifier = Modifier.height(6.dp))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    MetricItem("Time-to-JSON", "${metrics.totalInferenceMs} ms", budget = "Target ≤ 8000 ms", modifier = Modifier.weight(1f))
                    MetricItem("Peak RAM", "${metrics.peakMemoryMb} MB", budget = "Target ≤ 2500 MB", modifier = Modifier.weight(1f))
                }
                Spacer(modifier = Modifier.height(8.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    MetricItem("Speed", "${metrics.tokensPerSecond} tok/s", budget = "Target ≥ 15 tok/s", modifier = Modifier.weight(1f))
                    MetricItem("Cold Load", "${metrics.coldLoadMs} ms", budget = "Target ≤ 20000 ms", modifier = Modifier.weight(1f))
                }
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Preset Test Scenarios
        Text("Test Scenario Prompts", fontWeight = FontWeight.Bold, fontSize = 13.sp)
        Spacer(modifier = Modifier.height(4.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            AssistChip(
                onClick = {
                    inputText = "Shelter two needs a truck, a hundred and twenty people stranded, road flooded, it's urgent."
                },
                label = { Text("Demo S2 (Truck)", fontSize = 11.sp) }
            )
            AssistChip(
                onClick = {
                    inputText = "Shelter one needs 2 medical kits immediately for injured survivors"
                },
                label = { Text("Medical S1", fontSize = 11.sp) }
            )
            AssistChip(
                onClick = {
                    inputText = "Drinking water urgently needed for 200 people at campsite"
                },
                label = { Text("Water", fontSize = 11.sp) }
            )
        }

        Spacer(modifier = Modifier.height(6.dp))

        OutlinedTextField(
            value = inputText,
            onValueChange = { inputText = it },
            label = { Text("Spoken or Typed Volunteer Report") },
            modifier = Modifier.fillMaxWidth(),
            maxLines = 3
        )

        Spacer(modifier = Modifier.height(8.dp))

        Button(
            onClick = {
                isRunningInference = true
                coroutineScope.launch {
                    validationResult = runner.runExtraction(inputText)
                    isRunningInference = false
                }
            },
            modifier = Modifier.fillMaxWidth(),
            enabled = !isRunningInference
        ) {
            if (isRunningInference) {
                CircularProgressIndicator(modifier = Modifier.size(16.dp), color = Color.White, strokeWidth = 2.dp)
                Spacer(modifier = Modifier.width(6.dp))
                Text("Inferring On-Device...")
            } else {
                Icon(Icons.Default.PlayCircle, contentDescription = null)
                Spacer(modifier = Modifier.width(6.dp))
                Text("Run Extraction & Validate")
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Extraction Gate Output
        validationResult?.let { res ->
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = if (res.isValid) Color(0xFFE8F5E9) else Color(0xFFFFEBEE)
                ),
                shape = RoundedCornerShape(12.dp)
            ) {
                Column(modifier = Modifier.padding(12.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = if (res.isValid) "VALIDATION GATE: PASSED" else "VALIDATION GATE: FAILED",
                            fontWeight = FontWeight.Bold,
                            color = if (res.isValid) Color(0xFF2E7D32) else Color(0xFFC62828),
                            fontSize = 14.sp
                        )
                        Text(
                            text = "Method: ${res.method.name}",
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold
                        )
                    }

                    Spacer(modifier = Modifier.height(6.dp))

                    res.extracted?.let { ext ->
                        Text("• Resource: ${ext.res.code}", fontWeight = FontWeight.Bold)
                        Text("• Quantity: ${ext.qty}")
                        Text("• Urgency: ${ext.urg} / 5 ${if (ext.urg >= 4) "🚨" else ""}")
                        Text("• People Affected: ${ext.ppl ?: "Not specified"}")
                        Text("• Note: \"${ext.note}\"")
                    }

                    if (res.errors.isNotEmpty()) {
                        Spacer(modifier = Modifier.height(4.dp))
                        Text("Errors / Warnings:", color = Color.Red, fontSize = 11.sp)
                        res.errors.forEach { err ->
                            Text("- $err", color = Color.Red, fontSize = 11.sp)
                        }
                    }

                    Spacer(modifier = Modifier.height(6.dp))
                    Text("Raw LLM Output:", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                    Text(
                        text = res.rawOutput,
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                        color = Color.DarkGray
                    )
                }
            }
        }
    }
}

@Composable
fun MetricItem(label: String, value: String, budget: String, modifier: Modifier = Modifier) {
    Surface(
        modifier = modifier,
        color = MaterialTheme.colorScheme.surface,
        shape = RoundedCornerShape(10.dp)
    ) {
        Column(modifier = Modifier.padding(10.dp)) {
            Text(label, fontSize = 10.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(modifier = Modifier.height(2.dp))
            Text(value, fontSize = 14.sp, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurface)
            Text(budget, fontSize = 9.sp, color = Color(0xFF607D8B))
        }
    }
}
