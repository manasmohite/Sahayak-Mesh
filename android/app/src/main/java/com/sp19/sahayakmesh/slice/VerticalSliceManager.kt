package com.sp19.sahayakmesh.slice

import android.content.Context
import android.util.Log
import com.google.android.gms.nearby.Nearby
import com.google.android.gms.nearby.connection.*
import com.sp19.sahayakmesh.gateway.GatewayBridgeClient
import com.sp19.sahayakmesh.mesh.EpidemicRouter
import com.sp19.sahayakmesh.spike.nearby.PacketModel
import com.sp19.sahayakmesh.store.OutboxRecord
import com.sp19.sahayakmesh.store.OutboxStore
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.util.UUID

enum class AppMode {
    VOLUNTEER,   // Phone A: Creates reports, receives plans
    RELAY,       // Phone B: Buffers & syncs packets epidemic-style
    HQ_GATEWAY   // Phone C: Listens to mesh, forwards to laptop over USB
}

class VerticalSliceManager(
    private val context: Context,
    val outboxStore: OutboxStore = OutboxStore(context),
    val gatewayBridge: GatewayBridgeClient = GatewayBridgeClient()
) {
    companion object {
        private const val TAG = "VerticalSlice"
        const val SERVICE_ID = "com.sp19.sahayakmesh"
    }

    private val connectionsClient = Nearby.getConnectionsClient(context)
    val epidemicRouter = EpidemicRouter(outboxStore)
    private val coroutineScope = CoroutineScope(Dispatchers.Main + SupervisorJob())

    // Observable states
    private val _appMode = MutableStateFlow(AppMode.VOLUNTEER)
    val appMode: StateFlow<AppMode> = _appMode.asStateFlow()

    private val _isMeshActive = MutableStateFlow(false)
    val isMeshActive: StateFlow<Boolean> = _isMeshActive.asStateFlow()

    private val _connectedPeers = MutableStateFlow<Map<String, String>>(emptyMap())
    val connectedPeers: StateFlow<Map<String, String>> = _connectedPeers.asStateFlow()

    private val _outboxRecords = MutableStateFlow<List<OutboxRecord>>(emptyList())
    val outboxRecords: StateFlow<List<OutboxRecord>> = _outboxRecords.asStateFlow()

    private val _logs = MutableStateFlow<List<String>>(emptyList())
    val logs: StateFlow<List<String>> = _logs.asStateFlow()

    private val _laptopBridgeOnline = MutableStateFlow(false)
    val laptopBridgeOnline: StateFlow<Boolean> = _laptopBridgeOnline.asStateFlow()

    private val _receivedDispatchPlan = MutableStateFlow<JSONObject?>(null)
    val receivedDispatchPlan: StateFlow<JSONObject?> = _receivedDispatchPlan.asStateFlow()

    val nodeName: String
        get() = when (_appMode.value) {
            AppMode.VOLUNTEER -> "PHONE_A"
            AppMode.RELAY -> "PHONE_B"
            AppMode.HQ_GATEWAY -> "PHONE_C"
        }

    fun setMode(mode: AppMode) {
        if (_isMeshActive.value) stopMesh()
        _appMode.value = mode
        refreshOutbox()
        appendLog("Switched to mode: $mode (Identity: $nodeName)")
    }

    fun appendLog(msg: String) {
        Log.i(TAG, msg)
        val timestamp = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()).format(java.util.Date())
        val formatted = "[$timestamp] $msg"
        _logs.value = listOf(formatted) + _logs.value.take(99)
    }

    fun refreshOutbox() {
        _outboxRecords.value = outboxStore.getOutboxRecords()
    }

    fun checkLaptopBridge() {
        coroutineScope.launch {
            val ok = gatewayBridge.checkHealth()
            _laptopBridgeOnline.value = ok
            if (ok) {
                appendLog("✓ Laptop USB bridge connected (http://127.0.0.1:8000)")
            } else {
                appendLog("✗ Laptop USB bridge unreachable. Ensure 'adb reverse tcp:8000 tcp:8000' is run.")
            }
        }
    }

    fun startMesh() {
        if (_isMeshActive.value) return
        appendLog("Starting Vertical Slice Mesh ($nodeName)...")
        refreshOutbox()
        startAdvertising()
        startDiscovery()
        _isMeshActive.value = true

        if (_appMode.value == AppMode.HQ_GATEWAY) {
            checkLaptopBridge()
        }
    }

    fun stopMesh() {
        appendLog("Stopping mesh...")
        connectionsClient.stopAdvertising()
        connectionsClient.stopDiscovery()
        connectionsClient.stopAllEndpoints()
        _connectedPeers.value = emptyMap()
        _isMeshActive.value = false
    }

    private fun startAdvertising() {
        val advertisingOptions = AdvertisingOptions.Builder()
            .setStrategy(Strategy.P2P_CLUSTER)
            .setLowPower(true)
            .build()

        connectionsClient.startAdvertising(
            nodeName,
            SERVICE_ID,
            connectionLifecycleCallback,
            advertisingOptions
        ).addOnSuccessListener {
            appendLog("Advertising as '$nodeName'")
        }.addOnFailureListener { e ->
            appendLog("Advertising error: ${e.message}")
        }
    }

    private fun startDiscovery() {
        val discoveryOptions = DiscoveryOptions.Builder()
            .setStrategy(Strategy.P2P_CLUSTER)
            .setLowPower(true)
            .build()

        connectionsClient.startDiscovery(
            SERVICE_ID,
            endpointDiscoveryCallback,
            discoveryOptions
        ).addOnSuccessListener {
            appendLog("Discovering mesh peers...")
        }.addOnFailureListener { e ->
            appendLog("Discovery error: ${e.message}")
        }
    }

    private val endpointDiscoveryCallback = object : EndpointDiscoveryCallback() {
        override fun onEndpointFound(endpointId: String, info: DiscoveredEndpointInfo) {
            val peerName = info.endpointName
            appendLog("Discovered peer: '$peerName'")

            // Software topology rule:
            // Phone A only connects to Phone B
            // Phone C only connects to Phone B
            // Phone B connects to both
            val shouldConnect = when (_appMode.value) {
                AppMode.VOLUNTEER -> peerName == "PHONE_B"
                AppMode.HQ_GATEWAY -> peerName == "PHONE_B"
                AppMode.RELAY -> peerName == "PHONE_A" || peerName == "PHONE_C"
            }

            if (!shouldConnect) {
                appendLog("Ignoring '$peerName' (forced multi-hop topology)")
                return
            }

            // Tie-break: greater name initiates
            if (nodeName > peerName) {
                appendLog("Requesting connection to '$peerName'...")
                connectionsClient.requestConnection(
                    nodeName,
                    endpointId,
                    connectionLifecycleCallback
                ).addOnFailureListener { e ->
                    appendLog("Connection to '$peerName' failed: ${e.message}")
                }
            }
        }

        override fun onEndpointLost(endpointId: String) {
            appendLog("Lost endpoint: $endpointId")
        }
    }

    private val connectionLifecycleCallback = object : ConnectionLifecycleCallback() {
        override fun onConnectionInitiated(endpointId: String, info: ConnectionInfo) {
            appendLog("Connection initiated from '${info.endpointName}'. Auto-accepting...")
            connectionsClient.acceptConnection(endpointId, payloadCallback)
        }

        override fun onConnectionResult(endpointId: String, result: ConnectionResolution) {
            when (result.status.statusCode) {
                ConnectionsStatusCodes.STATUS_OK -> {
                    _connectedPeers.value = _connectedPeers.value + (endpointId to "Peer_$endpointId")
                    appendLog("✓ Connected to: $endpointId. Exchanging summary vectors...")
                    epidemicRouter.onEncounter(endpointId, "Peer_$endpointId")

                    // Step 1 of epidemic sync: send local summary vector
                    val summaryJson = epidemicRouter.createSummaryVectorJson()
                    connectionsClient.sendPayload(
                        endpointId,
                        Payload.fromBytes(summaryJson.toByteArray(StandardCharsets.UTF_8))
                    )
                }
                ConnectionsStatusCodes.STATUS_CONNECTION_REJECTED -> {
                    appendLog("Connection rejected: $endpointId")
                }
                ConnectionsStatusCodes.STATUS_ERROR -> {
                    appendLog("Connection error: $endpointId")
                }
            }
        }

        override fun onDisconnected(endpointId: String) {
            _connectedPeers.value = _connectedPeers.value - endpointId
            appendLog("Disconnected: $endpointId")
        }
    }

    private val payloadCallback = object : PayloadCallback() {
        override fun onPayloadReceived(endpointId: String, payload: Payload) {
            if (payload.type != Payload.Type.BYTES) return
            val bytes = payload.asBytes() ?: return
            val text = String(bytes, StandardCharsets.UTF_8)

            // Case 1: Received Summary Vector
            val summaryVector = EpidemicRouter.parseSummaryVector(text)
            if (summaryVector != null) {
                appendLog("Received summary vector (${summaryVector.size} IDs) from $endpointId")
                val missingPackets = epidemicRouter.selectPacketsToSend(summaryVector)
                appendLog("Sending ${missingPackets.size} missing packet(s) to $endpointId")

                for (pkt in missingPackets) {
                    val pktBytes = pkt.toJsonString().toByteArray(StandardCharsets.UTF_8)
                    connectionsClient.sendPayload(endpointId, Payload.fromBytes(pktBytes))
                }
                refreshOutbox()
                return
            }

            // Case 2: Received Data Packet
            val packet = PacketModel.fromJson(text)
            if (packet != null) {
                val accepted = epidemicRouter.onPacketReceived(packet, endpointId)
                if (accepted) {
                    appendLog("★ Stored packet ${packet.msgId} (Hops: ${packet.hopCount}, Type: ${packet.type})")
                    refreshOutbox()

                    // If HQ Gateway: Immediately forward to Laptop via USB bridge!
                    if (_appMode.value == AppMode.HQ_GATEWAY) {
                        forwardToLaptop(packet)
                    }

                    // If Dispatch Plan arrived at Field Shelter:
                    if (packet.type == "DISPATCH_PLAN") {
                        try {
                            val planJson = JSONObject(packet.body)
                            _receivedDispatchPlan.value = planJson
                            appendLog("★ DISPATCH PLAN ${planJson.optString("plan_id")} DELIVERED DOWN THE MESH! (Hops: ${packet.hopCount})")
                        } catch (e: Exception) {
                            appendLog("Error parsing dispatch plan body: ${e.message}")
                        }
                    }
                } else {
                    appendLog("Dropped packet ${packet.msgId} (duplicate or expired)")
                }
            }
        }

        override fun onPayloadTransferUpdate(endpointId: String, update: PayloadTransferUpdate) {}
    }

    private fun forwardToLaptop(packet: PacketModel) {
        coroutineScope.launch {
            appendLog("Forwarding packet ${packet.msgId} to Laptop (POST /report)...")
            val res = gatewayBridge.forwardReportToLaptop(packet)
            if (res.isSuccess) {
                outboxStore.updatePacketStatus(packet.msgId, "DELIVERED_TO_HQ")
                appendLog("✓ Packet ${packet.msgId} accepted by HQ laptop! (HTTP ${res.statusCode})")
            } else {
                appendLog("✗ Failed to bridge to laptop: ${res.errorMessage ?: res.responseBody}")
            }
            refreshOutbox()
        }
    }

    /**
     * Volunteer Action: Creates emergency report, wraps in packet, and saves to Outbox.
     */
    fun fileEmergencyReport(
        shelterId: String = "S2",
        resource: String = "TRUCK",
        qty: Int = 1,
        urgency: Int = 4,
        people: Int = 120,
        note: String = "road flooded, elderly stranded"
    ): PacketModel {
        val randomHexId = UUID.randomUUID().toString().replace("-", "").substring(0, 8)
        val now = System.currentTimeMillis() / 1000

        val reportJson = JSONObject().apply {
            put("v", 1)
            put("id", randomHexId)
            put("ts", now)
            put("sh", shelterId)
            put("res", resource)
            put("qty", qty)
            put("urg", urgency)
            put("ppl", people)
            put("loc", org.json.JSONArray().apply { put(18.5204); put(73.8567) })
            put("note", note)
        }

        val packet = PacketModel(
            magic = "SMSH",
            ver = 1,
            msgId = randomHexId,
            type = "REPORT",
            signerId = "11223344",
            hopCount = 0,
            body = reportJson.toString()
        )

        outboxStore.insertPacket(packet, source = "LOCAL", status = "QUEUED")
        appendLog("Filed report $randomHexId for $shelterId ($resource qty=$qty urg=$urgency)")
        refreshOutbox()

        // If peers already connected, sync immediately
        val peers = _connectedPeers.value.keys
        if (peers.isNotEmpty()) {
            val bytes = packet.toJsonString().toByteArray(StandardCharsets.UTF_8)
            for (p in peers) {
                connectionsClient.sendPayload(p, Payload.fromBytes(bytes))
                outboxStore.incrementRelayedCount(packet.msgId)
            }
            appendLog("Relayed report $randomHexId to ${peers.size} connected peer(s)")
            refreshOutbox()
        }

        return packet
    }

    /**
     * HQ Gateway Action: Fetches pending plan from Laptop USB bridge and broadcasts into the mesh.
     */
    fun fetchAndBroadcastDispatchPlan() {
        coroutineScope.launch {
            appendLog("Fetching pending dispatch plan from laptop...")
            val planJson = gatewayBridge.fetchPendingDispatchPlan()
            if (planJson != null) {
                val planId = planJson.optString("plan_id", "p001")
                val packet = PacketModel(
                    magic = "SMSH",
                    ver = 1,
                    msgId = "plan_$planId",
                    type = "DISPATCH_PLAN",
                    signerId = "99887766", // HQ signer
                    hopCount = 0,
                    body = planJson.toString()
                )

                outboxStore.insertPacket(packet, source = "HQ_GATEWAY", status = "BROADCASTING")
                refreshOutbox()
                appendLog("✓ Injected plan $planId into mesh outbox.")

                val peers = _connectedPeers.value.keys
                if (peers.isNotEmpty()) {
                    val bytes = packet.toJsonString().toByteArray(StandardCharsets.UTF_8)
                    for (p in peers) {
                        connectionsClient.sendPayload(p, Payload.fromBytes(bytes))
                    }
                    appendLog("Relayed plan $planId to ${peers.size} peer(s) down the mesh")
                }
            } else {
                appendLog("No pending dispatch plan on laptop.")
            }
        }
    }

    fun clearAllData() {
        outboxStore.clearAll()
        refreshOutbox()
        appendLog("Outbox & seen storage wiped clean.")
    }
}
