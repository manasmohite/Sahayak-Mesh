package com.sp19.sahayakmesh.slice

import android.content.Context
import android.util.Log
import com.google.android.gms.nearby.Nearby
import com.google.android.gms.nearby.connection.*
import com.sp19.sahayakmesh.crypto.DeviceSecurityManager
import com.sp19.sahayakmesh.crypto.SecurityMode
import com.sp19.sahayakmesh.gateway.GatewayBridgeClient
import com.sp19.sahayakmesh.mesh.EpidemicRouter
import com.sp19.sahayakmesh.mesh.HighWaterCodec
import com.sp19.sahayakmesh.mesh.NodeIdentity
import com.sp19.sahayakmesh.mesh.NodeRole
import com.sp19.sahayakmesh.mesh.PaarRouter
import com.sp19.sahayakmesh.mesh.PeerContext
import com.sp19.sahayakmesh.mesh.RoutingMode
import com.sp19.sahayakmesh.mesh.TopologyConfig
import com.sp19.sahayakmesh.spike.nearby.PacketModel
import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import com.sp19.sahayakmesh.spike.nearby.TransferAck
import com.sp19.sahayakmesh.store.OutboxRecord
import com.sp19.sahayakmesh.store.OutboxStore
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONArray
import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.util.UUID

enum class AppMode {
    VOLUNTEER,   // Field node: creates reports, receives plans
    RELAY,       // Transit relay node: buffers & syncs via active routing policy
    HQ_GATEWAY   // HQ gateway node: forwards verified reports to laptop over USB
}

