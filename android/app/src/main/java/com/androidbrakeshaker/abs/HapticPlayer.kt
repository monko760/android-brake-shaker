package com.androidbrakeshaker.abs

import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import kotlin.math.abs

/**
 * Plays cues on the vibration motor. Call [offer] from the socket thread;
 * [Vibrator.vibrate] does not need the main thread, which keeps the path short.
 */
class HapticPlayer(private val vibrator: Vibrator?) {
    @Volatile var strength: Float = 0.8f

    val hasAmplitudeControl: Boolean = vibrator?.hasAmplitudeControl() == true
    val hasPrimitives: Boolean = supportsAnyPrimitive()

    private val raw = IntArray(9)
    private val desired = IntArray(9)
    private val heardAt = LongArray(9)
    private var playing = -1
    private var playingAmp = -1
    private var oneshotUntil = 0L

    fun offer(cue: Cue, now: Long) {
        if (cue.effect == Protocol.Effect.STOP_ALL) {
            stopAll()
            return
        }
        if (cue.flags and Protocol.Flags.STOP != 0) {
            if (cue.effect in raw.indices) {
                raw[cue.effect] = 0
                desired[cue.effect] = 0
            }
            if (playing == cue.effect) {
                vibrator?.cancel()
                playing = -1
                playingAmp = -1
            }
            reconcile(now)
            return
        }
        val continuous = cue.flags and Protocol.Flags.CONTINUOUS != 0 &&
            cue.flags and Protocol.Flags.ONESHOT == 0
        if (continuous && cue.effect in raw.indices) {
            raw[cue.effect] = cue.intensity
            desired[cue.effect] = Haptics.scale(cue.intensity, strength)
            heardAt[cue.effect] = now
            if (now < oneshotUntil) return
            reconcile(now)
            return
        }
        val amplitude = Haptics.scale(cue.intensity, strength)
        if (amplitude == 0) return
        if (!playPrimitive(cue, amplitude)) {
            vibrate(Haptics.oneshot(cue, amplitude, hasAmplitudeControl))
        }
        playing = -1
        playingAmp = -1
        val hold = if (cue.durationMs > 0) cue.durationMs.toLong() else 80L
        oneshotUntil = now + hold
    }

    fun tick(now: Long) {
        var expired = false
        for (index in 1 until raw.size) {
            if (raw[index] > 0 && now - heardAt[index] > Haptics.TIMEOUT_MS) {
                raw[index] = 0
                desired[index] = 0
                expired = true
            }
        }
        if (now < oneshotUntil) return
        if (expired || playing >= 0) reconcile(now)
    }

    fun setStrength(value: Float, now: Long) {
        strength = value.coerceIn(0f, 1f)
        for (index in raw.indices) {
            desired[index] = Haptics.scale(raw[index], strength)
        }
        if (now >= oneshotUntil) reconcile(now)
    }

    fun stopAll() {
        for (index in raw.indices) {
            raw[index] = 0
            desired[index] = 0
        }
        playing = -1
        playingAmp = -1
        oneshotUntil = 0L
        vibrator?.cancel()
    }

    private fun reconcile(now: Long) {
        val fresh = BooleanArray(desired.size) { index ->
            desired[index] > 0 && now - heardAt[index] <= Haptics.TIMEOUT_MS
        }
        val best = Haptics.chooseContinuous(desired, fresh)
        if (best < 0) {
            if (playing >= 0) {
                vibrator?.cancel()
                playing = -1
                playingAmp = -1
            }
            return
        }
        val amplitude = desired[best]
        if (best == playing && abs(amplitude - playingAmp) < 8) return
        vibrate(Haptics.continuous(best, amplitude, hasAmplitudeControl))
        playing = best
        playingAmp = amplitude
    }

    private fun playPrimitive(cue: Cue, amplitude: Int): Boolean {
        if (vibrator == null || Build.VERSION.SDK_INT < 30) return false
        val primitive = when (cue.effect) {
            Protocol.Effect.GEAR_SHIFT -> VibrationEffect.Composition.PRIMITIVE_CLICK
            Protocol.Effect.IMPACT -> VibrationEffect.Composition.PRIMITIVE_THUD
            Protocol.Effect.SHIFT_LIGHT -> VibrationEffect.Composition.PRIMITIVE_TICK
            else -> return false
        }
        if (!primitivesSupported(primitive)) return false
        val scale = (amplitude / 255f).coerceIn(0.05f, 1f)
        val effect = VibrationEffect.startComposition().addPrimitive(primitive, scale).compose()
        vibrator.vibrate(effect)
        return true
    }

    private fun vibrate(wave: Wave) {
        val vibrator = vibrator ?: return
        if (wave.timings.isEmpty()) return
        val effect = VibrationEffect.createWaveform(wave.timings, wave.amplitudes, wave.repeat)
        vibrator.vibrate(effect)
    }

    private fun supportsAnyPrimitive(): Boolean {
        return primitivesSupported(
            VibrationEffect.Composition.PRIMITIVE_CLICK,
            VibrationEffect.Composition.PRIMITIVE_TICK,
        )
    }

    private fun primitivesSupported(vararg ids: Int): Boolean {
        if (vibrator == null || Build.VERSION.SDK_INT < 30 || ids.isEmpty()) return false
        val supported = vibrator.arePrimitivesSupported(*ids)
        return supported.isNotEmpty() && supported.all { it }
    }
}
