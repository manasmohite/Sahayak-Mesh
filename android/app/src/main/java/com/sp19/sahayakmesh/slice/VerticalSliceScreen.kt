package com.sp19.sahayakmesh.slice

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sp19.sahayakmesh.crypto.SecurityMode
import com.sp19.sahayakmesh.mesh.RoutingMode
import com.sp19.sahayakmesh.spike.llm.ExtractedFields
import com.sp19.sahayakmesh.spike.llm.ExtractionMethod
import com.sp19.sahayakmesh.spike.llm.ResourceType
import com.sp19.sahayakmesh.spike.llm.ValidationResult
import com.sp19.sahayakmesh.store.OutboxRecord
import org.json.JSONObject

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun VerticalSliceScreen(manager: VerticalSliceManager) {
    val currentMode by manager.appMode.collectAsState()
    val isMeshActive by manager.isMeshActive.collectAsState()
    val connectedPeers by manager.connectedPeers.collectAsState()
    val outboxRecords by manager.outboxRecords.collectAsState()
    val logs by manager.logs.collectAsState()
    val bridgeOnline by manager.laptopBridgeOnline.collectAsState()
    val receivedPlan by manager.receivedDispatchPlan.collectAsState()

    var selectedRouting by remember { mutableStateOf(manager.routingMode) }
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
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        // Node Identity, Role & Policy Selector Card
        Surface(
            modifier = Modifier.fillMaxWidth(),
            color = MaterialTheme.colorScheme.surface,
            shape = RoundedCornerShape(14.dp),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text(
                            text = "Node Role & Policy",
                            fontWeight = FontWeight.Bold,
                            fontSize = 14.sp,
                            color = MaterialTheme.colorScheme.onSurface
                        )
                        Text(
                            text = "ID: ${manager.localNodeId.take(12)}…",
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    val isAuth = manager.securityManager.securityMode == SecurityMode.AUTHENTICATED_E2E
                    Surface(
                        color = if (isAuth) Color(0xFFE8F5E9) else Color(0xFFFFF8E1),
                        shape = RoundedCornerShape(999.dp)
                    ) {
                        Text(
                            text = if (isAuth) "E2E AUTH" else "TRUSTED DEV",
                            fontSize = 9.sp,
                            fontWeight = FontWeight.Bold,
                            color = if (isAuth) Color(0xFF2E7D32) else Color(0xFFEF6C00),
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                        )
                    }
                }

                Spacer(modifier = Modifier.height(8.dp))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    AppMode.values().forEach { mode ->
                        FilterChip(
                            selected = currentMode == mode,
                            onClick = { manager.setMode(mode) },
                            enabled = !isMeshActive,
                            modifier = Modifier.weight(1f),
                            label = {
                                Text(
                                    text = when (mode) {
                                        AppMode.VOLUNTEER -> "Field"
                                        AppMode.RELAY -> "Relay"
                                        AppMode.HQ_GATEWAY -> "Gateway"
                                    },
                                    fontSize = 11.sp,
                                    fontWeight = FontWeight.SemiBold,
                                    maxLines = 1
                                )
                            }
                        )
                    }
                }

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    listOf(
                        RoutingMode.PAAR to "PAAR",
                        RoutingMode.EPIDEMIC to "Epidemic",
                        RoutingMode.BINARY_SPRAY_WAIT to "Spray",
                        RoutingMode.PRIORITY_ONLY to "Priority",
                        RoutingMode.REVISION_ONLY to "Rev-Only",
                        RoutingMode.DIRECT to "Direct"
                    ).forEach { (rMode, label) ->
                        AssistChip(
                            onClick = {
                                if (!isMeshActive) {
                                    selectedRouting = rMode
                                    manager.setRoutingMode(rMode)
                                }
                            },
                            enabled = !isMeshActive,
                            label = {
                                Text(
                                    label,
                                    fontSize = 10.sp,
                                    fontWeight = if (selectedRouting == rMode) FontWeight.Bold else FontWeight.Normal
                                )
                            },
                            colors = AssistChipDefaults.assistChipColors(
                                containerColor = if (selectedRouting == rMode) MaterialTheme.colorScheme.primaryContainer else Color.Transparent,
                                labelColor = if (selectedRouting == rMode) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        )
                    }
                }
            }
        }

        // Hop-Count Pipeline HUD
        HopCountHUD(
            currentMode = currentMode,
            peerCount = connectedPeers.size,
            isMeshActive = isMeshActive
        )

        // Radio Status & Primary Action Row
        Surface(
            modifier = Modifier.fillMaxWidth(),
            color = MaterialTheme.colorScheme.surface,
            shape = RoundedCornerShape(14.dp),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .size(10.dp)
                            .clip(CircleShape)
                            .background(if (isMeshActive) Color(0xFF00A152) else Color(0xFFB0BEC5))
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Column {
                        Text(
                            text = if (isMeshActive) "Radio Active • ${manager.nodeName}" else "Radio Idle",
                            fontWeight = FontWeight.Bold,
                            fontSize = 13.sp,
                            color = MaterialTheme.colorScheme.onSurface
                        )
                        Text(
                            text = "${connectedPeers.size} peer(s) • ${manager.topologyConfig.mode.name}",
                            fontSize = 10.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }

                Button(
                    onClick = { if (isMeshActive) manager.stopMesh() else manager.startMesh() },
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (isMeshActive) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
                    )
                ) {
                    Icon(
                        if (isMeshActive) Icons.Default.Stop else Icons.Default.PlayArrow,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp)
                    )
                    Spacer(modifier = Modifier.width(4.dp))
                    Text(if (isMeshActive) "Stop" else "Start Mesh", fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                }
            }
        }

        // Received Dispatch Plan Banner
        receivedPlan?.let { plan ->
            DispatchPlanCard(plan)
        }

        // Role-Specific Action Card
        when (currentMode) {
            AppMode.VOLUNTEER -> {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.65f),
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.25f))
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text(
                            text = "Field Shelter S2 — Report Intake",
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.onPrimaryContainer,
                            fontSize = 13.sp
                        )
                        Text(
                            text = "Review and confirm structured demand before queuing into the mesh.",
                            fontSize = 11.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(modifier = Modifier.height(8.dp))
                        Button(
                            onClick = {
                                pendingValidation = ValidationResult(
                                    isValid = true,
                                    extracted = ExtractedFields(
                                        res = ResourceType.TRUCK,
                                        qty = 1,
                                        urg = 4,
                                        ppl = 120,
                                        note = "road flooded, elderly stranded"
                                    ),
                                    method = ExtractionMethod.MANUAL,
                                    rawOutput = """{"source":"demo_preset","res":"TRUCK","qty":1,"urg":4,"ppl":120}"""
                                )
                                showConfirmDialog = true
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Icon(Icons.Default.Warning, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(modifier = Modifier.width(6.dp))
                            Text("File Emergency Report (Review & Confirm)", fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                        }
                    }
                }
            }

            AppMode.RELAY -> {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    color = MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.8f),
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.secondary.copy(alpha = 0.25f))
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(
                            Icons.Default.SwapHoriz,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.onSecondaryContainer,
                            modifier = Modifier.size(28.dp)
                        )
                        Spacer(modifier = Modifier.width(10.dp))
                        Column {
                            Text(
                                text = "Transit Relay Node",
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                fontSize = 13.sp
                            )
                            Text(
                                text = "Buffers verified snapshots and syncs via $selectedRouting policy on contact.",
                                fontSize = 11.sp,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }
                }
            }

            AppMode.HQ_GATEWAY -> {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    color = MaterialTheme.colorScheme.tertiaryContainer,
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.tertiary.copy(alpha = 0.25f))
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                text = "HQ USB Gateway Bridge",
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.onTertiaryContainer,
                                fontSize = 13.sp
                            )
                            Surface(
                                color = if (bridgeOnline) Color(0xFFE8F5E9) else Color(0xFFFFEBEE),
                                shape = RoundedCornerShape(999.dp)
                            ) {
                                Text(
                                    text = if (bridgeOnline) "ONLINE" else "OFFLINE",
                                    fontSize = 9.sp,
                                    fontWeight = FontWeight.Bold,
                                    color = if (bridgeOnline) Color(0xFF2E7D32) else Color(0xFFC62828),
                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                                )
                            }
                        }
                        Spacer(modifier = Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = { manager.checkLaptopBridge() },
                                modifier = Modifier.weight(1f),
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Icon(Icons.Default.Usb, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(modifier = Modifier.width(4.dp))
                                Text("Check USB", fontSize = 11.sp)
                            }
                            Button(
                                onClick = { manager.fetchAndBroadcastDispatchPlan() },
                                modifier = Modifier.weight(1.4f),
                                shape = RoundedCornerShape(10.dp),
                                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.primary)
                            ) {
                                Icon(Icons.Default.CloudDownload, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(modifier = Modifier.width(4.dp))
                                Text("Broadcast Plan", fontSize = 11.sp)
                            }
                        }
                    }
                }
            }
        }

        // Local Outbox Header & List
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = "Local Outbox (${outboxRecords.size})",
                fontWeight = FontWeight.Bold,
                fontSize = 13.sp,
                color = MaterialTheme.colorScheme.onBackground
            )
            TextButton(onClick = { manager.clearAllData() }, contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp)) {
                Icon(Icons.Default.DeleteOutline, contentDescription = "Clear Outbox", modifier = Modifier.size(15.dp))
                Spacer(modifier = Modifier.width(4.dp))
                Text("Clear", fontSize = 11.sp)
            }
        }

        if (outboxRecords.isNotEmpty()) {
            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(0.48f),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                items(outboxRecords, key = { it.msgId }) { record ->
                    OutboxItemCard(record)
                }
            }
        } else {
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(0.48f),
                color = MaterialTheme.colorScheme.surface,
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
            ) {
                Column(
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.Center,
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Icon(Icons.Default.Inbox, contentDescription = null, tint = Color(0xFF90A4AE), modifier = Modifier.size(26.dp))
                    Spacer(modifier = Modifier.height(4.dp))
                    Text("No packets queued yet", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 12.sp)
                }
            }
        }

        // Terminal Log Card
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .weight(0.52f),
            color = Color(0xFF141B1A),
            shape = RoundedCornerShape(12.dp)
        ) {
            Column(modifier = Modifier.fillMaxSize()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(Color(0xFF1E2927))
                        .padding(horizontal = 10.dp, vertical = 5.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "PROTOCOL LOG",
                        color = Color(0xFF80CBC4),
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace
                    )
                    Text(
                        text = "${logs.size} events",
                        color = Color(0xFF90A4AE),
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace
                    )
                }
                LazyColumn(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(horizontal = 8.dp, vertical = 6.dp),
                    reverseLayout = true
                ) {
                    items(logs) { log ->
                        Text(
                            text = log,
                            color = when {
                                log.contains("★") || log.contains("✓") -> Color(0xFF69F0AE)
                                log.contains("✗") || log.contains("Dropped") || log.contains("failed") -> Color(0xFFFF8A80)
                                log.contains("summary") || log.contains("ACK") -> Color(0xFFFFD54F)
                                else -> Color(0xFFDCE4E2)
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
}

@Composable
fun HopCountHUD(currentMode: AppMode, peerCount: Int, isMeshActive: Boolean) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        color = MaterialTheme.colorScheme.surface,
        shape = RoundedCornerShape(12.dp),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 9.dp),
            horizontalArrangement = Arrangement.SpaceAround,
            verticalAlignment = Alignment.CenterVertically
        ) {
            NodeBadge("Field\nS2", active = currentMode == AppMode.VOLUNTEER, radioOn = isMeshActive)
            Icon(Icons.Default.ArrowForward, contentDescription = null, modifier = Modifier.size(14.dp), tint = Color(0xFF90A4AE))
            NodeBadge("Relay\nHop", active = currentMode == AppMode.RELAY, radioOn = isMeshActive)
            Icon(Icons.Default.ArrowForward, contentDescription = null, modifier = Modifier.size(14.dp), tint = Color(0xFF90A4AE))
            NodeBadge("Gateway\nUSB", active = currentMode == AppMode.HQ_GATEWAY, radioOn = isMeshActive)
            Icon(Icons.Default.ArrowForward, contentDescription = null, modifier = Modifier.size(14.dp), tint = Color(0xFF90A4AE))
            NodeBadge("HQ\nLaptop", active = false, radioOn = false)
        }
    }
}

