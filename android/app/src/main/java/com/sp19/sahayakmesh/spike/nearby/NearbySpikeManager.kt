package com.sp19.sahayakmesh.spike.nearby

import android.content.Context
import android.util.Log
import com.google.android.gms.nearby.Nearby
import com.google.android.gms.nearby.connection.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.nio.charset.StandardCharsets

data class PeerInfo(
    val endpointId: String,
    val endpointName: String,
    val connectedAt: Long = System.currentTimeMillis()
)

class NearbySpikeManager(private val context: Context) {

    companion object {
        private const val TAG = "NearbySpike"
        const val SERVICE_ID = "com.sp19.sahayakmesh"
    }

    private val connectionsClient = Nearby.getConnectionsClient(context)

    // Observable states for UI
    private val _isMeshActive = MutableStateFlow(false)
    val isMeshActive: StateFlow<Boolean> = _isMeshActive.asStateFlow()

    private val _connectedPeers = MutableStateFlow<Map<String, PeerInfo>>(emptyMap())
    val connectedPeers: StateFlow<Map<String, PeerInfo>> = _connectedPeers.asStateFlow()

    private val _logs = MutableStateFlow<List<String>>(emptyList())
    val logs: StateFlow<List<String>> = _logs.asStateFlow()

    private val _packetsSentCount = MutableStateFlow(0)
    val packetsSentCount: StateFlow<Int> = _packetsSentCount.asStateFlow()

    private val _packetsReceivedCount = MutableStateFlow(0)
    val packetsReceivedCount: StateFlow<Int> = _packetsReceivedCount.asStateFlow()

    // Configurable Node Settings
    var nodeName: String = "PHONE_A"
    var allowlist: Set<String> = emptySet() // e.g. setOf("PHONE_B") to force multi-hop
    var isRelayMode: Boolean = false // If true, forwards packets to all other connected peers
    var enforceAllowlist: Boolean = true

    // Replay / Seen cache
    private val seenMsgIds = mutableSetOf<String>()

