package com.sp19.sahayakmesh.mesh

import com.sp19.sahayakmesh.spike.nearby.AckStatus
import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import com.sp19.sahayakmesh.spike.nearby.TransferAck
import com.sp19.sahayakmesh.spike.nearby.TransferRecord
import com.sp19.sahayakmesh.store.IV2OutboxStore
import com.sp19.sahayakmesh.store.V2OutboxRecord

/**
 * Pure JVM implementation of controlled v2 routing policies:
 * - DIRECT
 * - EPIDEMIC
 * - BINARY_SPRAY_WAIT
 * - PRIORITY_ONLY
 * - REVISION_ONLY (optional ablation)
 * - PAAR
 *
 * All policies share identical TTL, hop limit, buffer capacity, contact byte budget,
 * and transfer ACK accounting.
 *
 * Security invariant: `packetVerifier` MUST succeed before a received packet can enter
 * storage or suppress an older revision. Peer summary vectors NEVER authorize deletion.
 */
class PaarRouter(
    override val mode: RoutingMode,
    override val localNode: NodeIdentity,
    private val store: IV2OutboxStore,
    private val initialSprayBudget: Int = 4,
    private val hopLimit: Int = 8,
    private val controlOverheadBytes: Int = 128,
    private val packetVerifier: (PacketV2Model) -> Boolean = { true },
    private val transferIdGenerator: () -> String = { PacketV2Model.randomHex128() }
) : RoutingPolicy {

    init {
        require(mode != RoutingMode.LEGACY) { "Use EpidemicRouter for LEGACY v1 mode" }
        require(initialSprayBudget >= 1) { "initialSprayBudget must be >= 1" }
        require(hopLimit >= 1) { "hopLimit must be >= 1" }
    }

    private val usesRevisionSuppression: Boolean
        get() = mode == RoutingMode.PAAR || mode == RoutingMode.REVISION_ONLY

    private val usesPriorityRanking: Boolean
        get() = mode == RoutingMode.PAAR || mode == RoutingMode.PRIORITY_ONLY

    private val usesSprayTokens: Boolean
        get() = mode == RoutingMode.PAAR ||
            mode == RoutingMode.BINARY_SPRAY_WAIT ||
            mode == RoutingMode.PRIORITY_ONLY ||
            mode == RoutingMode.REVISION_ONLY

    override fun createSummaryVector(nowSec: Long): SummaryVectorV2 {
        val active = store.getActiveV2Records(nowSec, includeSuppressed = false)
        val hwMap = if (usesRevisionSuppression) {
            store.getAllHighWater().mapValues { it.value.highestRevision }
        } else {
            emptyMap()
        }
        return SummaryVectorV2(
            senderNodeId = localNode.nodeId.lowercase(),
            senderRole = localNode.role,
            heldMsgIds = active.map { it.msgId },
            claimedHighWater = hwMap,
            deliveredAckIds = store.getDeliveredAckIds().toList()
        )
    }

    /**
     * Originate a new local report revision with full spray budget L (for token modes) or 0 (unlimited epidemic).
     */
    fun originatePacket(packet: PacketV2Model, nowSec: Long): Boolean {
        if (packet.expiresAt < nowSec) return false
        val startTokens = if (usesSprayTokens) initialSprayBudget else 0
        return store.insertV2PacketAtomic(
            packet = packet,
            hopCount = 0,
            initialTokens = startTokens,
            source = "LOCAL",
            status = "QUEUED",
            nowSec = nowSec,
            suppressOlder = usesRevisionSuppression
        )
    }

    override fun selectTransfers(peer: PeerContext, nowSec: Long): List<TransferCandidate> {
        // DIRECT policy only sends directly to HQ gateway destination.
        if (mode == RoutingMode.DIRECT && !peer.isDestination) {
            return emptyList()
        }

        val normPeerId = peer.peerNodeId.lowercase()
        val peerHeld = peer.heldMsgIds.map { it.lowercase() }.toSet()
        val remainingBudget = intArrayOf(peer.contactByteBudget)
        val selected = mutableListOf<TransferCandidate>()

        // 1. Retry unconfirmed transfers reserved previously FOR THIS SAME PEER ONLY.
        // Never reissue unconfirmed tokens to another peer!
        val pendingRetries = store.getPendingTransfersForPeer(normPeerId)
            .sortedBy { it.ts }
        for (pending in pendingRetries) {
            if (store.isDeliveredToHq(pending.msgId)) {
                store.updateTransferStatus(pending.transferId, AckStatus.ACKED, nowSec)
                continue
            }
            val rec = store.getV2Record(pending.msgId) ?: continue
            if (rec.expiresAt < nowSec) continue
            if (usesRevisionSuppression && rec.suppressed) continue
            val pkt = PacketV2Model.fromJson(rec.packetBlob) ?: continue
            val estBytes = pkt.toJsonString().toByteArray(Charsets.UTF_8).size + controlOverheadBytes
            if (estBytes > remainingBudget[0]) continue

            remainingBudget[0] -= estBytes
            val utility = RoutingPolicy.computeUtility(
                rec.urgency, rec.revision, rec.kind, rec.originTs, rec.expiresAt, nowSec
            )
            store.updateTransferStatus(pending.transferId, AckStatus.IN_FLIGHT, nowSec)
            selected.add(
                TransferCandidate(
                    packet = pkt,
                    transferRecord = pending.copy(ackStatus = AckStatus.IN_FLIGHT),
                    utilityScore = utility,
                    estimatedBytes = estBytes,
                    isRetry = true
                )
            )
        }

        // 2. Select fresh eligible packets not yet held by peer and not already HQ-ACKed.
        val activeRecords = store.getActiveV2Records(nowSec, includeSuppressed = !usesRevisionSuppression)
            .filter { rec ->
                val id = rec.msgId.lowercase()
                id !in peerHeld &&
                    !store.isDeliveredToHq(id) &&
                    rec.hopCount < hopLimit &&
                    (!usesRevisionSuppression || !isObsoleteForPeer(rec, peer))
            }

        val ranked = rankCandidates(activeRecords, nowSec)
        for ((rec, utility) in ranked) {
            // Token gating: direct destination always eligible regardless of token count.
            val grantTokens = if (!usesSprayTokens) {
                0
            } else if (peer.isDestination) {
                0 // Direct delivery never consumes relay spray tokens.
            } else {
                if (rec.tokensRemaining <= 1) continue
                rec.tokensRemaining / 2 // floor(n/2) to peer; ceil(n/2) retained locally!
            }

            val pkt = PacketV2Model.fromJson(rec.packetBlob) ?: continue
            val estBytes = pkt.toJsonString().toByteArray(Charsets.UTF_8).size + controlOverheadBytes
            if (estBytes > remainingBudget[0]) continue

            val transfer = TransferRecord(
                transferId = transferIdGenerator(),
                msgId = rec.msgId,
                fromNodeId = localNode.nodeId.lowercase(),
                toNodeId = normPeerId,
                hopCount = rec.hopCount + 1,
                tokensAllocated = grantTokens,
                ackStatus = AckStatus.RESERVED,
                ts = nowSec
            )

            // Atomically reserve/debit tokens BEFORE transmission!
            val debit = if (peer.isDestination || !usesSprayTokens) 0 else grantTokens
            val reserved = store.reserveTransferAtomic(rec.msgId, transfer, debitTokens = debit)
            if (!reserved) continue

            remainingBudget[0] -= estBytes
            selected.add(
                TransferCandidate(
                    packet = pkt,
                    transferRecord = transfer,
                    utilityScore = utility,
                    estimatedBytes = estBytes,
                    isRetry = false
                )
            )
        }
        return selected
    }

    private fun isObsoleteForPeer(rec: V2OutboxRecord, peer: PeerContext): Boolean {
        if (rec.suppressed) return true
        // Check either full storage key or compact 16-hex digest from peer high-water table.
        // Never deletes local state; used only for send-suppression.
        val key = "${rec.originId.lowercase()}:${rec.requestId.lowercase()}"
        val peerRev = peer.verifiedHighWater[key]
            ?: peer.verifiedHighWater[HighWaterCodec.keyDigestHex16(key)]
            ?: return false
        return rec.revision <= peerRev
    }

    private fun rankCandidates(
        records: List<V2OutboxRecord>,
        nowSec: Long
    ): List<Pair<V2OutboxRecord, Double>> {
        val scored = records.map { rec ->
            val u = RoutingPolicy.computeUtility(
                rec.urgency, rec.revision, rec.kind, rec.originTs, rec.expiresAt, nowSec
            )
            rec to u
        }
        return if (usesPriorityRanking) {
            scored.sortedWith(
                compareByDescending<Pair<V2OutboxRecord, Double>> { it.second }
                    .thenBy { it.first.originTs }
                    .thenBy { it.first.msgId }
            )
        } else {
            // Non-priority baselines: deterministic FIFO/oldest order.
            scored.sortedWith(
                compareBy<Pair<V2OutboxRecord, Double>> { it.first.originTs }
                    .thenBy { it.first.msgId }
            )
        }
    }

    override fun onTransferAck(ack: TransferAck, nowSec: Long) {
        val existing = store.getTransferRecord(ack.transferId)
        if (existing != null) {
            if (existing.ackStatus == AckStatus.ACKED) {
                // Duplicate ACK is strictly idempotent.
                if (ack.isDestinationHq && ack.accepted) {
                    store.markDeliveredToHq(ack.msgId, ack.fromNodeId, nowSec)
                }
                return
            }
            val nextStatus = if (ack.accepted) AckStatus.ACKED else AckStatus.REJECTED
            store.updateTransferStatus(ack.transferId, nextStatus, nowSec)
        }
        if (ack.accepted && ack.isDestinationHq) {
            store.markDeliveredToHq(ack.msgId, ack.fromNodeId, nowSec)
        }
    }

    override fun onTransferFailed(transferId: String, reason: String, nowSec: Long) {
        val existing = store.getTransferRecord(transferId) ?: return
        if (existing.ackStatus == AckStatus.ACKED) return
        // Keep reserved tokens locked to this transfer_id so retry goes only to same peer.
        store.updateTransferStatus(transferId, AckStatus.TIMEOUT, nowSec)
    }

    override fun onPacketReceived(
        packet: PacketV2Model,
        transferId: String,
        fromNodeId: String,
        incomingHopCount: Int,
        tokensGranted: Int,
        nowSec: Long
    ): ReceiveResult {
        val isHq = localNode.role == NodeRole.HQ_GATEWAY
        fun mkAck(accepted: Boolean, reason: String): TransferAck = TransferAck(
            transferId = transferId.lowercase(),
            msgId = packet.msgId.lowercase(),
            fromNodeId = localNode.nodeId.lowercase(),
            toNodeId = fromNodeId.lowercase(),
            isDestinationHq = isHq,
            accepted = accepted,
            reason = reason,
            ts = nowSec
        )

        // 0. Idempotent duplicate transfer_id check: re-ACK without creating extra tokens/copies!
        val priorTransfer = store.getTransferRecord(transferId)
        if (priorTransfer != null && priorTransfer.ackStatus == AckStatus.ACKED) {
            return ReceiveResult(
                accepted = true,
                outcome = ReceiveOutcome.ACCEPTED_DUPLICATE_TRANSFER_ACK,
                ack = mkAck(accepted = true, reason = "duplicate_transfer_id_acked")
            )
        }

        // 1. Expiry check
        if (packet.expiresAt < nowSec) {
            return ReceiveResult(false, ReceiveOutcome.REJECTED_EXPIRED, mkAck(false, "expired"))
        }

        // 2. Hop limit check
        if (incomingHopCount > hopLimit) {
            return ReceiveResult(false, ReceiveOutcome.REJECTED_HOP_LIMIT, mkAck(false, "hop_limit"))
        }

        // 3. Cryptographic / header verification BEFORE touching seen table or high-water!
        if (!packetVerifier(packet)) {
            return ReceiveResult(false, ReceiveOutcome.REJECTED_UNVERIFIED, mkAck(false, "unverified"))
        }

        // 4. Duplicate msg_id check
        if (store.isMsgSeen(packet.msgId)) {
            return ReceiveResult(false, ReceiveOutcome.REJECTED_DUPLICATE_MSG, mkAck(true, "duplicate_msg"))
        }

        // 5. High-water stale check (always enforced at HQ gateway, and at relays when revision suppression active)
        if (usesRevisionSuppression || isHq) {
            val hw = store.getHighWater(packet.originId, packet.requestId)
            if (hw != null && packet.revision <= hw.highestRevision) {
                return ReceiveResult(false, ReceiveOutcome.REJECTED_STALE_REVISION, mkAck(true, "stale_revision"))
            }
        }

        val acceptedTokens = if (usesSprayTokens) tokensGranted.coerceAtLeast(1) else 0
        val inserted = store.insertV2PacketAtomic(
            packet = packet,
            hopCount = incomingHopCount,
            initialTokens = acceptedTokens,
            source = "RELAY",
            status = if (isHq) "DELIVERED_HQ" else "BUFFERED",
            nowSec = nowSec,
            suppressOlder = usesRevisionSuppression || isHq,
            transferId = transferId,
            fromNodeId = fromNodeId,
            toNodeId = localNode.nodeId
        )

        return if (inserted) {
            if (isHq) {
                store.markDeliveredToHq(packet.msgId, localNode.nodeId, nowSec)
            }
            ReceiveResult(
                accepted = true,
                outcome = ReceiveOutcome.ACCEPTED_NEW,
                ack = mkAck(accepted = true, reason = "accepted")
            )
        } else {
            ReceiveResult(
                accepted = false,
                outcome = ReceiveOutcome.REJECTED_BUFFER_FULL,
                ack = mkAck(accepted = false, reason = "buffer_full")
            )
        }
    }
}