@Composable
fun NodeBadge(title: String, active: Boolean, radioOn: Boolean) {
    Surface(
        color = if (active) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceVariant,
        shape = RoundedCornerShape(8.dp),
        border = if (active && radioOn) BorderStroke(1.5.dp, Color(0xFF69F0AE)) else null
    ) {
        Text(
            text = title,
            fontSize = 10.sp,
            lineHeight = 12.sp,
            color = if (active) Color.White else MaterialTheme.colorScheme.onSurfaceVariant,
            fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
            modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp),
            textAlign = TextAlign.Center
        )
    }
}

@Composable
fun DispatchPlanCard(plan: JSONObject) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        color = Color(0xFFE8F5E9),
        shape = RoundedCornerShape(12.dp),
        border = BorderStroke(1.dp, Color(0xFFA5D6A7))
    ) {
        Column(modifier = Modifier.padding(10.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "★ DISPATCH PLAN: ${plan.optString("plan_id")}",
                    fontWeight = FontWeight.Bold,
                    fontSize = 12.sp,
                    color = Color(0xFF1B5E20)
                )
                Text("HQ", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = Color(0xFF2E7D32))
            }
            Spacer(modifier = Modifier.height(3.dp))
            Text(
                text = plan.optString("explanation"),
                fontSize = 11.sp,
                color = Color(0xFF263238)
            )
        }
    }
}

