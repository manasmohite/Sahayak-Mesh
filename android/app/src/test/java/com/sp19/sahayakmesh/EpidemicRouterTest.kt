package com.sp19.sahayakmesh

import com.sp19.sahayakmesh.mesh.EpidemicRouter
import com.sp19.sahayakmesh.spike.nearby.PacketModel
import com.sp19.sahayakmesh.store.IOutboxStore
import com.sp19.sahayakmesh.store.OutboxRecord
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test

class FakeOutboxStore : IOutboxStore {
    val packets = mutableMapOf<String, PacketModel>()
    val seen = mutableSetOf<String>()
    val records = mutableListOf<OutboxRecord>()

    override fun isMsgSeen(msgId: String): Boolean = seen.contains(msgId)

    override fun markMsgSeen(msgId: String): Boolean {
        if (seen.contains(msgId)) return false
        seen.add(msgId)
        return true
    }

    override fun insertPacket(packet: PacketModel, source: String, status: String): Boolean {
        markMsgSeen(packet.msgId)
        packets[packet.msgId] = packet
        records.add(
            OutboxRecord(
                msgId = packet.msgId,
                packetBlob = packet.toJsonString(),
                created = System.currentTimeMillis() / 1000,
                hopCount = packet.hopCount,
                ttlExpiry = packet.ttlExpiry,
                source = source,
                status = status,
                relayedPeersCount = 0
            )
        )
        return true
    }

    override fun getAllHeldMsgIds(): List<String> = packets.keys.toList()

    override fun getPacket(msgId: String): PacketModel? = packets[msgId]

    override fun getOutboxRecords(): List<OutboxRecord> = records.toList()

    override fun updatePacketStatus(msgId: String, status: String) {}

    override fun incrementRelayedCount(msgId: String) {}

    override fun recordPeerSync(endpointId: String, peerName: String) {}

    override fun clearAll() {
        packets.clear()
        seen.clear()
        records.clear()
    }
}

class EpidemicRouterTest {

    private lateinit var fakeStore: FakeOutboxStore
    private lateinit var router: EpidemicRouter

    @Before
    fun setUp() {
        fakeStore = FakeOutboxStore()
        router = EpidemicRouter(fakeStore, hopLimit = 8)
    }

    @Test
    fun testSummaryVectorRoundTrip() {
        val p1 = PacketModel(msgId = "1111aaaa", hopCount = 0)
        val p2 = PacketModel(msgId = "2222bbbb", hopCount = 1)
        fakeStore.insertPacket(p1)
        fakeStore.insertPacket(p2)

        val summaryJson = router.createSummaryVectorJson()
        val parsed = EpidemicRouter.parseSummaryVector(summaryJson)

        assertNotNull(parsed)
        assertEquals(2, parsed?.size)
        assertTrue(parsed!!.contains("1111aaaa"))
        assertTrue(parsed.contains("2222bbbb"))
    }

    @Test
    fun testSelectMissingPacketsToSend() {
        val p1 = PacketModel(msgId = "1111aaaa")
        val p2 = PacketModel(msgId = "2222bbbb")
        val p3 = PacketModel(msgId = "3333cccc")
        fakeStore.insertPacket(p1)
        fakeStore.insertPacket(p2)
        fakeStore.insertPacket(p3)

        // Peer only has p2
        val peerHeldIds = listOf("2222bbbb")
        val toSend = router.selectPacketsToSend(peerHeldIds)

        // Router should send p1 and p3
        assertEquals(2, toSend.size)
        val sentIds = toSend.map { it.msgId }
        assertTrue(sentIds.contains("1111aaaa"))
        assertTrue(sentIds.contains("3333cccc"))
        assertFalse(sentIds.contains("2222bbbb"))
    }

    @Test
    fun testAcceptNewPacketAndIncrementHop() {
        val incoming = PacketModel(
            msgId = "incoming1",
            hopCount = 1,
            ttlExpiry = System.currentTimeMillis() / 1000 + 3600
        )

        val accepted = router.onPacketReceived(incoming, fromEndpointId = "peer_b")
        assertTrue(accepted)
        assertEquals(2, incoming.hopCount) // Incremented 1 -> 2
        assertTrue(fakeStore.isMsgSeen("incoming1"))
        assertNotNull(fakeStore.getPacket("incoming1"))
    }

    @Test
    fun testRejectDuplicatePacket() {
        val incoming = PacketModel(
            msgId = "dup_packet",
            hopCount = 0,
            ttlExpiry = System.currentTimeMillis() / 1000 + 3600
        )

        val firstAccept = router.onPacketReceived(incoming, fromEndpointId = "peer_b")
        assertTrue(firstAccept)

        // Resend duplicate packet
        val secondAccept = router.onPacketReceived(incoming, fromEndpointId = "peer_b")
        assertFalse(secondAccept) // Rejected as duplicate
    }

    @Test
    fun testDropExpiredTtlPacket() {
        val expiredPacket = PacketModel(
            msgId = "expired1",
            hopCount = 0,
            ttlExpiry = (System.currentTimeMillis() / 1000) - 60 // Expired 1 min ago
        )

        val accepted = router.onPacketReceived(expiredPacket, fromEndpointId = "peer_b")
        assertFalse(accepted)
    }

    @Test
    fun testDropHopLimitExceededPacket() {
        val highHopPacket = PacketModel(
            msgId = "high_hop",
            hopCount = 8, // At hop limit
            ttlExpiry = System.currentTimeMillis() / 1000 + 3600
        )

        val accepted = router.onPacketReceived(highHopPacket, fromEndpointId = "peer_b")
        assertFalse(accepted)
    }
}
