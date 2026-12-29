package com.sp19.sahayakmesh

import com.sp19.sahayakmesh.mesh.NodeIdentity
import com.sp19.sahayakmesh.mesh.NodeRole
import com.sp19.sahayakmesh.mesh.PaarRouter
import com.sp19.sahayakmesh.mesh.PeerContext
import com.sp19.sahayakmesh.mesh.ReceiveOutcome
import com.sp19.sahayakmesh.mesh.RoutingMode
import com.sp19.sahayakmesh.mesh.RoutingPolicy
import com.sp19.sahayakmesh.mesh.TopologyConfig
import com.sp19.sahayakmesh.spike.nearby.AckStatus
import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import com.sp19.sahayakmesh.spike.nearby.TransferAck
import com.sp19.sahayakmesh.store.InMemoryV2OutboxStore
import org.junit.Assert.*
import org.junit.Test

class PaarRouterTest {

    private val originA = "a1b2c3d4e5f60718"
    private val originB = "b1c2d3e4f5061728"
    private val relay1Id = "c1d2e3f405162738"
    private val relay2Id = "d1e2f30415263748"
    private val hqId = "9988776655443322"

    private val req1 = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
    private val req2 = "1234567890abcdef1234567890abcdef"

    private fun makePacket(
        msgId: String,
        originId: String = originA,
        requestId: String = req1,
        revision: Int = 1,
        kind: RevisionKind = RevisionKind.UPSERT,
        urgency: Int = 3,
        originTs: Long = 1000L,
        expiresAt: Long = 5000L,
        sig: String = "dmFsaWRzaWc="
    ): PacketV2Model = PacketV2Model(
        msgId = msgId,
        requestId = requestId,
        originId = originId,
        type = "REPORT",
        revision = revision,
        kind = kind,
        originTs = originTs,
        expiresAt = expiresAt,
        urgency = urgency,
        body = "eyJwbGFjZWhvbGRlciI6dHJ1ZX0=",
        sig = sig
    )

    private fun hex32(n: Int): String = n.toString(16).padStart(32, '0')

    @Test
    fun testV2BeforeV1AndDuplicateV2AndCancelTombstone() {
        val store = InMemoryV2OutboxStore()
        val router = PaarRouter(
            mode = RoutingMode.PAAR,
            localNode = NodeIdentity(hqId, "HQ", NodeRole.HQ_GATEWAY),
            store = store
        )

        val v1 = makePacket(hex32(1), revision = 1, originTs = 1000)
        val v2 = makePacket(hex32(2), revision = 2, originTs = 1100)
        val v3Cancel = makePacket(hex32(3), revision = 3, kind = RevisionKind.CANCEL, originTs = 1200)

        assertEquals(ReceiveOutcome.ACCEPTED_NEW, router.onPacketReceived(v2, hex32(101), relay1Id, 1, 0, 1300).outcome)
        assertEquals(ReceiveOutcome.REJECTED_DUPLICATE_MSG, router.onPacketReceived(v2, hex32(102), relay1Id, 1, 0, 1305).outcome)
        assertEquals(ReceiveOutcome.REJECTED_STALE_REVISION, router.onPacketReceived(v1, hex32(103), relay1Id, 1, 0, 1310).outcome)

        assertEquals(2, store.getHighWater(originA, req1)?.highestRevision)

        // Cancel v3 accepted; replaying v1 with new transfer cannot resurrect
        assertEquals(ReceiveOutcome.ACCEPTED_NEW, router.onPacketReceived(v3Cancel, hex32(104), relay1Id, 1, 0, 1400).outcome)
        assertEquals(RevisionKind.CANCEL, store.getHighWater(originA, req1)?.kind)
        assertEquals(ReceiveOutcome.REJECTED_STALE_REVISION, router.onPacketReceived(v1, hex32(105), relay1Id, 1, 0, 1410).outcome)
    }