class VerticalSliceManager(
    private val context: Context,
    val outboxStore: OutboxStore = OutboxStore(context),
    val gatewayBridge: GatewayBridgeClient = GatewayBridgeClient(),
    val securityManager: DeviceSecurityManager = DeviceSecurityManager(
        securityMode = SecurityMode.TRUSTED_COOPERATIVE_DEV,
        devOriginId = loadOrCreateStableNodeId(context)
    ),
    var topologyConfig: TopologyConfig = TopologyConfig(mode = TopologyConfig.TopologyMode.RELAY_CHAIN_ABC),
    initialRoutingMode: RoutingMode = RoutingMode.PAAR,
    var contactByteBudget: Int = PeerContext.DEFAULT_CONTACT_BYTE_BUDGET,
    private val clockSec: () -> Long = { System.currentTimeMillis() / 1000 }
) {
    companion object {
        private const val TAG = "VerticalSlice"
        const val SERVICE_ID = "com.sp19.sahayakmesh"
        private const val PREFS_NAME = "sahayak_node_identity"
        private const val KEY_NODE_ID = "stable_node_id_hex"

        private fun loadOrCreateStableNodeId(context: Context): String {
            val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            val existing = prefs.getString(KEY_NODE_ID, null)
            if (existing != null && existing.matches(Regex("^[a-fA-F0-9]{16,64}$"))) {
                return existing.lowercase()
            }
            val generated = PacketV2Model.randomHex128().substring(0, 16)
            prefs.edit().putString(KEY_NODE_ID, generated).apply()
            return generated
        }
    }

    private val connectionsClient = Nearby.getConnectionsClient(context)
    val epidemicRouter = EpidemicRouter(outboxStore)
    private val coroutineScope = CoroutineScope(Dispatchers.Main + SupervisorJob())

    var routingMode: RoutingMode = initialRoutingMode
        private set

    // Active v2 routing policy rebuilt whenever mode or identity changes.
    private var activePolicy: PaarRouter = buildPolicy(AppMode.VOLUNTEER, routingMode)

    // Map Nearby payloadId -> transferId for onPayloadTransferUpdate tracking.
    private val inFlightPayloadTransfers = mutableMapOf<Long, String>()

    // Map transient Nearby endpoint_id -> stable peer NodeIdentity.
    private val endpointIdentities = mutableMapOf<String, NodeIdentity>()

    // Pending gateway retry queue (msg_id -> PacketModel / PacketV2Model JSON)
    private val gatewayRetryQueue = linkedMapOf<String, PacketModel>()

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

    val localNodeId: String
        get() = securityManager.activeOriginId

    val nodeName: String
        get() = "${currentRole().name}_${localNodeId.take(8)}"

    private fun currentRole(): NodeRole = when (_appMode.value) {
        AppMode.VOLUNTEER -> NodeRole.FIELD
        AppMode.RELAY -> NodeRole.RELAY
        AppMode.HQ_GATEWAY -> NodeRole.HQ_GATEWAY
    }

    private fun buildPolicy(appMode: AppMode, mode: RoutingMode): PaarRouter {
        val role = when (appMode) {
            AppMode.VOLUNTEER -> NodeRole.FIELD
            AppMode.RELAY -> NodeRole.RELAY
            AppMode.HQ_GATEWAY -> NodeRole.HQ_GATEWAY
        }
        val effectiveMode = if (mode == RoutingMode.LEGACY) RoutingMode.EPIDEMIC else mode
        return PaarRouter(
            mode = effectiveMode,
            localNode = NodeIdentity(localNodeId, "${role.name}_${localNodeId.take(8)}", role),
            store = outboxStore,
            packetVerifier = { pkt -> securityManager.verifyPacketV2(pkt, null) }
        )
    }

    fun setMode(mode: AppMode) {
        if (_isMeshActive.value) stopMesh()
        _appMode.value = mode
        activePolicy = buildPolicy(mode, routingMode)
        refreshOutbox()
        appendLog("Switched to mode: $mode (Stable ID: $localNodeId, Routing: $routingMode)")
    }

    fun setRoutingMode(mode: RoutingMode) {
        routingMode = mode
        activePolicy = buildPolicy(_appMode.value, mode)
        appendLog("Routing policy set to $mode (Security: ${securityManager.securityMode})")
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
                drainGatewayRetryQueue()
            } else {
                appendLog("✗ Laptop USB bridge unreachable. Ensure 'adb reverse tcp:8000 tcp:8000' is run.")
            }
        }
    }

    fun startMesh() {
        if (_isMeshActive.value) return
        appendLog("Starting Sahayak Mesh ($nodeName, Policy=$routingMode, Topology=${topologyConfig.mode})...")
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
        endpointIdentities.clear()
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

    private fun parsePeerRole(endpointName: String): NodeRole? = when {
        endpointName.startsWith("FIELD_") || endpointName == "PHONE_A" -> NodeRole.FIELD
        endpointName.startsWith("RELAY_") || endpointName == "PHONE_B" -> NodeRole.RELAY
        endpointName.startsWith("HQ_GATEWAY_") || endpointName == "PHONE_C" -> NodeRole.HQ_GATEWAY
        else -> null
    }

    private val endpointDiscoveryCallback = object : EndpointDiscoveryCallback() {
        override fun onEndpointFound(endpointId: String, info: DiscoveredEndpointInfo) {
            val peerName = info.endpointName
            val peerRole = parsePeerRole(peerName)
            if (peerRole == null) {
                appendLog("Ignoring unknown peer format '$peerName'")
                return
            }
            val peerIdSuffix = peerName.substringAfterLast("_", "")
            val shouldConnect = topologyConfig.shouldConnect(currentRole(), peerIdSuffix, peerRole)
            if (!shouldConnect) {
                appendLog("Ignoring '$peerName' (topology=${topologyConfig.mode})")
                return
            }

            // Deterministic tie-break using advertised name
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
            val peerRole = parsePeerRole(info.endpointName)
            if (peerRole == null) {
                appendLog("Rejecting unrecognized peer '${info.endpointName}'")
                connectionsClient.rejectConnection(endpointId)
                return
            }
            appendLog("Accepting peer '${info.endpointName}' (transient endpoint=$endpointId)")
            connectionsClient.acceptConnection(endpointId, payloadCallback)
        }

        override fun onConnectionResult(endpointId: String, result: ConnectionResolution) {
            when (result.status.statusCode) {
                ConnectionsStatusCodes.STATUS_OK -> {
                    _connectedPeers.value = _connectedPeers.value + (endpointId to "Peer_$endpointId")
                    appendLog("✓ Connected to: $endpointId. Exchanging summary vector...")
                    outboxStore.recordPeerSync(endpointId, "Peer_$endpointId")
                    sendSummaryVector(endpointId)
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
            endpointIdentities.remove(endpointId)
            appendLog("Disconnected: $endpointId")
        }
    }

    private fun sendSummaryVector(endpointId: String) {
        val text = if (routingMode == RoutingMode.LEGACY) {
            epidemicRouter.createSummaryVectorJson()
        } else {
            val sv = activePolicy.createSummaryVector(clockSec())
            JSONObject().apply {
                put("type", "SUMMARY_VECTOR_V2")
                put("sender_node_id", sv.senderNodeId)
                put("sender_role", sv.senderRole.name)
                put("held_ids", JSONArray(sv.heldMsgIds))
                put("delivered_acks", JSONArray(sv.deliveredAckIds))
                // Compact 10-byte/entry high-water table sent ONLY in cooperative dev mode.
                if (securityManager.securityMode == SecurityMode.TRUSTED_COOPERATIVE_DEV &&
                    sv.claimedHighWater.isNotEmpty()
                ) {
                    put("hw_table_b64", HighWaterCodec.encodeBase64(sv.claimedHighWater))
                }
            }.toString()
        }
        connectionsClient.sendPayload(
            endpointId,
            Payload.fromBytes(text.toByteArray(StandardCharsets.UTF_8))
        )
    }

    /**
     * Single unified send path: ALWAYS routes through activePolicy (never bypasses router!).
     */
    private fun syncWithPeer(endpointId: String, peer: PeerContext) {
        val now = clockSec()
        val candidates = activePolicy.selectTransfers(peer, now)
        appendLog("Policy $routingMode selected ${candidates.size} transfer(s) for ${peer.peerNodeId}")
        for (c in candidates) {
            val envelope = JSONObject().apply {
                put("type", "TRANSFER_V2")
                put("transfer_id", c.transferRecord.transferId)
                put("from_node_id", c.transferRecord.fromNodeId)
                put("hop_count", c.transferRecord.hopCount)
                put("tokens_granted", c.transferRecord.tokensAllocated)
                put("packet", JSONObject(c.packet.toJsonString()))
            }.toString()
            val payload = Payload.fromBytes(envelope.toByteArray(StandardCharsets.UTF_8))
            inFlightPayloadTransfers[payload.id] = c.transferRecord.transferId
            connectionsClient.sendPayload(endpointId, payload)
        }
        refreshOutbox()
    }

    private val payloadCallback = object : PayloadCallback() {
        override fun onPayloadReceived(endpointId: String, payload: Payload) {
            if (payload.type != Payload.Type.BYTES) return
            val bytes = payload.asBytes() ?: return
            val text = String(bytes, StandardCharsets.UTF_8)
            val now = clockSec()

            // Case 1: v2 Summary Vector
            try {
                val json = JSONObject(text)
                when (json.optString("type")) {
                    "SUMMARY_VECTOR_V2" -> {
                        val senderId = json.getString("sender_node_id")
                        val senderRole = NodeRole.valueOf(json.getString("sender_role"))
                        val heldArr = json.optJSONArray("held_ids") ?: JSONArray()
                        val held = (0 until heldArr.length()).map { heldArr.getString(it) }.toSet()
                        val ackArr = json.optJSONArray("delivered_acks") ?: JSONArray()
                        for (i in 0 until ackArr.length()) {
                            outboxStore.markDeliveredToHq(ackArr.getString(i), senderId, now)
                        }
                        // Decode peer 10-byte/entry high-water table ONLY in cooperative dev mode.
                        // Never trust unverified peer high-water claims in AUTHENTICATED_E2E mode.
                        val peerHighWater: Map<String, Int> =
                            if (securityManager.securityMode == SecurityMode.TRUSTED_COOPERATIVE_DEV &&
                                json.has("hw_table_b64")
                            ) {
                                try {
                                    HighWaterCodec.decodeBase64(json.optString("hw_table_b64", ""))
                                } catch (_: Exception) {
                                    emptyMap()
                                }
                            } else {
                                emptyMap()
                            }
                        endpointIdentities[endpointId] = NodeIdentity(senderId, "${senderRole.name}_${senderId.take(8)}", senderRole)
                        _connectedPeers.value = _connectedPeers.value + (endpointId to senderId.take(8))
                        syncWithPeer(
                            endpointId,
                            PeerContext(
                                endpointId = endpointId,
                                peerNodeId = senderId,
                                peerRole = senderRole,
                                contactTimeSec = now,
                                contactByteBudget = contactByteBudget,
                                heldMsgIds = held,
                                verifiedHighWater = peerHighWater
                            )
                        )
                        return
                    }
                    "TRANSFER_V2" -> {
                        val pkt = PacketV2Model.fromJson(json.getJSONObject("packet").toString()) ?: return
                        val res = activePolicy.onPacketReceived(
                            packet = pkt,
                            transferId = json.getString("transfer_id"),
                            fromNodeId = json.getString("from_node_id"),
                            incomingHopCount = json.getInt("hop_count"),
                            tokensGranted = json.getInt("tokens_granted"),
                            nowSec = now
                        )
                        res.ack?.let { ack ->
                            val ackJson = JSONObject().apply {
                                put("type", "TRANSFER_ACK_V2")
                                put("transfer_id", ack.transferId)
                                put("msg_id", ack.msgId)
                                put("from_node_id", ack.fromNodeId)
                                put("to_node_id", ack.toNodeId)
                                put("is_hq", ack.isDestinationHq)
                                put("accepted", ack.accepted)
                                put("reason", ack.reason)
                            }.toString()
                            connectionsClient.sendPayload(
                                endpointId,
                                Payload.fromBytes(ackJson.toByteArray(StandardCharsets.UTF_8))
                            )
                        }
                        appendLog("v2 RX ${pkt.msgId.take(8)} rev=${pkt.revision} -> ${res.outcome}")
                        refreshOutbox()
                        return
                    }
                    "TRANSFER_ACK_V2" -> {
                        val ack = TransferAck(
                            transferId = json.getString("transfer_id"),
                            msgId = json.getString("msg_id"),
                            fromNodeId = json.getString("from_node_id"),
                            toNodeId = json.getString("to_node_id"),
                            isDestinationHq = json.getBoolean("is_hq"),
                            accepted = json.getBoolean("accepted"),
                            reason = json.getString("reason"),
                            ts = now
                        )
                        activePolicy.onTransferAck(ack, now)
                        appendLog("v2 ACK ${ack.msgId.take(8)} accepted=${ack.accepted} hq=${ack.isDestinationHq}")
                        refreshOutbox()
                        return
                    }
                }
            } catch (_: Exception) {
                // Fall through to legacy v1 handlers
            }

            // Legacy Case 1: v1 Summary Vector
            val summaryVector = EpidemicRouter.parseSummaryVector(text)
            if (summaryVector != null) {
                appendLog("Received legacy summary vector (${summaryVector.size} IDs) from $endpointId")
                val missingPackets = epidemicRouter.selectPacketsToSend(summaryVector)
                for (pkt in missingPackets) {
                    val pktBytes = pkt.toJsonString().toByteArray(StandardCharsets.UTF_8)
                    connectionsClient.sendPayload(endpointId, Payload.fromBytes(pktBytes))
                }
                refreshOutbox()
                return
            }

            // Legacy Case 2: v1 Data Packet
            val packet = PacketModel.fromJson(text)
            if (packet != null) {
                val accepted = epidemicRouter.onPacketReceived(packet, endpointId)
                if (accepted) {
                    appendLog("★ Stored legacy packet ${packet.msgId} (Hops: ${packet.hopCount}, Type: ${packet.type})")
                    refreshOutbox()
                    if (_appMode.value == AppMode.HQ_GATEWAY) {
                        forwardToLaptop(packet)
                    }
                    if (packet.type == "DISPATCH_PLAN") {
                        try {
                            val planJson = JSONObject(packet.body)
                            _receivedDispatchPlan.value = planJson
                            appendLog("★ DISPATCH PLAN ${planJson.optString("plan_id")} DELIVERED")
                        } catch (e: Exception) {
                            appendLog("Error parsing dispatch plan body: ${e.message}")
                        }
                    }
                }
            }
        }

        override fun onPayloadTransferUpdate(endpointId: String, update: PayloadTransferUpdate) {
            val transferId = inFlightPayloadTransfers[update.payloadId] ?: return
            when (update.status) {
                PayloadTransferUpdate.Status.SUCCESS -> {
                    // Note: Nearby transport SUCCESS != durable app-level ACK!
                    // Keep transfer in-flight until TRANSFER_ACK_V2 confirms commit.
                    appendLog("Transport sent payloadId=${update.payloadId} (awaiting app ACK for $transferId)")
                    inFlightPayloadTransfers.remove(update.payloadId)
                }
                PayloadTransferUpdate.Status.FAILURE,
                PayloadTransferUpdate.Status.CANCELED -> {
                    activePolicy.onTransferFailed(transferId, "transport_status_${update.status}", clockSec())
                    appendLog("Transport failed payloadId=${update.payloadId}; marked $transferId for same-peer retry")
                    inFlightPayloadTransfers.remove(update.payloadId)
                }
            }
        }
    }

    private fun forwardToLaptop(packet: PacketModel) {
        coroutineScope.launch {
            appendLog("Forwarding packet ${packet.msgId} to Laptop (POST /report)...")
            val res = gatewayBridge.forwardReportToLaptop(packet)
            if (res.isSuccess) {
                gatewayRetryQueue.remove(packet.msgId)
                outboxStore.updatePacketStatus(packet.msgId, "DELIVERED_TO_HQ")
                appendLog("✓ Packet ${packet.msgId} accepted by HQ laptop! (HTTP ${res.statusCode})")
            } else {
                gatewayRetryQueue[packet.msgId] = packet
                outboxStore.updatePacketStatus(packet.msgId, "GATEWAY_RETRY_PENDING")
                appendLog("✗ Failed to bridge to laptop; queued for retry (${gatewayRetryQueue.size} pending)")
            }
            refreshOutbox()
        }
    }

    private fun drainGatewayRetryQueue() {
        if (gatewayRetryQueue.isEmpty()) return
        val pending = gatewayRetryQueue.values.toList()
        appendLog("Draining ${pending.size} queued gateway retry packet(s)...")
        for (pkt in pending) forwardToLaptop(pkt)
    }

    /**
     * Volunteer Action: Creates a v2 report revision and routes it exclusively via activePolicy.
     */
    fun fileEmergencyReportV2(
        requestId: String = PacketV2Model.randomHex128(),
        revision: Int = 1,
        kind: RevisionKind = RevisionKind.UPSERT,
        shelterId: String = "S2",
        resource: String = "TRUCK",
        canonicalUnit: String = "UNIT",
        qty: Int = 1,
        urgency: Int = 4,
        ttlSec: Long = 72 * 3600L,
        people: Int? = null,
        note: String? = null
    ): PacketV2Model {
        val now = clockSec()
        val expiresAt = now + ttlSec
        val reportJson = JSONObject().apply {
            put("protocol_ver", 2)
            put("request_id", requestId.lowercase())
            put("origin_id", localNodeId)
            put("revision", revision)
            put("kind", kind.name)
            put("origin_ts", now)
            put("expires_at", expiresAt)
            put("as_of_ts", now)
            put("sh", shelterId)
            put("res", resource)
            put("unit", canonicalUnit)
            put("qty", if (kind == RevisionKind.CANCEL) 0 else qty)
            put("urg", urgency)
            if (people != null) put("ppl", people)
            if (note != null) put("note", note)
        }
        val packet = securityManager.packAndSignReportV2(
            reportJson = reportJson,
            requestId = requestId,
            revision = revision,
            kind = kind,
            originTs = now,
            expiresAt = expiresAt,
            urgency = urgency
        )
        activePolicy.originatePacket(packet, now)
        appendLog("Filed v2 report ${packet.msgId.take(8)} req=${requestId.take(8)} rev=$revision ($kind)")
        refreshOutbox()

        // Trigger policy-controlled sync with connected peers (never bypasses policy!)
        for ((epId, _) in _connectedPeers.value) {
            sendSummaryVector(epId)
        }
        return packet
    }

    /**
     * Legacy helper preserved for baseline UI calls; routes via outbox + summary vector (no direct bypass).
     */
    fun fileEmergencyReport(
        shelterId: String = "S2",
        resource: String = "TRUCK",
        qty: Int = 1,
        urgency: Int = 4,
        people: Int = 120,
        note: String = "road flooded, elderly stranded"
    ): PacketModel {
        val randomHexId = UUID.randomUUID().toString().replace("-", "").substring(0, 16)
        val now = clockSec()
        val reportJson = JSONObject().apply {
            put("v", 1)
            put("id", randomHexId)
            put("ts", now)
            put("sh", shelterId)
            put("res", resource)
            put("qty", qty)
            put("urg", urgency)
            put("ppl", people)
            put("loc", JSONArray().apply { put(18.5204); put(73.8567) })
            put("note", note)
        }
        val packet = PacketModel(
            magic = "SMSH",
            ver = 1,
            msgId = randomHexId,
            type = "REPORT",
            signerId = localNodeId.take(8),
            hopCount = 0,
            body = reportJson.toString()
        )
        outboxStore.insertPacket(packet, source = "LOCAL", status = "QUEUED")
        appendLog("Filed legacy report $randomHexId for $shelterId ($resource qty=$qty urg=$urgency)")
        refreshOutbox()

        for (epId in _connectedPeers.value.keys) {
            sendSummaryVector(epId)
        }
        return packet
    }

    /**
     * HQ Gateway Action: Fetches pending plan from laptop and injects with valid hex msg_id.
     */
    fun fetchAndBroadcastDispatchPlan() {
        coroutineScope.launch {
            appendLog("Fetching pending dispatch plan from laptop...")
            val planJson = gatewayBridge.fetchPendingDispatchPlan()
            if (planJson != null) {
                val planId = planJson.optString("plan_id", "p001")
                val wireHexMsgId = PacketV2Model.randomHex128().substring(0, 16)
                val packet = PacketModel(
                    magic = "SMSH",
                    ver = 1,
                    msgId = wireHexMsgId,
                    type = "DISPATCH_PLAN",
                    signerId = localNodeId.take(8),
                    hopCount = 0,
                    body = planJson.toString()
                )
                outboxStore.insertPacket(packet, source = "HQ_GATEWAY", status = "BROADCASTING")
                refreshOutbox()
                appendLog("✓ Injected plan $planId (wire msg_id=$wireHexMsgId) into mesh outbox.")
                for (epId in _connectedPeers.value.keys) {
                    sendSummaryVector(epId)
                }
            } else {
                appendLog("No pending dispatch plan on laptop.")
            }
        }
    }

    fun clearAllData() {
        outboxStore.clearAll()
        gatewayRetryQueue.clear()
        refreshOutbox()
        appendLog("Outbox, v2 high-water & seen storage wiped clean.")
    }
}
