import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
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
import com.sp19.sahayakmesh.spike.llm.ExtractedFields
import com.sp19.sahayakmesh.spike.llm.ExtractionMethod
import com.sp19.sahayakmesh.spike.llm.ResourceType
import com.sp19.sahayakmesh.spike.llm.ValidationResult
import com.sp19.sahayakmesh.store.OutboxRecord
import org.json.JSONObject

@Composable
fun VerticalSliceScreen(manager: VerticalSliceManager) {
    val currentMode by manager.appMode.collectAsState()
    val isMeshActive by manager.isMeshActive.collectAsState()
    val connectedPeers by manager.connectedPeers.collectAsState()
    val outboxRecords by manager.outboxRecords.collectAsState()
    val logs by manager.logs.collectAsState()
    val bridgeOnline by manager.laptopBridgeOnline.collectAsState()
    val receivedPlan by manager.receivedDispatchPlan.collectAsState()

    var showConfirmDialog by remember { mutableStateOf(false) }
    var pendingValidation by remember { mutableStateOf<ValidationResult?>(null) }

    if (showConfirmDialog && pendingValidation != null) {
        ReportConfirmDialog(
            validationResult = pendingValidation!!,
            onDismiss = { showConfirmDialog = false },
            onConfirmed = { fields ->
                manager.fileEmergencyReport(
                    shelterId = "S2",
                    resource = fields.res.code,
                    qty = fields.qty,
                    urgency = fields.urg,
                    people = fields.ppl ?: 0,
                    note = fields.note ?: ""
                )
                showConfirmDialog = false
            }
        )
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
    ) {
        // Mode Selector Chips
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
            shape = RoundedCornerShape(12.dp)
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                Text(
                    text = "Select Hardware App Mode (Stage 4 - 8)",
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.sp
                )
                Spacer(modifier = Modifier.height(8.dp))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    AppMode.values().forEach { mode ->
                        FilterChip(
                            selected = currentMode == mode,
                            onClick = { manager.setMode(mode) },
                            label = {
                                Text(
                                    when (mode) {
                                        AppMode.VOLUNTEER -> "Volunteer (Phone A)"
                                        AppMode.RELAY -> "Relay (Phone B)"
                                        AppMode.HQ_GATEWAY -> "Gateway (Phone C)"
                                    },
                                    fontSize = 11.sp
                                )
                            },
                            enabled = !isMeshActive
                        )
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(8.dp))

        // Hop-Count & Mesh HUD (Stage 8)
        HopCountHUD(
            currentMode = currentMode,
            peerCount = connectedPeers.size,
            isMeshActive = isMeshActive
        )

        Spacer(modifier = Modifier.height(8.dp))

        // Mesh Controls Bar
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Text(
                    text = if (isMeshActive) "RADIO: ${manager.nodeName} ACTIVE" else "RADIO: IDLE",
                    fontWeight = FontWeight.ExtraBold,
                    color = if (isMeshActive) Color(0xFF00796B) else Color.Gray,
                    fontSize = 15.sp
                )
                Text(
                    text = "Peers: ${connectedPeers.size} connected",
                    fontSize = 11.sp,
                    color = Color.DarkGray
                )
            }

            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(
                    onClick = {
                        if (isMeshActive) manager.stopMesh() else manager.startMesh()
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (isMeshActive) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
                    )
                ) {
                    Icon(
                        if (isMeshActive) Icons.Default.Stop else Icons.Default.PlayArrow,
                        contentDescription = null
                    )
                    Spacer(modifier = Modifier.width(4.dp))
                    Text(if (isMeshActive) "Stop Mesh" else "Start Mesh")
                }
            }
        }

        Spacer(modifier = Modifier.height(8.dp))

        // Received Dispatch Plan Banner (Stage 7 Reverse Path)
        receivedPlan?.let { plan ->
            DispatchPlanCard(plan)
            Spacer(modifier = Modifier.height(8.dp))
        }

        // Mode-Specific Action Panel
        when (currentMode) {
            AppMode.VOLUNTEER -> {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = Color(0xFFE0F2F1)),
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text(
                            text = "Volunteer Action (Shelter S2)",
                            fontWeight = FontWeight.Bold,
                            color = Color(0xFF004D40),
                            fontSize = 13.sp
                        )
                        Text(
                            text = "Extracts voice/text via SLM, validates, signs, and queues into outbox.",
                            fontSize = 11.sp,
                            color = Color.DarkGray
                        )
                        Spacer(modifier = Modifier.height(8.dp))

                        Button(
                            onClick = {
                                // Triggers Stage 5 confirmation screen with S2 flood emergency
                                pendingValidation = ValidationResult(
                                    isValid = true,
                                    extracted = ExtractedFields(
                                        res = ResourceType.TRUCK,
                                        qty = 1,
                                        urg = 4,
                                        ppl = 120,
                                        note = "road flooded, elderly stranded"
                                    ),
                                    method = ExtractionMethod.LLM_JSON,
                                    rawOutput = """{"res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120, "note": "road flooded"}"""
                                )
                                showConfirmDialog = true
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFD32F2F)),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Icon(Icons.Default.Emergency, contentDescription = null)
                            Spacer(modifier = Modifier.width(6.dp))
                            Text("🚨 S2 Flood Emergency (Review & Confirm)")
                        }
                    }
                }
            }

            AppMode.RELAY -> {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = Color(0xFFE8EAF6)),
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text(
                            text = "Relay Node Buffer (Phone B)",
                            fontWeight = FontWeight.Bold,
                            color = Color(0xFF1A237E),
                            fontSize = 13.sp
                        )
                        Text(
                            text = "Carries packets between Phone A and Phone C. Performs epidemic summary vector sync on encounter.",
                            fontSize = 11.sp,
                            color = Color.DarkGray
                        )
                    }
                }
            }

            AppMode.HQ_GATEWAY -> {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = Color(0xFFFFF3E0)),
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                text = "HQ USB Gateway Bridge (Phone C)",
                                fontWeight = FontWeight.Bold,
                                color = Color(0xFFE65100),
                                fontSize = 13.sp
                            )
                            SuggestionChip(
                                onClick = { manager.checkLaptopBridge() },
                                label = {
                                    Text(
                                        if (bridgeOnline) "USB BRIDGE ONLINE" else "BRIDGE OFFLINE",
                                        fontSize = 10.sp,
                                        fontWeight = FontWeight.Bold,
                                        color = if (bridgeOnline) Color(0xFF00796B) else Color(0xFFD32F2F)
                                    )
                                }
                            )
                        }
                        Spacer(modifier = Modifier.height(4.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = { manager.checkLaptopBridge() },
                                modifier = Modifier.weight(1f)
                            ) {
                                Text("Check USB", fontSize = 11.sp)
                            }
                            Button(
                                onClick = { manager.fetchAndBroadcastDispatchPlan() },
                                modifier = Modifier.weight(1.5f),
                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF00695C))
                            ) {
                                Text("📥 Broadcast Plan", fontSize = 11.sp)
                            }
                        }
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(8.dp))

        // Outbox Table
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = "Local Outbox (${outboxRecords.size} packets)",
                fontWeight = FontWeight.Bold,
                fontSize = 13.sp
            )
            IconButton(onClick = { manager.clearAllData() }) {
                Icon(Icons.Default.DeleteOutline, contentDescription = "Clear Outbox", tint = Color.Gray)
            }
        }

        if (outboxRecords.isNotEmpty()) {
            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(0.5f),
                verticalArrangement = Arrangement.spacedBy(4.dp)
            ) {
                items(outboxRecords) { record ->
                    OutboxItemCard(record)
                }
            }
        } else {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(0.5f),
                contentAlignment = Alignment.Center
            ) {
                Text("Outbox is empty.", color = Color.Gray, fontSize = 12.sp)
            }
        }

        Spacer(modifier = Modifier.height(6.dp))

        // Event Log
        Text("Mesh Protocol Log", fontWeight = FontWeight.Bold, fontSize = 12.sp)
        Card(
            modifier = Modifier
                .fillMaxWidth()
                .weight(0.5f),
            colors = CardDefaults.cardColors(containerColor = Color(0xFF1E1E1E)),
            shape = RoundedCornerShape(8.dp)
        ) {
            LazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(6.dp),
                reverseLayout = true
            ) {
                items(logs) { log ->
                    Text(
                        text = log,
                        color = when {
                            log.contains("★") || log.contains("✓") -> Color(0xFF69F0AE)
                            log.contains("✗") || log.contains("Dropped") -> Color(0xFFFF5252)
                            log.contains("summary") -> Color(0xFFFFD54F)
                            else -> Color(0xFFE0E0E0)
                        },
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        modifier = Modifier.padding(vertical = 1.dp)
                    )
                }
            }
        }
    }
}

