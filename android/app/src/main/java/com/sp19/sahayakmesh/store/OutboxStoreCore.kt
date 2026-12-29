package com.sp19.sahayakmesh.store

import com.sp19.sahayakmesh.spike.nearby.AckStatus
import com.sp19.sahayakmesh.spike.nearby.PacketModel
import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import com.sp19.sahayakmesh.spike.nearby.TransferRecord

data class OutboxRecord(
    val msgId: String,
    val packetBlob: String,
    val created: Long,
    val hopCount: Int,
    val ttlExpiry: Long,
    val source: String,
    val status: String,
    val relayedPeersCount: Int
)

data class V2OutboxRecord(
    val msgId: String,
    val originId: String,
    val requestId: String,
    val revision: Int,
    val kind: RevisionKind,
    val originTs: Long,
    val expiresAt: Long,
    val urgency: Int,
    val packetBlob: String,
    val hopCount: Int,
    val tokensRemaining: Int,
    val suppressed: Boolean,
    val deliveredHqAck: Boolean,
    val source: String,
    val status: String,
    val created: Long,
    val relayedPeersCount: Int
)

data class HighWaterRecord(
    val originId: String,
    val requestId: String,
    val highestRevision: Int,
    val kind: RevisionKind,
    val latestMsgId: String,
    val expiresAt: Long,
    val updatedAt: Long
)

interface IOutboxStore {
    fun isMsgSeen(msgId: String): Boolean
    fun markMsgSeen(msgId: String): Boolean
    fun insertPacket(packet: PacketModel, source: String = "LOCAL", status: String = "QUEUED"): Boolean
    fun getAllHeldMsgIds(): List<String>
    fun getPacket(msgId: String): PacketModel?
    fun getOutboxRecords(): List<OutboxRecord>
    fun updatePacketStatus(msgId: String, status: String)
    fun incrementRelayedCount(msgId: String)
    fun recordPeerSync(endpointId: String, peerName: String)
    fun clearAll()
}

/**
 * Pure interface for v2 version-aware, token-conserving outbox storage.
 * Enables deterministic JVM unit tests without Android SQLite dependencies.
 */
interface IV2OutboxStore {
    val maxCapacity: Int
    fun isMsgSeen(msgId: String): Boolean
    fun getHighWater(originId: String, requestId: String): HighWaterRecord?
    fun getAllHighWater(): Map<String, HighWaterRecord>
    fun getActiveV2Records(nowSec: Long, includeSuppressed: Boolean = false): List<V2OutboxRecord>
    fun getV2Record(msgId: String): V2OutboxRecord?
    fun getV2Packet(msgId: String): PacketV2Model?
    fun getAllHeldV2MsgIds(): List<String>
    fun getDeliveredAckIds(): Set<String>
    fun isDeliveredToHq(msgId: String): Boolean

    fun insertV2PacketAtomic(
        packet: PacketV2Model,
        hopCount: Int,
        initialTokens: Int,
        source: String,
        status: String,
        nowSec: Long,
        suppressOlder: Boolean,
        transferId: String? = null,
        fromNodeId: String? = null,
        toNodeId: String? = null
    ): Boolean

    fun reserveTransferAtomic(
        msgId: String,
        record: TransferRecord,
        debitTokens: Int
    ): Boolean

    fun getTransferRecord(transferId: String): TransferRecord?
    fun getPendingTransfersForPeer(peerNodeId: String): List<TransferRecord>
    fun updateTransferStatus(transferId: String, status: AckStatus, nowSec: Long)
    fun markDeliveredToHq(msgId: String, ackFromNodeId: String, nowSec: Long)
    fun recordPeerSync(endpointId: String, peerName: String)
    fun clearV2All()
}

/**
 * Pure JVM in-memory implementation of [IV2OutboxStore] mirroring SQLite transactional semantics.
 * Used for deterministic unit tests and golden trace verification against the Python simulator.
 */