    @Test
    fun testSeparateOriginsNeverCollide() {
        val store = InMemoryV2OutboxStore()
        val router = PaarRouter(
            mode = RoutingMode.PAAR,
            localNode = NodeIdentity(hqId, "HQ", NodeRole.HQ_GATEWAY),
            store = store
        )
        val a1 = makePacket(hex32(1), originId = originA, requestId = req1, revision = 5)
        val b1 = makePacket(hex32(2), originId = originB, requestId = req1, revision = 1)
        assertTrue(router.onPacketReceived(a1, hex32(201), relay1Id, 1, 0, 1500).accepted)
        assertTrue(router.onPacketReceived(b1, hex32(202), relay1Id, 1, 0, 1500).accepted)
        assertEquals(5, store.getHighWater(originA, req1)?.highestRevision)
        assertEquals(1, store.getHighWater(originB, req1)?.highestRevision)
    }

    @Test
    fun testMalformedNewerHeaderCannotSuppressValidOldReport() {
        val store = InMemoryV2OutboxStore()
        val router = PaarRouter(
            mode = RoutingMode.PAAR,
            localNode = NodeIdentity(relay1Id, "R1", NodeRole.RELAY),
            store = store,
            packetVerifier = { it.sig != "BADSIG" }
        )
        val validV1 = makePacket(hex32(1), revision = 1, sig = "GOODSIG")
        val forgedV9 = makePacket(hex32(9), revision = 9, sig = "BADSIG")

        assertTrue(router.onPacketReceived(validV1, hex32(301), originA, 1, 2, 1200).accepted)
        val badRes = router.onPacketReceived(forgedV9, hex32(302), originA, 1, 2, 1210)
        assertEquals(ReceiveOutcome.REJECTED_UNVERIFIED, badRes.outcome)
        assertFalse(store.isMsgSeen(forgedV9.msgId))
        assertEquals(1, store.getHighWater(originA, req1)?.highestRevision)
        assertFalse(store.getV2Record(validV1.msgId)!!.suppressed)
    }

    @Test
    fun testFourNodeTokenConservationAndDisconnectRetry() {
        val sA = InMemoryV2OutboxStore()
        val sR1 = InMemoryV2OutboxStore()
        val sR2 = InMemoryV2OutboxStore()
        val sHQ = InMemoryV2OutboxStore()

        val nA = PaarRouter(RoutingMode.PAAR, NodeIdentity(originA, "A", NodeRole.FIELD), sA, initialSprayBudget = 4)
        val nR1 = PaarRouter(RoutingMode.PAAR, NodeIdentity(relay1Id, "R1", NodeRole.RELAY), sR1, initialSprayBudget = 4)
        val nR2 = PaarRouter(RoutingMode.PAAR, NodeIdentity(relay2Id, "R2", NodeRole.RELAY), sR2, initialSprayBudget = 4)
        val nHQ = PaarRouter(RoutingMode.PAAR, NodeIdentity(hqId, "HQ", NodeRole.HQ_GATEWAY), sHQ, initialSprayBudget = 4)

        val pkt = makePacket(hex32(10), urgency = 5, originTs = 1000, expiresAt = 9000)
        assertTrue(nA.originatePacket(pkt, 1000))
        assertEquals(4, sA.getV2Record(pkt.msgId)!!.tokensRemaining)

        // Contact 1: A -> R1 gets floor(4/2)=2, A keeps 2
        val sel1 = nA.selectTransfers(PeerContext("e1", relay1Id, NodeRole.RELAY, 1010), 1010)
        assertEquals(1, sel1.size)
        assertEquals(2, sel1[0].transferRecord.tokensAllocated)
        assertEquals(2, sA.getV2Record(pkt.msgId)!!.tokensRemaining)

        // Disconnect before ACK -> mark failed; retry to DIFFERENT peer R2 gets only floor(2/2)=1 (never reissues R1's 2!)
        nA.onTransferFailed(sel1[0].transferRecord.transferId, "disconnect", 1015)
        val selR2 = nA.selectTransfers(PeerContext("e2", relay2Id, NodeRole.RELAY, 1020), 1020)
        assertEquals(1, selR2.size)
        assertEquals(1, selR2[0].transferRecord.tokensAllocated)
        assertEquals(1, sA.getV2Record(pkt.msgId)!!.tokensRemaining)

        // Reconnect to R1 -> retries exact same transfer_id with 2 tokens, no extra minting!
        val selRetry = nA.selectTransfers(PeerContext("e1b", relay1Id, NodeRole.RELAY, 1025), 1025)
        assertEquals(1, selRetry.size)
        assertTrue(selRetry[0].isRetry)
        assertEquals(sel1[0].transferRecord.transferId, selRetry[0].transferRecord.transferId)
        assertEquals(2, selRetry[0].transferRecord.tokensAllocated)

        // R1 accepts and ACKs; duplicate ACK is idempotent
        val rx1 = nR1.onPacketReceived(pkt, selRetry[0].transferRecord.transferId, originA, 1, 2, 1026)
        assertTrue(rx1.accepted)
        val ack1 = checkNotNull(rx1.ack)
        nA.onTransferAck(ack1, 1027)
        nA.onTransferAck(ack1, 1028)
        assertEquals(AckStatus.ACKED, sA.getTransferRecord(selRetry[0].transferRecord.transferId)?.ackStatus)

        // R2 accepts 1 token; total tokens across A(1)+R1(2)+R2(1) == 4 (conserved!)
        val rx2 = nR2.onPacketReceived(pkt, selR2[0].transferRecord.transferId, originA, 1, 1, 1029)
        assertTrue(rx2.accepted)
        val totalTokens =
            sA.getV2Record(pkt.msgId)!!.tokensRemaining +
                sR1.getV2Record(pkt.msgId)!!.tokensRemaining +
                sR2.getV2Record(pkt.msgId)!!.tokensRemaining
        assertEquals(4, totalTokens)

        // A has 1 token left: cannot relay to another relay, CAN deliver directly to HQ!
        val directToHq = nA.selectTransfers(PeerContext("hq", hqId, NodeRole.HQ_GATEWAY, 1030), 1030)
        assertEquals(1, directToHq.size)
        val hqRx = nHQ.onPacketReceived(pkt, directToHq[0].transferRecord.transferId, originA, 1, 0, 1031)
        assertTrue(hqRx.accepted)
        nA.onTransferAck(hqRx.ack!!, 1032)
        assertTrue(sA.isDeliveredToHq(pkt.msgId))
        // Once HQ-ACKed, A stops forwarding it!
        assertTrue(nA.selectTransfers(PeerContext("hq2", hqId, NodeRole.HQ_GATEWAY, 1040), 1040).isEmpty())
    }

