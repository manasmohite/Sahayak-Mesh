package com.sp19.sahayakmesh.store

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.sp19.sahayakmesh.spike.nearby.PacketModel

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

class OutboxStore(context: Context, dbName: String = "sahayak_outbox.db") :
    SQLiteOpenHelper(context, dbName, null, 1), IOutboxStore {

    companion object {
        const val TABLE_OUTBOX = "outbox"
        const val TABLE_SEEN = "seen"
        const val TABLE_PEERS = "peers"
        const val MAX_BUFFER_CAPACITY = 500
    }

    override fun onCreate(db: SQLiteDatabase) {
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

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        db.execSQL("DROP TABLE IF EXISTS $TABLE_OUTBOX")
        db.execSQL("DROP TABLE IF EXISTS $TABLE_SEEN")
        db.execSQL("DROP TABLE IF EXISTS $TABLE_PEERS")
        onCreate(db)
    }

    @Synchronized
    fun isMsgSeen(msgId: String): Boolean {
        val cursor = readableDatabase.rawQuery(
            "SELECT 1 FROM $TABLE_SEEN WHERE msg_id = ?",
            arrayOf(msgId)
        )
        val seen = cursor.moveToFirst()
        cursor.close()
        return seen
    }

    @Synchronized
    fun markMsgSeen(msgId: String): Boolean {
        if (isMsgSeen(msgId)) return false
        val cv = ContentValues().apply {
            put("msg_id", msgId)
            put("first_seen", System.currentTimeMillis() / 1000)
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
    fun insertPacket(packet: PacketModel, source: String = "LOCAL", status: String = "QUEUED"): Boolean {
        markMsgSeen(packet.msgId)
        evictIfOverCapacity()

        val cv = ContentValues().apply {
            put("msg_id", packet.msgId)
            put("packet_blob", packet.toJsonString())
            put("created", System.currentTimeMillis() / 1000)
            put("hop_count", packet.hopCount)
            put("ttl_expiry", packet.ttlExpiry)
            put("source", source)
            put("status", status)
            put("relayed_peers_count", 0)
        }

        val res = writableDatabase.insertWithOnConflict(
            TABLE_OUTBOX,
            null,
            cv,
            SQLiteDatabase.CONFLICT_REPLACE
        )
        return res != -1L
    }

    @Synchronized
    fun getAllHeldMsgIds(): List<String> {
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
    fun getPacket(msgId: String): PacketModel? {
        val cursor = readableDatabase.rawQuery(
            "SELECT packet_blob FROM $TABLE_OUTBOX WHERE msg_id = ?",
            arrayOf(msgId)
        )
        var packet: PacketModel? = null
        if (cursor.moveToFirst()) {
            packet = PacketModel.fromJson(cursor.getString(0))
        }
        cursor.close()
        return packet
    }

    @Synchronized
    fun getOutboxRecords(): List<OutboxRecord> {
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
    fun updatePacketStatus(msgId: String, status: String) {
        val cv = ContentValues().apply {
            put("status", status)
        }
        writableDatabase.update(TABLE_OUTBOX, cv, "msg_id = ?", arrayOf(msgId))
    }

    @Synchronized
    fun incrementRelayedCount(msgId: String) {
        writableDatabase.execSQL(
            "UPDATE $TABLE_OUTBOX SET relayed_peers_count = relayed_peers_count + 1, status = 'RELAYED' WHERE msg_id = ?",
            arrayOf(msgId)
        )
    }

    @Synchronized
    fun recordPeerSync(endpointId: String, peerName: String) {
        val cv = ContentValues().apply {
            put("endpoint_id", endpointId)
            put("peer_name", peerName)
            put("last_sync", System.currentTimeMillis() / 1000)
        }
        writableDatabase.insertWithOnConflict(
            TABLE_PEERS,
            null,
            cv,
            SQLiteDatabase.CONFLICT_REPLACE
        )
    }

    @Synchronized
    fun evictIfOverCapacity(maxCapacity: Int = MAX_BUFFER_CAPACITY) {
        val now = System.currentTimeMillis() / 1000
        // 1. Evict expired first
        writableDatabase.delete(TABLE_OUTBOX, "ttl_expiry < ?", arrayOf(now.toString()))

        // 2. Check total count
        val cursor = readableDatabase.rawQuery("SELECT COUNT(*) FROM $TABLE_OUTBOX", null)
        var count = 0
        if (cursor.moveToFirst()) {
            count = cursor.getInt(0)
        }
        cursor.close()

        // 3. Evict oldest highest-hop if still exceeding capacity
        if (count > maxCapacity) {
            val toRemove = count - maxCapacity
            writableDatabase.execSQL(
                """
                DELETE FROM $TABLE_OUTBOX WHERE msg_id IN (
                    SELECT msg_id FROM $TABLE_OUTBOX ORDER BY hop_count DESC, created ASC LIMIT $toRemove
                )
                """.trimIndent()
            )
        }
    }

    @Synchronized
    fun clearAll() {
        writableDatabase.delete(TABLE_OUTBOX, null, null)
        writableDatabase.delete(TABLE_SEEN, null, null)
        writableDatabase.delete(TABLE_PEERS, null, null)
    }
}
