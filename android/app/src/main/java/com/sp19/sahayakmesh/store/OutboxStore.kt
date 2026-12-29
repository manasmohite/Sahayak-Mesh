package com.sp19.sahayakmesh.store

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.sp19.sahayakmesh.spike.nearby.AckStatus
import com.sp19.sahayakmesh.spike.nearby.PacketModel
import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import com.sp19.sahayakmesh.spike.nearby.TransferRecord

class OutboxStore(
    context: Context,
    dbName: String = "sahayak_outbox.db",
    override val maxCapacity: Int = MAX_BUFFER_CAPACITY,
    private val clockSec: () -> Long = { System.currentTimeMillis() / 1000 }
) : SQLiteOpenHelper(context, dbName, null, DB_VERSION), IOutboxStore, IV2OutboxStore {

    companion object {
        const val DB_VERSION = 2
        const val TABLE_OUTBOX = "outbox"
        const val TABLE_OUTBOX_V2 = "outbox_v2"
        const val TABLE_HIGHWATER = "request_highwater"
        const val TABLE_TRANSFERS = "transfer_records"
        const val TABLE_DELIVERY_ACKS = "delivery_acks"
        const val TABLE_SEEN = "seen"
        const val TABLE_PEERS = "peers"
        const val MAX_BUFFER_CAPACITY = 500
    }

    override fun onCreate(db: SQLiteDatabase) {
        createLegacyTables(db)
        createV2Tables(db)
    }

    private fun createLegacyTables(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_OUTBOX (
                msg_id TEXT PRIMARY KEY,
                packet_blob TEXT NOT NULL,
                created INTEGER NOT NULL,
                hop_count INTEGER NOT NULL,
                ttl_expiry INTEGER NOT NULL,
                source TEXT NOT NULL,
                status TEXT NOT NULL,
                relayed_peers_count INTEGER DEFAULT 0
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_SEEN (
                msg_id TEXT PRIMARY KEY,
                first_seen INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_PEERS (
                endpoint_id TEXT PRIMARY KEY,
                peer_name TEXT NOT NULL,
                last_sync INTEGER NOT NULL
            )
            """.trimIndent()
        )
    }

    private fun createV2Tables(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_OUTBOX_V2 (
                msg_id TEXT PRIMARY KEY,
                origin_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                kind TEXT NOT NULL,
                origin_ts INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                urgency INTEGER NOT NULL,
                packet_blob TEXT NOT NULL,
                hop_count INTEGER NOT NULL,
                tokens_remaining INTEGER NOT NULL,
                suppressed INTEGER NOT NULL DEFAULT 0,
                delivered_hq_ack INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL,
                status TEXT NOT NULL,
                created INTEGER NOT NULL,
                relayed_peers_count INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_outbox_v2_req_rev ON $TABLE_OUTBOX_V2 (origin_id, request_id, revision DESC)"
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_HIGHWATER (
                origin_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                highest_revision INTEGER NOT NULL,
                kind TEXT NOT NULL,
                latest_msg_id TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (origin_id, request_id)
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_TRANSFERS (
                transfer_id TEXT PRIMARY KEY,
                msg_id TEXT NOT NULL,
                from_node_id TEXT NOT NULL,
                to_node_id TEXT NOT NULL,
                hop_count INTEGER NOT NULL,
                tokens_allocated INTEGER NOT NULL,
                ack_status TEXT NOT NULL,
                ts INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_transfers_peer_status ON $TABLE_TRANSFERS (to_node_id, ack_status)"
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_DELIVERY_ACKS (
                msg_id TEXT PRIMARY KEY,
                ack_from_node_id TEXT NOT NULL,
                acked_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
    }

    /**
     * Non-destructive migration from DB v1 -> v2: preserves all existing outbox, seen, and peers rows.
     */
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) {
            createV2Tables(db)
        }
    }

    // -----------------------------------------------------------------------
    // Legacy v1 methods (IOutboxStore) — fixed missing override keywords
    // -----------------------------------------------------------------------

    @Synchronized
    override fun isMsgSeen(msgId: String): Boolean {
        val cursor = readableDatabase.rawQuery(
            "SELECT 1 FROM $TABLE_SEEN WHERE msg_id = ?",
            arrayOf(msgId.lowercase())
        )
        val seen = cursor.moveToFirst()
        cursor.close()
        return seen
    }

    @Synchronized
    override fun markMsgSeen(msgId: String): Boolean {
        if (isMsgSeen(msgId)) return false
        val cv = ContentValues().apply {
            put("msg_id", msgId.lowercase())
            put("first_seen", clockSec())
        }
        val res = writableDatabase.insertWithOnConflict(
            TABLE_SEEN,
            null,
            cv,
            SQLiteDatabase.CONFLICT_IGNORE
        )
        return res != -1L
    }

    @Synchronized
    override fun insertPacket(packet: PacketModel, source: String, status: String): Boolean {
        val db = writableDatabase
        val now = clockSec()
        db.beginTransaction()
        return try {
            val existing = db.rawQuery("SELECT 1 FROM $TABLE_SEEN WHERE msg_id = ?", arrayOf(packet.msgId.lowercase()))
            val alreadySeen = existing.moveToFirst()
            existing.close()
            if (alreadySeen) return false

            evictLegacyIfOverCapacity(db, now, maxCapacity - 1)

            val seenCv = ContentValues().apply {
                put("msg_id", packet.msgId.lowercase())
                put("first_seen", now)
            }
            db.insertOrThrow(TABLE_SEEN, null, seenCv)

            val cv = ContentValues().apply {
                put("msg_id", packet.msgId.lowercase())
                put("packet_blob", packet.toJsonString())
                put("created", now)
                put("hop_count", packet.hopCount)
                put("ttl_expiry", packet.ttlExpiry)
                put("source", source)
                put("status", status)
                put("relayed_peers_count", 0)
            }
            val res = db.insertWithOnConflict(TABLE_OUTBOX, null, cv, SQLiteDatabase.CONFLICT_IGNORE)
            if (res != -1L) {
                db.setTransactionSuccessful()
                true
            } else {
                false
            }
        } finally {
            db.endTransaction()
        }
    }

    @Synchronized
    override fun getAllHeldMsgIds(): List<String> {
        val list = mutableListOf<String>()
        val cursor = readableDatabase.rawQuery(
            "SELECT msg_id FROM $TABLE_OUTBOX ORDER BY created DESC",
            null
        )
        while (cursor.moveToNext()) {
            list.add(cursor.getString(0))
        }
        cursor.close()
        return list
    }

    @Synchronized
    override fun getPacket(msgId: String): PacketModel? {
        val cursor = readableDatabase.rawQuery(
            "SELECT packet_blob FROM $TABLE_OUTBOX WHERE msg_id = ?",
            arrayOf(msgId.lowercase())
        )
        var packet: PacketModel? = null
        if (cursor.moveToFirst()) {
            packet = PacketModel.fromJson(cursor.getString(0))
        }
        cursor.close()
        return packet
    }

    @Synchronized
    override fun getOutboxRecords(): List<OutboxRecord> {
        val list = mutableListOf<OutboxRecord>()
        val cursor = readableDatabase.rawQuery(
            "SELECT msg_id, packet_blob, created, hop_count, ttl_expiry, source, status, relayed_peers_count FROM $TABLE_OUTBOX ORDER BY created DESC",
            null
        )
        while (cursor.moveToNext()) {
            list.add(
                OutboxRecord(
                    msgId = cursor.getString(0),
                    packetBlob = cursor.getString(1),
                    created = cursor.getLong(2),
                    hopCount = cursor.getInt(3),
                    ttlExpiry = cursor.getLong(4),
                    source = cursor.getString(5),
                    status = cursor.getString(6),
                    relayedPeersCount = cursor.getInt(7)
                )
            )
        }
        cursor.close()
        return list
    }

    @Synchronized
    override fun updatePacketStatus(msgId: String, status: String) {
        val cv = ContentValues().apply { put("status", status) }
        writableDatabase.update(TABLE_OUTBOX, cv, "msg_id = ?", arrayOf(msgId.lowercase()))
    }

    @Synchronized
    override fun incrementRelayedCount(msgId: String) {
        writableDatabase.execSQL(
            "UPDATE $TABLE_OUTBOX SET relayed_peers_count = relayed_peers_count + 1, status = 'RELAYED' WHERE msg_id = ?",
            arrayOf(msgId.lowercase())
        )
    }

    @Synchronized
    override fun recordPeerSync(endpointId: String, peerName: String) {
        val cv = ContentValues().apply {
            put("endpoint_id", endpointId)
            put("peer_name", peerName)
            put("last_sync", clockSec())
        }
        writableDatabase.insertWithOnConflict(TABLE_PEERS, null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    private fun evictLegacyIfOverCapacity(db: SQLiteDatabase, now: Long, targetMax: Int) {
        db.delete(TABLE_OUTBOX, "ttl_expiry < ?", arrayOf(now.toString()))
        val cursor = db.rawQuery("SELECT COUNT(*) FROM $TABLE_OUTBOX", null)
        val count = if (cursor.moveToFirst()) cursor.getInt(0) else 0
        cursor.close()
        if (count > targetMax) {
            val toRemove = count - targetMax
            db.execSQL(
                """
                DELETE FROM $TABLE_OUTBOX WHERE msg_id IN (
                    SELECT msg_id FROM $TABLE_OUTBOX ORDER BY hop_count DESC, created ASC LIMIT $toRemove
                )
                """.trimIndent()
            )
        }
    }

    @Synchronized
    override fun clearAll() {
        writableDatabase.delete(TABLE_OUTBOX, null, null)
        writableDatabase.delete(TABLE_SEEN, null, null)
        writableDatabase.delete(TABLE_PEERS, null, null)
        clearV2All()
    }

    // -----------------------------------------------------------------------
    // v2 version-aware, token-conserving methods (IV2OutboxStore)
    // -----------------------------------------------------------------------

    @Synchronized
    override fun getHighWater(originId: String, requestId: String): HighWaterRecord? {
        val cursor = readableDatabase.rawQuery(
            "SELECT origin_id, request_id, highest_revision, kind, latest_msg_id, expires_at, updated_at FROM $TABLE_HIGHWATER WHERE origin_id = ? AND request_id = ?",
            arrayOf(originId.lowercase(), requestId.lowercase())
        )
        val rec = if (cursor.moveToFirst()) {
            HighWaterRecord(
                originId = cursor.getString(0),
                requestId = cursor.getString(1),
                highestRevision = cursor.getInt(2),
                kind = RevisionKind.valueOf(cursor.getString(3)),
                latestMsgId = cursor.getString(4),
                expiresAt = cursor.getLong(5),
                updatedAt = cursor.getLong(6)
            )
        } else null
        cursor.close()
        return rec
    }

    @Synchronized
    override fun getAllHighWater(): Map<String, HighWaterRecord> {
        val map = mutableMapOf<String, HighWaterRecord>()
        val cursor = readableDatabase.rawQuery(
            "SELECT origin_id, request_id, highest_revision, kind, latest_msg_id, expires_at, updated_at FROM $TABLE_HIGHWATER",
            null
        )
        while (cursor.moveToNext()) {
            val rec = HighWaterRecord(
                originId = cursor.getString(0),
                requestId = cursor.getString(1),
                highestRevision = cursor.getInt(2),
                kind = RevisionKind.valueOf(cursor.getString(3)),
                latestMsgId = cursor.getString(4),
                expiresAt = cursor.getLong(5),
                updatedAt = cursor.getLong(6)
            )
            map["${rec.originId}:${rec.requestId}"] = rec
        }
        cursor.close()
        return map
    }

    private fun readV2RecordCursor(cursor: android.database.Cursor): V2OutboxRecord = V2OutboxRecord(
        msgId = cursor.getString(0),
        originId = cursor.getString(1),
        requestId = cursor.getString(2),
        revision = cursor.getInt(3),
        kind = RevisionKind.valueOf(cursor.getString(4)),
        originTs = cursor.getLong(5),
        expiresAt = cursor.getLong(6),
        urgency = cursor.getInt(7),
        packetBlob = cursor.getString(8),
        hopCount = cursor.getInt(9),
        tokensRemaining = cursor.getInt(10),
        suppressed = cursor.getInt(11) != 0,
        deliveredHqAck = cursor.getInt(12) != 0,
        source = cursor.getString(13),
        status = cursor.getString(14),
        created = cursor.getLong(15),
        relayedPeersCount = cursor.getInt(16)
    )

    @Synchronized
    override fun getActiveV2Records(nowSec: Long, includeSuppressed: Boolean): List<V2OutboxRecord> {
        val query = if (includeSuppressed) {
            "SELECT msg_id, origin_id, request_id, revision, kind, origin_ts, expires_at, urgency, packet_blob, hop_count, tokens_remaining, suppressed, delivered_hq_ack, source, status, created, relayed_peers_count FROM $TABLE_OUTBOX_V2 WHERE expires_at >= ?"
        } else {
            "SELECT msg_id, origin_id, request_id, revision, kind, origin_ts, expires_at, urgency, packet_blob, hop_count, tokens_remaining, suppressed, delivered_hq_ack, source, status, created, relayed_peers_count FROM $TABLE_OUTBOX_V2 WHERE expires_at >= ? AND suppressed = 0"
        }
        val list = mutableListOf<V2OutboxRecord>()
        val cursor = readableDatabase.rawQuery(query, arrayOf(nowSec.toString()))
        while (cursor.moveToNext()) list.add(readV2RecordCursor(cursor))
        cursor.close()
        return list
    }

    @Synchronized
    override fun getV2Record(msgId: String): V2OutboxRecord? {
        val cursor = readableDatabase.rawQuery(
            "SELECT msg_id, origin_id, request_id, revision, kind, origin_ts, expires_at, urgency, packet_blob, hop_count, tokens_remaining, suppressed, delivered_hq_ack, source, status, created, relayed_peers_count FROM $TABLE_OUTBOX_V2 WHERE msg_id = ?",
            arrayOf(msgId.lowercase())
        )
        val rec = if (cursor.moveToFirst()) readV2RecordCursor(cursor) else null
        cursor.close()
        return rec
    }

    @Synchronized
    override fun getV2Packet(msgId: String): PacketV2Model? {
        val rec = getV2Record(msgId) ?: return null
        return PacketV2Model.fromJson(rec.packetBlob)
    }

    @Synchronized
    override fun getAllHeldV2MsgIds(): List<String> {
        val list = mutableListOf<String>()
        val cursor = readableDatabase.rawQuery("SELECT msg_id FROM $TABLE_OUTBOX_V2 ORDER BY created DESC", null)
        while (cursor.moveToNext()) list.add(cursor.getString(0))
        cursor.close()
        return list
    }

    @Synchronized
    override fun getDeliveredAckIds(): Set<String> {
        val set = mutableSetOf<String>()
        val cursor = readableDatabase.rawQuery("SELECT msg_id FROM $TABLE_DELIVERY_ACKS", null)
        while (cursor.moveToNext()) set.add(cursor.getString(0))
        cursor.close()
        return set
    }

    @Synchronized
    override fun isDeliveredToHq(msgId: String): Boolean {
        val cursor = readableDatabase.rawQuery(
            "SELECT 1 FROM $TABLE_DELIVERY_ACKS WHERE msg_id = ?",
            arrayOf(msgId.lowercase())
        )
        val exists = cursor.moveToFirst()
        cursor.close()
        return exists
    }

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
        val db = writableDatabase
        val normMsg = packet.msgId.lowercase()
        val normOrigin = packet.originId.lowercase()
        val normReq = packet.requestId.lowercase()

        db.beginTransaction()
        return try {
            val seenCur = db.rawQuery("SELECT 1 FROM $TABLE_SEEN WHERE msg_id = ?", arrayOf(normMsg))
            val alreadySeen = seenCur.moveToFirst()
            seenCur.close()
            if (alreadySeen) return false

            var highestRev: Int? = null
            val hwCur = db.rawQuery(
                "SELECT highest_revision FROM $TABLE_HIGHWATER WHERE origin_id = ? AND request_id = ?",
                arrayOf(normOrigin, normReq)
            )
            if (hwCur.moveToFirst()) highestRev = hwCur.getInt(0)
            hwCur.close()

            if (suppressOlder && highestRev != null && packet.revision <= highestRev) {
                val cvSeen = ContentValues().apply {
                    put("msg_id", normMsg)
                    put("first_seen", nowSec)
                }
                db.insertWithOnConflict(TABLE_SEEN, null, cvSeen, SQLiteDatabase.CONFLICT_IGNORE)
                db.setTransactionSuccessful()
                return false
            }

            evictV2ForNewInsert(db, nowSec, packet.kind == RevisionKind.CANCEL)
            val cntCur = db.rawQuery("SELECT COUNT(*) FROM $TABLE_OUTBOX_V2", null)
            val count = if (cntCur.moveToFirst()) cntCur.getInt(0) else 0
            cntCur.close()
            if (count >= maxCapacity) return false

            val cvSeen = ContentValues().apply {
                put("msg_id", normMsg)
                put("first_seen", nowSec)
            }
            db.insertOrThrow(TABLE_SEEN, null, cvSeen)

            if (suppressOlder) {
                db.execSQL(
                    "UPDATE $TABLE_OUTBOX_V2 SET suppressed = 1, status = 'SUPPRESSED' WHERE origin_id = ? AND request_id = ? AND revision < ?",
                    arrayOf(normOrigin, normReq, packet.revision)
                )
            }

            val cv = ContentValues().apply {
                put("msg_id", normMsg)
                put("origin_id", normOrigin)
                put("request_id", normReq)
                put("revision", packet.revision)
                put("kind", packet.kind.name)
                put("origin_ts", packet.originTs)
                put("expires_at", packet.expiresAt)
                put("urgency", packet.urgency)
                put("packet_blob", packet.toJsonString())
                put("hop_count", hopCount)
                put("tokens_remaining", initialTokens.coerceAtLeast(0))
                put("suppressed", 0)
                put("delivered_hq_ack", 0)
                put("source", source)
                put("status", status)
                put("created", nowSec)
                put("relayed_peers_count", 0)
            }
            db.insertOrThrow(TABLE_OUTBOX_V2, null, cv)

            if (highestRev == null || packet.revision > highestRev) {
                val hwCv = ContentValues().apply {
                    put("origin_id", normOrigin)
                    put("request_id", normReq)
                    put("highest_revision", packet.revision)
                    put("kind", packet.kind.name)
                    put("latest_msg_id", normMsg)
                    put("expires_at", packet.expiresAt)
                    put("updated_at", nowSec)
                }
                db.insertWithOnConflict(TABLE_HIGHWATER, null, hwCv, SQLiteDatabase.CONFLICT_REPLACE)
            }

            if (transferId != null && fromNodeId != null && toNodeId != null) {
                val tCv = ContentValues().apply {
                    put("transfer_id", transferId.lowercase())
                    put("msg_id", normMsg)
                    put("from_node_id", fromNodeId.lowercase())
                    put("to_node_id", toNodeId.lowercase())
                    put("hop_count", hopCount)
                    put("tokens_allocated", initialTokens)
                    put("ack_status", AckStatus.ACKED.name)
                    put("ts", nowSec)
                }
                db.insertWithOnConflict(TABLE_TRANSFERS, null, tCv, SQLiteDatabase.CONFLICT_IGNORE)
            }

            db.setTransactionSuccessful()
            true
        } finally {
            db.endTransaction()
        }
    }

    private fun evictV2ForNewInsert(db: SQLiteDatabase, nowSec: Long, incomingIsCancel: Boolean) {
        // 1. Evict expired rows (high-water metadata stays untouched)
        db.delete(TABLE_OUTBOX_V2, "expires_at < ?", arrayOf(nowSec.toString()))

        fun currentCount(): Int {
            val c = db.rawQuery("SELECT COUNT(*) FROM $TABLE_OUTBOX_V2", null)
            val n = if (c.moveToFirst()) c.getInt(0) else 0
            c.close()
            return n
        }
        if (currentCount() < maxCapacity) return

        // 2. Evict suppressed rows first
        val excess1 = currentCount() - maxCapacity + 1
        db.execSQL(
            """
            DELETE FROM $TABLE_OUTBOX_V2 WHERE msg_id IN (
                SELECT msg_id FROM $TABLE_OUTBOX_V2 WHERE suppressed = 1 ORDER BY created ASC LIMIT $excess1
            )
            """.trimIndent()
        )
        if (currentCount() < maxCapacity) return

        // 3. Evict oldest lowest-urgency highest-hop non-cancel rows (protect active tombstones)
        val excess2 = currentCount() - maxCapacity + 1
        val cancelFilter = if (incomingIsCancel) "1=1" else "kind != 'CANCEL'"
        db.execSQL(
            """
            DELETE FROM $TABLE_OUTBOX_V2 WHERE msg_id IN (
                SELECT msg_id FROM $TABLE_OUTBOX_V2 WHERE $cancelFilter ORDER BY urgency ASC, hop_count DESC, created ASC LIMIT $excess2
            )
            """.trimIndent()
        )
    }

    @Synchronized
    override fun reserveTransferAtomic(msgId: String, record: TransferRecord, debitTokens: Int): Boolean {
        if (debitTokens < 0) return false
        val db = writableDatabase
        val normMsg = msgId.lowercase()
        val normTid = record.transferId.lowercase()

        db.beginTransaction()
        return try {
            val existTid = db.rawQuery("SELECT 1 FROM $TABLE_TRANSFERS WHERE transfer_id = ?", arrayOf(normTid))
            val dup = existTid.moveToFirst()
            existTid.close()
            if (dup) return false

            val tokCur = db.rawQuery("SELECT tokens_remaining FROM $TABLE_OUTBOX_V2 WHERE msg_id = ?", arrayOf(normMsg))
            if (!tokCur.moveToFirst()) {
                tokCur.close()
                return false
            }
            val currentTokens = tokCur.getInt(0)
            tokCur.close()
            if (currentTokens < debitTokens) return false

            db.execSQL(
                "UPDATE $TABLE_OUTBOX_V2 SET tokens_remaining = ? WHERE msg_id = ?",
                arrayOf(currentTokens - debitTokens, normMsg)
            )
            val cv = ContentValues().apply {
                put("transfer_id", normTid)
                put("msg_id", normMsg)
                put("from_node_id", record.fromNodeId.lowercase())
                put("to_node_id", record.toNodeId.lowercase())
                put("hop_count", record.hopCount)
                put("tokens_allocated", record.tokensAllocated)
                put("ack_status", AckStatus.RESERVED.name)
                put("ts", record.ts)
            }
            db.insertOrThrow(TABLE_TRANSFERS, null, cv)
            db.setTransactionSuccessful()
            true
        } finally {
            db.endTransaction()
        }
    }

    @Synchronized
    override fun getTransferRecord(transferId: String): TransferRecord? {
        val cursor = readableDatabase.rawQuery(
            "SELECT transfer_id, msg_id, from_node_id, to_node_id, hop_count, tokens_allocated, ack_status, ts FROM $TABLE_TRANSFERS WHERE transfer_id = ?",
            arrayOf(transferId.lowercase())
        )
        val rec = if (cursor.moveToFirst()) {
            TransferRecord(
                transferId = cursor.getString(0),
                msgId = cursor.getString(1),
                fromNodeId = cursor.getString(2),
                toNodeId = cursor.getString(3),
                hopCount = cursor.getInt(4),
                tokensAllocated = cursor.getInt(5),
                ackStatus = AckStatus.valueOf(cursor.getString(6)),
                ts = cursor.getLong(7)
            )
        } else null
        cursor.close()
        return rec
    }

    @Synchronized
    override fun getPendingTransfersForPeer(peerNodeId: String): List<TransferRecord> {
        val list = mutableListOf<TransferRecord>()
        val cursor = readableDatabase.rawQuery(
            "SELECT transfer_id, msg_id, from_node_id, to_node_id, hop_count, tokens_allocated, ack_status, ts FROM $TABLE_TRANSFERS WHERE to_node_id = ? AND ack_status IN ('RESERVED', 'IN_FLIGHT', 'TIMEOUT')",
            arrayOf(peerNodeId.lowercase())
        )
        while (cursor.moveToNext()) {
            list.add(
                TransferRecord(
                    transferId = cursor.getString(0),
                    msgId = cursor.getString(1),
                    fromNodeId = cursor.getString(2),
                    toNodeId = cursor.getString(3),
                    hopCount = cursor.getInt(4),
                    tokensAllocated = cursor.getInt(5),
                    ackStatus = AckStatus.valueOf(cursor.getString(6)),
                    ts = cursor.getLong(7)
                )
            )
        }
        cursor.close()
        return list
    }

    @Synchronized
    override fun updateTransferStatus(transferId: String, status: AckStatus, nowSec: Long) {
        val normTid = transferId.lowercase()
        val rec = getTransferRecord(normTid) ?: return
        val cv = ContentValues().apply {
            put("ack_status", status.name)
            put("ts", nowSec)
        }
        writableDatabase.update(TABLE_TRANSFERS, cv, "transfer_id = ?", arrayOf(normTid))
        if (status == AckStatus.ACKED) {
            writableDatabase.execSQL(
                "UPDATE $TABLE_OUTBOX_V2 SET relayed_peers_count = relayed_peers_count + 1, status = CASE WHEN delivered_hq_ack = 1 THEN 'DELIVERED_HQ' ELSE 'RELAYED' END WHERE msg_id = ?",
                arrayOf(rec.msgId)
            )
        }
    }

    @Synchronized
    override fun markDeliveredToHq(msgId: String, ackFromNodeId: String, nowSec: Long) {
        val normMsg = msgId.lowercase()
        val cv = ContentValues().apply {
            put("msg_id", normMsg)
            put("ack_from_node_id", ackFromNodeId.lowercase())
            put("acked_at", nowSec)
        }
        writableDatabase.insertWithOnConflict(TABLE_DELIVERY_ACKS, null, cv, SQLiteDatabase.CONFLICT_IGNORE)
        writableDatabase.execSQL(
            "UPDATE $TABLE_OUTBOX_V2 SET delivered_hq_ack = 1, status = 'DELIVERED_HQ' WHERE msg_id = ?",
            arrayOf(normMsg)
        )
    }

    @Synchronized
    override fun clearV2All() {
        writableDatabase.delete(TABLE_OUTBOX_V2, null, null)
        writableDatabase.delete(TABLE_HIGHWATER, null, null)
        writableDatabase.delete(TABLE_TRANSFERS, null, null)
        writableDatabase.delete(TABLE_DELIVERY_ACKS, null, null)
    }
}
