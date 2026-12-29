package com.sp19.sahayakmesh.mesh

import com.sp19.sahayakmesh.spike.nearby.PacketModel
import com.sp19.sahayakmesh.store.IOutboxStore
import org.json.JSONArray
import org.json.JSONObject

interface Router {
    fun onEncounter(endpointId: String, peerName: String)
    fun createSummaryVectorJson(): String
    fun selectPacketsToSend(peerSummary: List<String>): List<PacketModel>
    fun onPacketReceived(packet: PacketModel, fromEndpointId: String): Boolean
}

class EpidemicRouter(
    private val outboxStore: IOutboxStore,
    private val hopLimit: Int = 8
) : Router {

    override fun onEncounter(endpointId: String, peerName: String) {
        outboxStore.recordPeerSync(endpointId, peerName)
    }

    override fun createSummaryVectorJson(): String {
        val heldIds = outboxStore.getAllHeldMsgIds()
        val json = JSONObject()
        json.put("type", "SUMMARY_VECTOR")
        val arr = JSONArray()
        heldIds.forEach { arr.put(it) }
        json.put("held_ids", arr)
        return json.toString()
    }

    override fun selectPacketsToSend(peerSummary: List<String>): List<PacketModel> {
        val localIds = outboxStore.getAllHeldMsgIds()
        val peerSet = peerSummary.toSet()
        val missingForPeer = localIds.filter { !peerSet.contains(it) }

        val packets = mutableListOf<PacketModel>()
        for (id in missingForPeer) {
            val pkt = outboxStore.getPacket(id)
            if (pkt != null) {
                packets.add(pkt)
            }
        }
        return packets
    }

    /** Call only after transport/application confirms successful handoff. */
    fun markPacketSent(msgId: String) {
        outboxStore.incrementRelayedCount(msgId)
    }

    override fun onPacketReceived(packet: PacketModel, fromEndpointId: String): Boolean {
        val now = System.currentTimeMillis() / 1000

        // 1. Drop if TTL expired
        if (packet.ttlExpiry < now) {
            return false
        }

        // 2. Drop if hop limit exceeded
        if (packet.hopCount >= hopLimit) {
            return false
        }

        // 3. Drop if already seen
        if (outboxStore.isMsgSeen(packet.msgId)) {
            return false
        }

        // 4. Increment hop count for store-and-forward relay
        packet.hopCount += 1

        // 5. Insert into local outbox
        outboxStore.insertPacket(
            packet = packet,
            source = "RELAY",
            status = "BUFFERED"
        )
        return true
    }

    companion object {
        fun parseSummaryVector(jsonStr: String): List<String>? {
            return try {
                val json = JSONObject(jsonStr)
                if (json.optString("type") != "SUMMARY_VECTOR") return null
                val arr = json.optJSONArray("held_ids") ?: return emptyList()
                val list = mutableListOf<String>()
                for (i in 0 until arr.length()) {
                    list.add(arr.getString(i))
                }
                list
            } catch (e: Exception) {
                null
            }
        }
    }
}