@Composable
fun HopCountHUD(currentMode: AppMode, peerCount: Int, isMeshActive: Boolean) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
        shape = RoundedCornerShape(8.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp),
            horizontalArrangement = Arrangement.SpaceAround,
            verticalAlignment = Alignment.CenterVertically
        ) {
            NodeBadge("Phone A\n(S2)", active = currentMode == AppMode.VOLUNTEER)
            Text("➔", fontWeight = FontWeight.Bold, color = Color.Gray)
            NodeBadge("Phone B\n(Relay)", active = currentMode == AppMode.RELAY)
            Text("➔", fontWeight = FontWeight.Bold, color = Color.Gray)
            NodeBadge("Phone C\n(Gateway)", active = currentMode == AppMode.HQ_GATEWAY)
            Text("➔", fontWeight = FontWeight.Bold, color = Color.Gray)
            NodeBadge("Laptop\n(HQ)", active = false)
        }
    }
}

@Composable
fun NodeBadge(title: String, active: Boolean) {
    Surface(
        color = if (active) MaterialTheme.colorScheme.primary else Color.LightGray.copy(alpha = 0.5f),
        shape = RoundedCornerShape(6.dp)
    ) {
        Text(
            text = title,
            fontSize = 9.sp,
            color = if (active) Color.White else Color.Black,
            fontWeight = if (active) FontWeight.Bold else FontWeight.Normal,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center
        )
    }
}