    @Test
    fun testUtilityRankingAndStrictBufferCapAndExpiry() {
        val store = InMemoryV2OutboxStore(maxCapacity = 2)
        val router = PaarRouter(RoutingMode.PAAR, NodeIdentity(originA, "A", NodeRole.FIELD), store)

        val routine = makePacket(hex32(1), requestId = req1, revision = 1, urgency = 1, originTs = 1000, expiresAt = 2000)
        val criticalRev = makePacket(hex32(2), requestId = req2, revision = 2, urgency = 5, originTs = 1000, expiresAt = 2000)
        val expired = makePacket(hex32(3), requestId = req1, revision = 3, urgency = 5, originTs = 100, expiresAt = 500)

        assertFalse(router.originatePacket(expired, 1000))
        assertTrue(router.originatePacket(routine, 1000))
        assertTrue(router.originatePacket(criticalRev, 1000))

        val ranked = router.selectTransfers(PeerContext("hq", hqId, NodeRole.HQ_GATEWAY, 1500), 1500)
        assertEquals(2, ranked.size)
        assertEquals(criticalRev.msgId, ranked[0].packet.msgId)
        assertTrue(ranked[0].utilityScore > ranked[1].utilityScore)

        val expectedCriticalU = RoutingPolicy.computeUtility(5, 2, RevisionKind.UPSERT, 1000, 2000, 1500)
        assertEquals(expectedCriticalU, ranked[0].utilityScore, 1e-9)

        // Direct topology rule check
        val chain = TopologyConfig(mode = TopologyConfig.TopologyMode.RELAY_CHAIN_ABC)
        assertFalse(chain.shouldConnect(NodeRole.FIELD, hqId, NodeRole.HQ_GATEWAY))
        assertTrue(chain.shouldConnect(NodeRole.FIELD, relay1Id, NodeRole.RELAY))
        assertTrue(chain.shouldConnect(NodeRole.RELAY, hqId, NodeRole.HQ_GATEWAY))
    }
}
