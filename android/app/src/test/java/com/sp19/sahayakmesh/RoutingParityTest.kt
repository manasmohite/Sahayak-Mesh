package com.sp19.sahayakmesh

import com.sp19.sahayakmesh.mesh.NodeIdentity
import com.sp19.sahayakmesh.mesh.NodeRole
import com.sp19.sahayakmesh.mesh.PaarRouter
import com.sp19.sahayakmesh.mesh.PeerContext
import com.sp19.sahayakmesh.mesh.RoutingMode
import com.sp19.sahayakmesh.spike.nearby.PacketV2Model
import com.sp19.sahayakmesh.spike.nearby.RevisionKind
import com.sp19.sahayakmesh.store.InMemoryV2OutboxStore
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File

/**
 * Executes the exact same JSON trace as Python `tests/test_routing_parity.py`
 * and asserts identical ordered forwarding decisions, token splits, suppression, and HQ state.
 */
class RoutingParityTest {

    private fun loadParityTrace(): JSONObject {
        val candidates = listOf(
            File("../shared/fixtures/routing_parity_trace.json"),
            File("../../shared/fixtures/routing_parity_trace.json"),
            File("shared/fixtures/routing_parity_trace.json")
        )
        val file = candidates.firstOrNull { it.exists() }
            ?: error("Could not locate shared/fixtures/routing_parity_trace.json from ${File(".").absolutePath}")
        return JSONObject(file.readText())
    }

    @Test
    fun testKotlinMatchesGoldenRoutingParityTrace() {
        val trace = loadParityTrace()
        val initialL = trace.getInt("initial_spray_L")
        val hopLimit = trace.getInt("hop_limit")
        val nodesJson = trace.getJSONObject("nodes")

        val stores = mapOf(
            "HQ" to InMemoryV2OutboxStore(10),
            "R1" to InMemoryV2OutboxStore(10),
            "F1" to InMemoryV2OutboxStore(10),
            "R2" to InMemoryV2OutboxStore(10)
        )
        val routers = mapOf(
            "HQ" to PaarRouter(RoutingMode.PAAR, NodeIdentity(nodesJson.getString("HQ"), "HQ", NodeRole.HQ_GATEWAY), stores.getValue("HQ"), initialL, hopLimit),
            "R1" to PaarRouter(RoutingMode.PAAR, NodeIdentity(nodesJson.getString("R1"), "R1", NodeRole.RELAY), stores.getValue("R1"), initialL, hopLimit),
            "F1" to PaarRouter(RoutingMode.PAAR, NodeIdentity(nodesJson.getString("F1"), "F1", NodeRole.FIELD), stores.getValue("F1"), initialL, hopLimit),
            "R2" to PaarRouter(RoutingMode.PAAR, NodeIdentity(nodesJson.getString("R2"), "R2", NodeRole.RELAY), stores.getValue("R2"), initialL, hopLimit)
        )

        val demands = trace.getJSONArray("demands")
        for (i in 0 until demands.length()) {
            val d = demands.getJSONObject(i)
            val pkt = PacketV2Model(
                msgId = d.getString("msg_id"),
                requestId = d.getString("request_id"),
                originId = d.getString("origin_id"),
                type = "REPORT",
                revision = d.getInt("revision"),
                kind = RevisionKind.valueOf(d.getString("kind")),
                originTs = d.getLong("origin_ts"),
                expiresAt = d.getLong("expires_at"),
                urgency = d.getInt("urgency"),
                body = "eyJwYXJpdHkiOnRydWV9",
                sig = "dmFsaWRzaWc="
            )
            assertTrue(routers.getValue("F1").originatePacket(pkt, d.getLong("origin_ts")))
        }

        val contacts = trace.getJSONArray("contacts")
        val expected = trace.getJSONArray("expected_decisions")
        for (i in 0 until contacts.length()) {
            val c = contacts.getJSONObject(i)
            val exp = expected.getJSONObject(i)
            val senderName = c.getString("sender")
            val recvName = c.getString("receiver")
            val now = c.getLong("ts")
            val sender = routers.getValue(senderName)
            val recv = routers.getValue(recvName)
            val senderStore = stores.getValue(senderName)
            val recvStore = stores.getValue(recvName)

            val selected = sender.selectTransfers(
                PeerContext(
                    endpointId = c.getString("id"),
                    peerNodeId = recv.localNode.nodeId,
                    peerRole = recv.localNode.role,
                    contactTimeSec = now,
                    contactByteBudget = 64 * 1024,
                    heldMsgIds = recvStore.getAllHeldV2MsgIds().toSet()
                ),
                now
            )

            val expIds = exp.getJSONArray("ordered_msg_ids")
            val expGrants = exp.getJSONArray("tokens_granted")
            val expAfter = exp.getJSONArray("sender_tokens_after")
            assertEquals("count mismatch at ${c.getString("id")}", expIds.length(), selected.size)

            for (j in selected.indices) {
                val cand = selected[j]
                assertEquals(expIds.getString(j), cand.packet.msgId)
                assertEquals(expGrants.getInt(j), cand.transferRecord.tokensAllocated)
                assertEquals(expAfter.getInt(j), senderStore.getV2Record(cand.packet.msgId)?.tokensRemaining)

                val rx = recv.onPacketReceived(
                    packet = cand.packet,
                    transferId = cand.transferRecord.transferId,
                    fromNodeId = sender.localNode.nodeId,
                    incomingHopCount = cand.transferRecord.hopCount,
                    tokensGranted = cand.transferRecord.tokensAllocated,
                    nowSec = now
                )
                assertTrue(rx.accepted)
                sender.onTransferAck(checkNotNull(rx.ack), now)
            }
        }

        val expHw = trace.getJSONObject("expected_hq_highwater")
        val hqHw = stores.getValue("HQ").getAllHighWater()
        assertEquals(expHw.length(), hqHw.size)
        for (key in expHw.keys()) {
            assertEquals(expHw.getInt(key), hqHw[key]?.highestRevision)
        }
    }
}
