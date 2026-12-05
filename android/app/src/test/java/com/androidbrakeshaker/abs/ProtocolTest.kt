package com.androidbrakeshaker.abs

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class ProtocolTest {
    @Test
    fun goldenPacketsMatchThePythonBridge() {
        val abs = Cue(Protocol.Effect.ABS, 180, Protocol.Flags.CONTINUOUS, 0, Protocol.Pattern.RUMBLE, 1)
        assertEquals("494841500101b40100000300010052ac", Protocol.encode(abs).toHex())
        val gear = Cue(
            Protocol.Effect.GEAR_SHIFT,
            160,
            Protocol.Flags.ONESHOT or Protocol.Flags.TEST,
            25,
            Protocol.Pattern.CLICK,
            2,
        )
        assertEquals("494841500103a00c190001000200bb58", Protocol.encode(gear).toHex())
        val impact = Cue(Protocol.Effect.IMPACT, 255, Protocol.Flags.ONESHOT, 50, Protocol.Pattern.THUD, 3)
        assertEquals("494841500108ff04320004000300d5a4", Protocol.encode(impact).toHex())
        assertEquals(abs, Protocol.decode(Protocol.encode(abs)))
    }

    @Test
    fun rejectsGarbageAndReframesAStream() {
        assertNull(Protocol.decode("this is not a cue".toByteArray()))
        val first = Protocol.encode(Cue(Protocol.Effect.GEAR_SHIFT, 80, Protocol.Flags.ONESHOT, 25, Protocol.Pattern.CLICK, 1))
        val second = Protocol.encode(Cue(Protocol.Effect.IMPACT, 255, Protocol.Flags.ONESHOT, 50, Protocol.Pattern.THUD, 2))
        var pending = ByteArray(0)
        val found = ArrayList<Cue>()
        val blob = byteArrayOf(0) + first + second
        var index = 0
        while (index < blob.size) {
            val end = minOf(index + 3, blob.size)
            val fed = Protocol.feed(pending, blob.copyOfRange(index, end))
            pending = fed.first
            found.addAll(fed.second)
            index = end
        }
        assertEquals(listOf(Protocol.Effect.GEAR_SHIFT, Protocol.Effect.IMPACT), found.map { it.effect })
    }

    @Test
    fun discoveryAnnounceMatches() {
        val packet = Protocol.encodeDiscovery(Protocol.Disc.ANNOUNCE, 47821, Protocol.Caps.AMPLITUDE, "Pixel")
        assertEquals("494850440101cdba010005506978656ce212", packet.toHex())
        val decoded = Protocol.decodeDiscovery(packet)
        assertNotNull(decoded)
        assertEquals(Protocol.Disc.ANNOUNCE, decoded!!.first)
        assertEquals("Pixel", decoded.second.name)
        assertEquals(47821, decoded.second.port)
    }

    @Test
    fun linkClassificationAndPatterns() {
        assertEquals("USB cable", classifyLink("127.0.0.1", viaTcp = true, usbPrefixes = emptyList()))
        assertEquals("USB tether", classifyLink("192.168.42.129", viaTcp = false, usbPrefixes = listOf("192.168.42.")))
        assertEquals("Wi-Fi", classifyLink("192.168.1.20", viaTcp = false, usbPrefixes = listOf("192.168.42.")))
        assertEquals("usb", interfaceKind("rndis0"))
        assertEquals("wifi", interfaceKind("wlan0"))

        val wave = Haptics.continuous(Protocol.Effect.ABS, 180, hasAmplitudeControl = true)
        assertEquals(0, wave.repeat)
        assertEquals(180, wave.amplitudes[0])
        val click = Haptics.oneshot(
            Cue(Protocol.Effect.GEAR_SHIFT, 200, Protocol.Flags.ONESHOT, 25, Protocol.Pattern.CLICK, 1),
            200,
            hasAmplitudeControl = false,
        )
        assertEquals(-1, click.repeat)
        assertEquals(255, click.amplitudes[0])

        val fresh = booleanArrayOf(false, true, true, false, false, false, false, false, false)
        val desired = intArrayOf(0, 100, 200, 0, 0, 0, 0, 0, 0)
        assertEquals(Protocol.Effect.KERB, Haptics.chooseContinuous(desired, fresh))
        assertEquals(0, Haptics.scale(0, 1f))
        assertEquals(90, Haptics.scale(180, 0.5f))
    }
}