class InMemoryV2OutboxStore(
    override val maxCapacity: Int = DEFAULT_MAX_BUFFER_CAPACITY
) : IV2OutboxStore {
    companion object {
        const val DEFAULT_MAX_BUFFER_CAPACITY = 500
    }

    private val records = linkedMapOf<String, V2OutboxRecord>()
    private val seen = mutableSetOf<String>()
    private val highWater = mutableMapOf<String, HighWaterRecord>()
    private val transfers = linkedMapOf<String, TransferRecord>()
    private val deliveredAcks = mutableSetOf<String>()
    private val peers = mutableMapOf<String, Pair<String, Long>>()

    private fun hwKey(originId: String, requestId: String): String =
        "${originId.lowercase()}:${requestId.lowercase()}"

    @Synchronized
    override fun isMsgSeen(msgId: String): Boolean = msgId.lowercase() in seen

    @Synchronized
    override fun getHighWater(originId: String, requestId: String): HighWaterRecord? =
        highWater[hwKey(originId, requestId)]

    @Synchronized
    override fun getAllHighWater(): Map<String, HighWaterRecord> = highWater.toMap()

    @Synchronized
    override fun getActiveV2Records(nowSec: Long, includeSuppressed: Boolean): List<V2OutboxRecord> {
        return records.values.filter {
            it.expiresAt >= nowSec && (includeSuppressed || !it.suppressed)
        }
    }

    @Synchronized
    override fun getV2Record(msgId: String): V2OutboxRecord? = records[msgId.lowercase()]

    @Synchronized
    override fun getV2Packet(msgId: String): PacketV2Model? {
        val rec = records[msgId.lowercase()] ?: return null
        return PacketV2Model.fromJson(rec.packetBlob)
    }

    @Synchronized
    override fun getAllHeldV2MsgIds(): List<String> = records.keys.toList()

    @Synchronized
    override fun getDeliveredAckIds(): Set<String> = deliveredAcks.toSet()

    @Synchronized
    override fun isDeliveredToHq(msgId: String): Boolean = msgId.lowercase() in deliveredAcks

    @Synchronized
    override fun insertV2PacketAtomic(
        packet: PacketV2Model,
        hopCount: Int,
        initialTokens: Int,
        source: String,
        status: String,
        nowSec: Long,
        suppressOlder: Boolean,
        transferId: String?,
        fromNodeId: String?,
        toNodeId: String?
    ): Boolean {
        val normMsg = packet.msgId.lowercase()
        val normOrigin = packet.originId.lowercase()
        val normReq = packet.requestId.lowercase()
        val key = hwKey(normOrigin, normReq)

        if (normMsg in seen) {
            return false
        }

        val existingHw = highWater[key]
        if (suppressOlder && existingHw != null && packet.revision <= existingHw.highestRevision) {
            seen.add(normMsg)
            return false
        }

        evictForNewInsert(nowSec, packet.kind == RevisionKind.CANCEL)
        if (records.size >= maxCapacity) {
            return false
        }

        seen.add(normMsg)
        if (suppressOlder) {
            val olderKeys = records.values
                .filter { it.originId == normOrigin && it.requestId == normReq && it.revision < packet.revision }
                .map { it.msgId }
            for (oldId in olderKeys) {
                val oldRec = records[oldId] ?: continue
                records[oldId] = oldRec.copy(suppressed = true, status = "SUPPRESSED")
            }
        }

        records[normMsg] = V2OutboxRecord(
            msgId = normMsg,
            originId = normOrigin,
            requestId = normReq,
            revision = packet.revision,
            kind = packet.kind,
            originTs = packet.originTs,
            expiresAt = packet.expiresAt,
            urgency = packet.urgency,
            packetBlob = packet.toJsonString(),
            hopCount = hopCount,
            tokensRemaining = initialTokens.coerceAtLeast(0),
            suppressed = false,
            deliveredHqAck = false,
            source = source,
            status = status,
            created = nowSec,
            relayedPeersCount = 0
        )

        if (existingHw == null || packet.revision > existingHw.highestRevision) {
            highWater[key] = HighWaterRecord(
                originId = normOrigin,
                requestId = normReq,
                highestRevision = packet.revision,
                kind = packet.kind,
                latestMsgId = normMsg,
                expiresAt = packet.expiresAt,
                updatedAt = nowSec
            )
        }

        if (transferId != null && fromNodeId != null && toNodeId != null) {
            val normTid = transferId.lowercase()
            if (normTid !in transfers) {
                transfers[normTid] = TransferRecord(
                    transferId = normTid,
                    msgId = normMsg,
                    fromNodeId = fromNodeId.lowercase(),
                    toNodeId = toNodeId.lowercase(),
                    hopCount = hopCount,
                    tokensAllocated = initialTokens,
                    ackStatus = AckStatus.ACKED,
                    ts = nowSec
                )
            }
        }
        return true
    }

    private fun evictForNewInsert(nowSec: Long, incomingIsCancel: Boolean) {
        val expiredIds = records.values.filter { it.expiresAt < nowSec }.map { it.msgId }
        expiredIds.forEach { records.remove(it) }

        if (records.size < maxCapacity) return

        val suppressedIds = records.values.filter { it.suppressed }
            .sortedBy { it.created }
            .map { it.msgId }
        for (id in suppressedIds) {
            if (records.size < maxCapacity) return
            records.remove(id)
        }

        val candidates = records.values
            .filter { it.kind != RevisionKind.CANCEL || incomingIsCancel }
            .sortedWith(compareBy<V2OutboxRecord> { it.urgency }.thenByDescending { it.hopCount }.thenBy { it.created })
        for (c in candidates) {
            if (records.size < maxCapacity) return
            records.remove(c.msgId)
        }
    }

    @Synchronized
    override fun reserveTransferAtomic(
        msgId: String,
        record: TransferRecord,
        debitTokens: Int
    ): Boolean {
        val normMsg = msgId.lowercase()
        val normTid = record.transferId.lowercase()
        if (normTid in transfers) return false
        val current = records[normMsg] ?: return false
        if (debitTokens < 0 || current.tokensRemaining < debitTokens) return false

        records[normMsg] = current.copy(tokensRemaining = current.tokensRemaining - debitTokens)
        transfers[normTid] = record.copy(transferId = normTid, msgId = normMsg, ackStatus = AckStatus.RESERVED)
        return true
    }

    @Synchronized
    override fun getTransferRecord(transferId: String): TransferRecord? =
        transfers[transferId.lowercase()]

    @Synchronized
    override fun getPendingTransfersForPeer(peerNodeId: String): List<TransferRecord> {
        val normPeer = peerNodeId.lowercase()
        return transfers.values.filter {
            it.toNodeId.lowercase() == normPeer &&
                (it.ackStatus == AckStatus.RESERVED || it.ackStatus == AckStatus.TIMEOUT || it.ackStatus == AckStatus.IN_FLIGHT)
        }
    }

    @Synchronized
    override fun updateTransferStatus(transferId: String, status: AckStatus, nowSec: Long) {
        val normTid = transferId.lowercase()
        val existing = transfers[normTid] ?: return
        transfers[normTid] = existing.copy(ackStatus = status, ts = nowSec)
        if (status == AckStatus.ACKED) {
            val rec = records[existing.msgId]
            if (rec != null) {
                records[existing.msgId] = rec.copy(
                    relayedPeersCount = rec.relayedPeersCount + 1,
                    status = if (rec.deliveredHqAck) "DELIVERED_HQ" else "RELAYED"
                )
            }
        }
    }

    @Synchronized
    override fun markDeliveredToHq(msgId: String, ackFromNodeId: String, nowSec: Long) {
        val normMsg = msgId.lowercase()
        deliveredAcks.add(normMsg)
        val rec = records[normMsg]
        if (rec != null) {
            records[normMsg] = rec.copy(deliveredHqAck = true, status = "DELIVERED_HQ")
        }
    }

    @Synchronized
    override fun recordPeerSync(endpointId: String, peerName: String) {
        peers[endpointId] = peerName to (System.currentTimeMillis() / 1000)
    }

    @Synchronized
    override fun clearV2All() {
        records.clear()
        seen.clear()
        highWater.clear()
        transfers.clear()
        deliveredAcks.clear()
        peers.clear()
    }
}
