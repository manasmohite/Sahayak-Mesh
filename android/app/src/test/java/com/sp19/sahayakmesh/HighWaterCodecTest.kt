package com.sp19.sahayakmesh

import com.sp19.sahayakmesh.mesh.HighWaterCodec
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File

class HighWaterCodecTest {

    private fun loadFixture(): JSONObject {
        val candidates = listOf(
            File("../shared/fixtures/hw_table_golden.json"),
            File("../../shared/fixtures/hw_table_golden.json"),
            File("shared/fixtures/hw_table_golden.json")
        )
        val f = candidates.firstOrNull { it.exists() }
            ?: error("Could not locate shared/fixtures/hw_table_golden.json from ${File(".").absolutePath}")
        return JSONObject(f.readText())
    }

    @Test
    fun testKotlinHighWaterCodecMatchesPythonGoldenFixture() {
        val fx = loadFixture()
        val entriesJson = fx.getJSONObject("entries")
        val map = mutableMapOf<String, Int>()
        for (k in entriesJson.keys()) {
            map[k] = entriesJson.getInt(k)
        }

        val raw = HighWaterCodec.encode(map)
        assertEquals(fx.getInt("expected_byte_len"), raw.size)
        assertEquals(fx.getString("expected_hex"), raw.joinToString("") { "%02x".format(it) })
        assertEquals(fx.getString("expected_b64"), HighWaterCodec.encodeBase64(map))

        val decoded = HighWaterCodec.decodeBase64(fx.getString("expected_b64"))
        val expDec = fx.getJSONObject("expected_decoded_digests")
        assertEquals(expDec.length(), decoded.size)
        for (k in expDec.keys()) {
            assertEquals(expDec.getInt(k), decoded[k])
        }
    }

    @Test(expected = IllegalArgumentException::class)
    fun testRejectsBadLength() {
        HighWaterCodec.decode(ByteArray(9))
    }
}