    fun appendLog(msg: String) {
        Log.i(TAG, msg)
        val timestamp = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()).format(java.util.Date())
        val formatted = "[$timestamp] $msg"
        _logs.value = listOf(formatted) + _logs.value.take(99)
    }

    fun startMesh() {
        if (_isMeshActive.value) return
        seenMsgIds.clear()
        appendLog("Starting mesh node '$nodeName' (P2P_CLUSTER low-power)...")
        startAdvertising()
        startDiscovery()
        _isMeshActive.value = true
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
            appendLog("Advertising failed: ${e.message}")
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
            appendLog("Discovering nearby peers...")
        }.addOnFailureListener { e ->
            appendLog("Discovery failed: ${e.message}")
        }
    }

    // Callbacks
    private val endpointDiscoveryCallback = object : EndpointDiscoveryCallback() {
        override fun onEndpointFound(endpointId: String, info: DiscoveredEndpointInfo) {
            val peerName = info.endpointName
            appendLog("Discovered peer: '$peerName' ($endpointId)")

            // Software allowlist check to force multi-hop
            if (enforceAllowlist && allowlist.isNotEmpty() && !allowlist.contains(peerName)) {
                appendLog("Ignoring '$peerName' (not in allowlist for $nodeName)")
                return
            }

            // Tie-breaker to prevent duplicate simultaneous connection requests:
            // Only request connection if our nodeName > peerName
            if (nodeName > peerName) {
                appendLog("Initiating connection to '$peerName'...")
                connectionsClient.requestConnection(
                    nodeName,
                    endpointId,
                    connectionLifecycleCallback
                ).addOnFailureListener { e ->
                    appendLog("Connection request to '$peerName' failed: ${e.message}")
                }
            }
        }

        override fun onEndpointLost(endpointId: String) {
            appendLog("Lost discovered endpoint $endpointId")
        }
    }

    private val connectionLifecycleCallback = object : ConnectionLifecycleCallback() {
        override fun onConnectionInitiated(endpointId: String, info: ConnectionInfo) {
            val peerName = info.endpointName
            appendLog("Connection initiated from '$peerName'. Auto-accepting...")
            connectionsClient.acceptConnection(endpointId, payloadCallback)
        }

        override fun onConnectionResult(endpointId: String, result: ConnectionResolution) {
            when (result.status.statusCode) {
                ConnectionsStatusCodes.STATUS_OK -> {
                    val peer = PeerInfo(endpointId, "Peer_$endpointId")
                    _connectedPeers.value = _connectedPeers.value + (endpointId to peer)
                    appendLog("Connected to peer: $endpointId!")
                }
                ConnectionsStatusCodes.STATUS_CONNECTION_REJECTED -> {
                    appendLog("Connection rejected: $endpointId")
                }
                ConnectionsStatusCodes.STATUS_ERROR -> {
                    appendLog("Connection error with: $endpointId")
                }
            }
        }

        override fun onDisconnected(endpointId: String) {
            _connectedPeers.value = _connectedPeers.value - endpointId
            appendLog("Peer disconnected: $endpointId")
        }
    }

    private val payloadCallback = object : PayloadCallback() {
        override fun onPayloadReceived(endpointId: String, payload: Payload) {
            if (payload.type == Payload.Type.BYTES) {
                val bytes = payload.asBytes() ?: return
                val jsonStr = String(bytes, StandardCharsets.UTF_8)
                val packet = PacketModel.fromJson(jsonStr)

                if (packet == null) {
                    appendLog("Received unparseable payload from $endpointId (${bytes.size} bytes)")
                    return
                }

                _packetsReceivedCount.value += 1

                // Deduplication check
                if (seenMsgIds.contains(packet.msgId)) {
                    appendLog("Duplicate packet ${packet.msgId} dropped (already seen)")
                    return
                }
                seenMsgIds.add(packet.msgId)

                // Increment hop count
                packet.hopCount += 1
                appendLog("★ Packet ${packet.msgId} received! Hops=${packet.hopCount}, Body='${packet.body}'")

                // If this node is acting as Relay (Phone B), forward to other peers!
                if (isRelayMode) {
                    forwardPacketToOtherPeers(packet, excludeEndpointId = endpointId)
                }
            }
        }

        override fun onPayloadTransferUpdate(endpointId: String, update: PayloadTransferUpdate) {
            // Can be used for transfer progress of large payloads
        }
    }

    fun sendTestPacket(body: String = "Test packet from $nodeName"): PacketModel? {
        val peers = _connectedPeers.value.keys
        if (peers.isEmpty()) {
            appendLog("Cannot send: No peers connected!")
            return null
        }

        val packet = PacketModel(
            type = "REPORT",
            signerId = "11223344",
            hopCount = 0,
            body = body
        )
        seenMsgIds.add(packet.msgId)

        val bytes = packet.toJsonString().toByteArray(StandardCharsets.UTF_8)
        val payload = Payload.fromBytes(bytes)

        for (endpoint in peers) {
            connectionsClient.sendPayload(endpoint, payload)
        }

        _packetsSentCount.value += 1
        appendLog("Sent packet ${packet.msgId} to ${peers.size} peer(s) (${bytes.size} bytes)")
        return packet
    }

    private fun forwardPacketToOtherPeers(packet: PacketModel, excludeEndpointId: String) {
        val peers = _connectedPeers.value.keys.filter { it != excludeEndpointId }
        if (peers.isEmpty()) return

        val bytes = packet.toJsonString().toByteArray(StandardCharsets.UTF_8)
        val payload = Payload.fromBytes(bytes)

        for (peer in peers) {
            connectionsClient.sendPayload(peer, payload)
        }
        _packetsSentCount.value += 1
        appendLog("Forwarded packet ${packet.msgId} (hop=${packet.hopCount}) to ${peers.size} peer(s): ${peers.joinToString(", ")}")
    }
}