@Composable
fun DispatchPlanCard(plan: JSONObject) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = Color(0xFFE8F5E9)),
        shape = RoundedCornerShape(10.dp)
    ) {
        Column(modifier = Modifier.padding(10.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "★ DISPATCH PLAN RECEIVED: ${plan.optString("plan_id")}",
                    fontWeight = FontWeight.Bold,
                    fontSize = 12.sp,
                    color = Color(0xFF2E7D32)
                )
                Text("Signed by HQ", fontSize = 10.sp, color = Color(0xFF2E7D32))
            }
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = "\"${plan.optString("explanation")}\"",
                fontSize = 11.sp,
                fontWeight = FontWeight.Medium,
                color = Color.DarkGray
            )
        }
    }
}

@Composable
fun OutboxItemCard(record: OutboxRecord) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        shape = RoundedCornerShape(8.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "ID: ${record.msgId}  (Hop: ${record.hopCount})",
                    fontWeight = FontWeight.Bold,
                    fontSize = 12.sp
                )
                Text(
                    text = "Source: ${record.source} | Relayed to: ${record.relayedPeersCount} peer(s)",
                    fontSize = 10.sp,
                    color = Color.DarkGray
                )
            }

            SuggestionChip(
                onClick = {},
                label = {
                    Text(
                        record.status,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        color = when (record.status) {
                            "DELIVERED_TO_HQ" -> Color(0xFF00796B)
                            "RELAYED" -> Color(0xFF303F9F)
                            else -> Color(0xFFE65100)
                        }
                    )
                }
            )
        }
    }
}

@Composable
fun OutboxItemCard(record: OutboxRecord) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
        shape = RoundedCornerShape(8.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "ID: ${record.msgId}  (Hop: ${record.hopCount})",
                    fontWeight = FontWeight.Bold,
                    fontSize = 12.sp
                )
                Text(
                    text = "Source: ${record.source} | Relayed to: ${record.relayedPeersCount} peer(s)",
                    fontSize = 10.sp,
                    color = Color.DarkGray
                )
            }

            SuggestionChip(
                onClick = {},
                label = {
                    Text(
                        record.status,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        color = when (record.status) {
                            "DELIVERED_TO_HQ" -> Color(0xFF00796B)
                            "RELAYED" -> Color(0xFF303F9F)
                            else -> Color(0xFFE65100)
                        }
                    )
                }
            )
        }
    }
}