@Composable
fun OutboxItemCard(record: OutboxRecord) {
    val badgeBg = when (record.status) {
        "DELIVERED_TO_HQ", "DELIVERED_HQ" -> Color(0xFFE8F5E9)
        "RELAYED" -> Color(0xFFE8EAF6)
        "GATEWAY_RETRY_PENDING" -> Color(0xFFFFEBEE)
        else -> Color(0xFFFFF3E0)
    }
    val badgeFg = when (record.status) {
        "DELIVERED_TO_HQ", "DELIVERED_HQ" -> Color(0xFF2E7D32)
        "RELAYED" -> Color(0xFF283593)
        "GATEWAY_RETRY_PENDING" -> Color(0xFFC62828)
        else -> Color(0xFFE65100)
    }
    Surface(
        modifier = Modifier.fillMaxWidth(),
        color = MaterialTheme.colorScheme.surface,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = record.msgId.take(16),
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 11.sp,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Text(
                    text = "${record.source} • hop ${record.hopCount} • ${record.relayedPeersCount} peer(s)",
                    fontSize = 10.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            Surface(
                color = badgeBg,
                shape = RoundedCornerShape(999.dp)
            ) {
                Text(
                    text = record.status.replace("_", " "),
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold,
                    color = badgeFg,
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                )
            }
        }
    }
}
