package com.androidbrakeshaker.abs

/**
 * 16-byte cue packets. The layout matches pc-bridge/abs_bridge/protocol.py.
 * TCP (USB cable via adb) is a stream of these packets. UDP is one packet per datagram.
 */
object Protocol {
    const val VERSION = 1
    const val PACKET_SIZE = 16
    const val DISCOVERY_PORT = 47820
    const val CUE_PORT = 47821

    object Effect {
        const val STOP_ALL = 0
        const val ABS = 1
        const val KERB = 2
        const val GEAR_SHIFT = 3
        const val REV_LIMITER = 4
        const val SHIFT_LIGHT = 5
        const val WHEEL_LOCK = 6
        const val WHEELSPIN = 7
        const val IMPACT = 8
    }

    object Flags {
        const val CONTINUOUS = 0x01
        const val STOP = 0x02
        const val ONESHOT = 0x04
        const val TEST = 0x08
    }

    object Pattern {
        const val DEFAULT = 0
        const val CLICK = 1
        const val BUZZ = 2
        const val RUMBLE = 3
        const val THUD = 4
        const val TICK = 5
        const val PULSE = 6
    }

    object Disc {
        const val ANNOUNCE = 1
        const val SEEK = 2
    }

    object Caps {
        const val AMPLITUDE = 0x01
        const val PRIMITIVES = 0x02
        const val KEEP_AWAKE = 0x04
    }

    val EFFECT_NAMES = arrayOf(
        "Stop",
        "ABS",
        "Kerb",
        "Gear shift",
        "Rev limiter",
        "Shift light",
        "Wheel lock",
        "Wheelspin",
        "Impact",
    )

    fun effectName(effect: Int): String = EFFECT_NAMES.getOrElse(effect) { "Effect $effect" }

    fun crc16(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Int {
        var crc = 0xFFFF
        val end = offset + length
        for (index in offset until end) {
            crc = crc xor ((data[index].toInt() and 0xFF) shl 8)
            repeat(8) {
                crc = if ((crc and 0x8000) != 0) {
                    (crc shl 1) xor 0x1021
                } else {
                    crc shl 1
                }
                crc = crc and 0xFFFF
            }
        }
        return crc
    }

    fun encode(cue: Cue): ByteArray {
        val body = ByteArray(14)
        body[0] = 'I'.code.toByte()
        body[1] = 'H'.code.toByte()
        body[2] = 'A'.code.toByte()
        body[3] = 'P'.code.toByte()
        body[4] = VERSION.toByte()
        body[5] = (cue.effect and 0xFF).toByte()
        body[6] = (cue.intensity and 0xFF).toByte()
        body[7] = (cue.flags and 0xFF).toByte()
        putU16(body, 8, cue.durationMs)
        putU16(body, 10, cue.pattern)
        putU16(body, 12, cue.sequence)
        val crc = crc16(body, 0, 14)
        return body + byteArrayOf((crc and 0xFF).toByte(), ((crc shr 8) and 0xFF).toByte())
    }

    fun decode(data: ByteArray, length: Int = data.size): Cue? {
        if (length < PACKET_SIZE) return null
        if (data[0] != 'I'.code.toByte() || data[1] != 'H'.code.toByte() ||
            data[2] != 'A'.code.toByte() || data[3] != 'P'.code.toByte()
        ) {
            return null
        }
        if ((data[4].toInt() and 0xFF) != VERSION) return null
        val crc = u16(data, 14)
        if (crc != crc16(data, 0, 14)) return null
        return Cue(
            effect = data[5].toInt() and 0xFF,
            intensity = data[6].toInt() and 0xFF,
            flags = data[7].toInt() and 0xFF,
            durationMs = u16(data, 8),
            pattern = u16(data, 10),
            sequence = u16(data, 12),
        )
    }

    fun feed(buffer: ByteArray, data: ByteArray): Pair<ByteArray, List<Cue>> {
        var pending = if (buffer.isEmpty()) data else buffer + data
        val cues = ArrayList<Cue>(2)
        while (pending.size >= PACKET_SIZE) {
            val cue = decode(pending, PACKET_SIZE)
            if (cue == null) {
                pending = pending.copyOfRange(1, pending.size)
                continue
            }
            cues.add(cue)
            pending = pending.copyOfRange(PACKET_SIZE, pending.size)
        }
        return pending to cues
    }

    fun encodeDiscovery(type: Int, port: Int, caps: Int, name: String): ByteArray {
        val raw = name.encodeToByteArray().let { if (it.size > 32) it.copyOf(32) else it }
        val body = ByteArray(11 + raw.size)
        body[0] = 'I'.code.toByte()
        body[1] = 'H'.code.toByte()
        body[2] = 'P'.code.toByte()
        body[3] = 'D'.code.toByte()
        body[4] = VERSION.toByte()
        body[5] = (type and 0xFF).toByte()
        putU16(body, 6, port)
        putU16(body, 8, caps)
        body[10] = raw.size.toByte()
        raw.copyInto(body, 11)
        val crc = crc16(body, 0, body.size)
        return body + byteArrayOf((crc and 0xFF).toByte(), ((crc shr 8) and 0xFF).toByte())
    }

    fun decodeDiscovery(data: ByteArray): Pair<Int, Announce>? {
        if (data.size < 13) return null
        if (data[0] != 'I'.code.toByte() || data[1] != 'H'.code.toByte() ||
            data[2] != 'P'.code.toByte() || data[3] != 'D'.code.toByte()
        ) {
            return null
        }
        if ((data[4].toInt() and 0xFF) != VERSION) return null
        val nameLen = data[10].toInt() and 0xFF
        if (nameLen > 32 || data.size < 11 + nameLen + 2) return null
        val crcAt = 11 + nameLen
        val crc = u16(data, crcAt)
        if (crc != crc16(data, 0, crcAt)) return null
        val name = data.copyOfRange(11, crcAt).toString(Charsets.UTF_8)
        return (data[5].toInt() and 0xFF) to Announce(u16(data, 6), u16(data, 8), name)
    }

    private fun putU16(data: ByteArray, offset: Int, value: Int) {
        data[offset] = (value and 0xFF).toByte()
        data[offset + 1] = ((value shr 8) and 0xFF).toByte()
    }

    private fun u16(data: ByteArray, offset: Int): Int {
        return (data[offset].toInt() and 0xFF) or ((data[offset + 1].toInt() and 0xFF) shl 8)
    }
}

data class Cue(
    val effect: Int,
    val intensity: Int,
    val flags: Int,
    val durationMs: Int = 0,
    val pattern: Int = 0,
    val sequence: Int = 0,
)

data class Announce(val port: Int, val caps: Int, val name: String)

fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it.toInt() and 0xFF) }
