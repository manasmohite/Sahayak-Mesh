package com.sp19.sahayakmesh.mesh

import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RequestKey
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import com.sp19.sahayakmesh.spike.nearby.TransferAck
import com.sp19.sahayakmesh.spike.nearby.TransferRecord

/**
 * Routing mode selector — keeps legacy baseline alongside controlled experimental policies.
 */
enum class RoutingMode {
    LEGACY,             // Original v1 EpidemicRouter (baseline regression diagnostic only)
    DIRECT,             // Direct-to-destination only (no multi-hop relay)
    EPIDEMIC,           // Controlled v2 epidemic (same TTL, buffer, contact budget, logging)
    BINARY_SPRAY_WAIT,  // Binary spray-and-wait with FIFO/oldest ordering, no revision suppression
    PRIORITY_ONLY,      // Same priority utility + token budget, WITHOUT relay revision suppression
    REVISION_ONLY,      // Optional ablation: revision suppression + token budget, FIFO ranking
    PAAR                // Priority-aware, authenticated revision-aware, bounded binary spray replication
}

enum class NodeRole {
    FIELD,
    RELAY,
    HQ_GATEWAY
}

/**
 * Stable enrolled node identity (distinct from transient Nearby Connections endpoint_id).
 */
data class NodeIdentity(
    val nodeId: String,
    val displayName: String,
    val role: NodeRole
) {
    init {
        require(nodeId.matches(Regex("^[a-fA-F0-9]{16,64}$"))) {
            "nodeId must be stable collision-resistant hex (16-64 chars)"
        }
    }
}

/**
 * Context describing an encountered peer for a single contact window.
 */
data class PeerContext(
    val endpointId: String,
    val peerNodeId: String,
    val peerRole: NodeRole,
    val contactTimeSec: Long,
    val contactByteBudget: Int = DEFAULT_CONTACT_BYTE_BUDGET,
    val heldMsgIds: Set<String> = emptySet(),
    val verifiedHighWater: Map<String, Int> = emptyMap()
) {
    val isDestination: Boolean
        get() = peerRole == NodeRole.HQ_GATEWAY

    companion object {
        const val DEFAULT_CONTACT_BYTE_BUDGET = 64 * 1024
    }
}

/**
 * Configurable physical test topology (replaces hardcoded PHONE_A/B/C rules).
 */
data class TopologyConfig(
    val mode: TopologyMode = TopologyMode.RELAY_CHAIN_ABC,
    val allowedPeerNodeIds: Set<String> = emptySet(),
    val allowDirectToHq: Boolean = false
) {
    enum class TopologyMode {
        DIRECT_ONLY,
        RELAY_CHAIN_ABC,
        ALLOWLIST,
        OPEN_MESH
    }

    fun shouldConnect(localRole: NodeRole, peerNodeId: String, peerRole: NodeRole): Boolean {
        return when (mode) {
            TopologyMode.OPEN_MESH -> true
            TopologyMode.ALLOWLIST -> peerNodeId.lowercase() in allowedPeerNodeIds.map { it.lowercase() }.toSet()
            TopologyMode.DIRECT_ONLY -> {
                (localRole == NodeRole.FIELD && peerRole == NodeRole.HQ_GATEWAY) ||
                    (localRole == NodeRole.HQ_GATEWAY && peerRole == NodeRole.FIELD)
            }
            TopologyMode.RELAY_CHAIN_ABC -> {
                when (localRole) {
                    NodeRole.FIELD -> peerRole == NodeRole.RELAY || (allowDirectToHq && peerRole == NodeRole.HQ_GATEWAY)
                    NodeRole.HQ_GATEWAY -> peerRole == NodeRole.RELAY || (allowDirectToHq && peerRole == NodeRole.FIELD)
                    NodeRole.RELAY -> peerRole == NodeRole.FIELD || peerRole == NodeRole.HQ_GATEWAY
                }
            }
        }
    }
}

/**
 * Outcome of selecting a packet for transmission during a contact.
 * Tokens are RESERVED atomically BEFORE transmission; delivery is confirmed only by app-level ACK.
 */
data class TransferCandidate(
    val packet: PacketV2Model,
    val transferRecord: TransferRecord,
    val utilityScore: Double,
    val estimatedBytes: Int,
    val isRetry: Boolean = false
)

/**
 * Structured v2 summary vector exchanged at contact start.
 * Note: peer-claimed high-water versions are informational ONLY and NEVER authorize local deletion!
 */
data class SummaryVectorV2(
    val senderNodeId: String,
    val senderRole: NodeRole,
    val heldMsgIds: List<String>,
    val claimedHighWater: Map<String, Int> = emptyMap(),
    val deliveredAckIds: List<String> = emptyList()
)

enum class ReceiveOutcome {
    ACCEPTED_NEW,
    ACCEPTED_DUPLICATE_TRANSFER_ACK,
    REJECTED_EXPIRED,
    REJECTED_HOP_LIMIT,
    REJECTED_DUPLICATE_MSG,
    REJECTED_STALE_REVISION,
    REJECTED_UNVERIFIED,
    REJECTED_BUFFER_FULL
}

data class ReceiveResult(
    val accepted: Boolean,
    val outcome: ReceiveOutcome,
    val ack: TransferAck?
)

/**
 * Shared transport policy contract for all v2 experimental routing modes.
 */
interface RoutingPolicy {
    val mode: RoutingMode
    val localNode: NodeIdentity

    fun createSummaryVector(nowSec: Long): SummaryVectorV2
    fun selectTransfers(peer: PeerContext, nowSec: Long): List<TransferCandidate>
    fun onTransferAck(ack: TransferAck, nowSec: Long)
    fun onTransferFailed(transferId: String, reason: String, nowSec: Long)
    fun onPacketReceived(
        packet: PacketV2Model,
        transferId: String,
        fromNodeId: String,
        incomingHopCount: Int,
        tokensGranted: Int,
        nowSec: Long
    ): ReceiveResult

    companion object {
        fun computeUtility(
            urgency: Int,
            revision: Int,
            kind: RevisionKind,
            originTs: Long,
            expiresAt: Long,
            nowSec: Long
        ): Double {
            val p = ((urgency.coerceIn(1, 5) - 1).toDouble()) / 4.0
            val c = if (revision > 1 || kind == RevisionKind.CANCEL) 1.0 else 0.0
            val span = (expiresAt - originTs).coerceAtLeast(1L).toDouble()
            val a = ((nowSec - originTs).toDouble() / span).coerceIn(0.0, 1.0)
            return 0.5 * p + 0.3 * c + 0.2 * a
        }

        fun requestStorageKey(key: RequestKey): String = key.storageKey
    }
}
