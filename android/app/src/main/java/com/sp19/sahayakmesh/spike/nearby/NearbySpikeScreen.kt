package com.sp19.sahayakmesh.spike.nearby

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

@Composable
fun NearbySpikeScreen(manager: NearbySpikeManager) {
    val isMeshActive by manager.isMeshActive.collectAsState()
    val connectedPeers by manager.connectedPeers.collectAsState()
    val logs by manager.logs.collectAsState()
    val sentCount by manager.packetsSentCount.collectAsState()
    val receivedCount by manager.packetsReceivedCount.collectAsState()

    var selectedRole by remember { mutableStateOf("PHONE_A") }
    var enforceAllowlist by remember { mutableStateOf(true) }

    // When role changes, configure manager
    LaunchedEffect(selectedRole, enforceAllowlist) {
        manager.nodeName = selectedRole
        manager.enforceAllowlist = enforceAllowlist
        when (selectedRole) {
            "PHONE_A" -> {
                manager.allowlist = setOf("PHONE_B")
                manager.isRelayMode = false
            }
            "PHONE_B" -> {
                manager.allowlist = setOf("PHONE_A", "PHONE_C")
                manager.isRelayMode = true
            }
            "PHONE_C" -> {
                manager.allowlist = setOf("PHONE_B")
                manager.isRelayMode = false
            }
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
    ) {
        // Role & Topology Configuration
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
            shape = RoundedCornerShape(12.dp)
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                Text(
                    text = "Node Hardware Identity (Spike S2)",
                    fontWeight = FontWeight.Bold,
                    fontSize = 15.sp
                )
                Spacer(modifier = Modifier.height(8.dp))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    listOf(
                        "PHONE_A" to "Phone A\n(Volunteer)",
                        "PHONE_B" to "Phone B\n(Relay)",
                        "PHONE_C" to "Phone C\n(HQ Gateway)"
                    ).forEach { (roleId, label) ->
                        FilterChip(
                            selected = selectedRole == roleId,
                            onClick = {
                                if (!isMeshActive) {
                                    selectedRole = roleId
                                }
                            },
                            label = { Text(label, fontSize = 11.sp) },
                            enabled = !isMeshActive
                        )
                    }
                }

                Spacer(modifier = Modifier.height(8.dp))
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = "Force Multi-Hop (Allowlist A↔B, B↔C):",
                        fontSize = 12.sp
                    )
                    Switch(
                        checked = enforceAllowlist,
                        onCheckedChange = { enforceAllowlist = it },
                        enabled = !isMeshActive
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Mesh Status & Control
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Text(
                    text = if (isMeshActive) "MESH RUNNING" else "MESH IDLE",
                    fontWeight = FontWeight.ExtraBold,
                    color = if (isMeshActive) Color(0xFF00796B) else Color.Gray,
                    fontSize = 16.sp
                )
                Text(
                    text = "Service: ${NearbySpikeManager.SERVICE_ID}",
                    fontSize = 11.sp,
                    color = Color.Gray
                )
            }

            Button(
                onClick = {
                    if (isMeshActive) manager.stopMesh() else manager.startMesh()
                },
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (isMeshActive) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
                )
            ) {
                Icon(
                    imageVector = if (isMeshActive) Icons.Default.Stop else Icons.Default.PlayArrow,
                    contentDescription = null
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text(if (isMeshActive) "Stop Mesh" else "Start Mesh")
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Peer Metrics Bar
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Card(
                modifier = Modifier.weight(1f),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer)
            ) {
                Column(modifier = Modifier.padding(8.dp)) {
                    Text("Connected Peers", fontSize = 11.sp)
                    Text("${connectedPeers.size}", fontWeight = FontWeight.Bold, fontSize = 18.sp)
                }
            }
            Card(
                modifier = Modifier.weight(1f),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.tertiaryContainer)
            ) {
                Column(modifier = Modifier.padding(8.dp)) {
                    Text("Sent / Received", fontSize = 11.sp)
                    Text("$sentCount / $receivedCount", fontWeight = FontWeight.Bold, fontSize = 18.sp)
                }
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Send Test Packet Button
        Button(
            onClick = {
                val reportSnippet = when (selectedRole) {
                    "PHONE_A" -> "S2 Report (urg=4, ppl=120, TRUCK)"
                    "PHONE_B" -> "Ping from Relay B"
                    else -> "Hello from Gateway C"
                }
                manager.sendTestPacket(reportSnippet)
            },
            modifier = Modifier.fillMaxWidth(),
            enabled = isMeshActive && connectedPeers.isNotEmpty()
        ) {
            Icon(Icons.Default.Send, contentDescription = null)
            Spacer(modifier = Modifier.width(6.dp))
            Text("Send Packet to Connected Peers")
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Live Log Stream
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f),
            shape = RoundedCornerShape(12.dp),
            color = Color(0xFF141B1A)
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
                        text = "PEER & PACKET LOG",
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
                        .padding(8.dp),
                    reverseLayout = true
                ) {
                    items(logs) { logLine ->
                        Text(
                            text = logLine,
                            color = when {
                                logLine.contains("★") -> Color(0xFF69F0AE)
                                logLine.contains("Connected") -> Color(0xFF40C4FF)
                                logLine.contains("failed") || logLine.contains("error") -> Color(0xFFFF8A80)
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
