package com.androidbrakeshaker.abs

/** Waveform description. The player turns this into a VibrationEffect. */
class Wave(val timings: LongArray, val amplitudes: IntArray, val repeat: Int)

object Haptics {
    const val TIMEOUT_MS = 250L

    private val PRIORITY = intArrayOf(
        0, // stop
        40, // abs
        80, // kerb
        90, // gear
        70, // rev limiter
        30, // shift light
        60, // wheel lock
        50, // wheelspin
        100, // impact
    )

    fun scale(intensity: Int, strength: Float): Int {
        if (intensity <= 0 || strength <= 0f) return 0
        return (intensity * strength).toInt().coerceIn(1, 255)
    }

    fun chooseContinuous(desired: IntArray, fresh: BooleanArray): Int {
        var best = -1
        var bestPriority = -1
        val limit = minOf(desired.size, fresh.size, PRIORITY.size)
        for (index in 1 until limit) {
            if (desired[index] > 0 && fresh[index] && PRIORITY[index] > bestPriority) {
                best = index
                bestPriority = PRIORITY[index]
            }
        }
        return best
    }

    fun continuous(effect: Int, amplitude: Int, hasAmplitudeControl: Boolean): Wave {
        val (on, off) = when (effect) {
            Protocol.Effect.KERB -> 10L to 8L
            Protocol.Effect.REV_LIMITER -> 8L to 6L
            Protocol.Effect.WHEEL_LOCK -> 22L to 28L
            Protocol.Effect.WHEELSPIN -> 12L to 10L
            else -> 16L to 14L
        }
        return loop(on, off, amplitude, hasAmplitudeControl)
    }

    fun oneshot(cue: Cue, amplitude: Int, hasAmplitudeControl: Boolean): Wave {
        val duration = cue.durationMs
        return when (cue.effect) {
            Protocol.Effect.GEAR_SHIFT -> pulse(if (duration > 0) duration.toLong() else 22L, amplitude, hasAmplitudeControl)
            Protocol.Effect.SHIFT_LIGHT -> pulse(if (duration > 0) duration.toLong() else 28L, amplitude, hasAmplitudeControl)
            Protocol.Effect.IMPACT -> pattern(
                longArrayOf(36, 22, 28),
                amplitude,
                hasAmplitudeControl,
            )
            Protocol.Effect.KERB -> pattern(
                longArrayOf(18, 12, 26, 14, 16),
                amplitude,
                hasAmplitudeControl,
            )
            else -> {
                val (on, off) = when (cue.effect) {
                    Protocol.Effect.REV_LIMITER -> 8L to 6L
                    Protocol.Effect.WHEEL_LOCK -> 22L to 28L
                    Protocol.Effect.WHEELSPIN -> 12L to 10L
                    else -> 16L to 14L
                }
                finite(on, off, amplitude, if (duration > 0) duration else 400, hasAmplitudeControl)
            }
        }
    }

    private fun loop(on: Long, off: Long, amplitude: Int, hasAmplitudeControl: Boolean): Wave {
        val (onMs, offMs, amp) = pair(on, off, amplitude, hasAmplitudeControl)
        return Wave(longArrayOf(onMs, offMs), intArrayOf(amp, 0), 0)
    }

    private fun finite(on: Long, off: Long, amplitude: Int, durationMs: Int, hasAmplitudeControl: Boolean): Wave {
        val (onMs, offMs, amp) = pair(on, off, amplitude, hasAmplitudeControl)
        val cycles = (durationMs / (onMs + offMs)).toInt().coerceIn(2, 24)
        val timings = LongArray(cycles * 2)
        val amplitudes = IntArray(cycles * 2)
        for (index in 0 until cycles) {
            timings[index * 2] = onMs
            timings[index * 2 + 1] = offMs
            amplitudes[index * 2] = amp
            amplitudes[index * 2 + 1] = 0
        }
        return Wave(timings, amplitudes, -1)
    }

    private fun pulse(length: Long, amplitude: Int, hasAmplitudeControl: Boolean): Wave {
        val width = if (hasAmplitudeControl) length.coerceIn(8, 80) else (length * amplitude / 255).coerceIn(8, length)
        val amp = if (hasAmplitudeControl) amplitude.coerceIn(1, 255) else 255
        return Wave(longArrayOf(width), intArrayOf(amp), -1)
    }

    private fun pattern(onOff: LongArray, amplitude: Int, hasAmplitudeControl: Boolean): Wave {
        val timings = LongArray(onOff.size)
        val amplitudes = IntArray(onOff.size)
        for (index in onOff.indices) {
            val on = index % 2 == 0
            if (on) {
                timings[index] = if (hasAmplitudeControl) onOff[index] else (onOff[index] * amplitude / 255).coerceAtLeast(8)
                amplitudes[index] = if (hasAmplitudeControl) amplitude.coerceIn(1, 255) else 255
            } else {
                timings[index] = onOff[index].coerceAtLeast(1)
                amplitudes[index] = 0
            }
        }
        return Wave(timings, amplitudes, -1)
    }

    private fun pair(on: Long, off: Long, amplitude: Int, hasAmplitudeControl: Boolean): Triple<Long, Long, Int> {
        if (hasAmplitudeControl) {
            return Triple(on, off, amplitude.coerceIn(1, 255))
        }
        val period = (on + off).coerceAtLeast(2)
        val onMs = (period * amplitude / 255).coerceIn(1, period - 1)
        return Triple(onMs, period - onMs, 255)
    }
}

/** USB cable is any TCP cue. USB tether is UDP from the phone's USB-network subnet. */
fun classifyLink(remoteIp: String, viaTcp: Boolean, usbPrefixes: List<String>): String {
    if (viaTcp) return "USB cable"
    if (usbPrefixes.any { remoteIp.startsWith(it) }) return "USB tether"
    return "Wi-Fi"
}

fun interfaceKind(name: String): String {
    val lower = name.lowercase()
    return when {
        "rndis" in lower || "ncm" in lower || "usb" in lower -> "usb"
        "wlan" in lower || "wifi" in lower -> "wifi"
        else -> "other"
    }
}
