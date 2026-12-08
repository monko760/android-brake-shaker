package com.androidbrakeshaker.abs

import android.Manifest
import android.bluetooth.BluetoothAdapter
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.switchmaterial.SwitchMaterial

class MainActivity : AppCompatActivity() {
    private var service: HapticService? = null
    private var bound = false
    private var polling = false
    private var offeredStart = false
    private var suppressSwitch = false
    private val handler = android.os.Handler(android.os.Looper.getMainLooper())
    private val poll = object : Runnable {
        override fun run() {
            if (!polling) return
            render()
            handler.postDelayed(this, 200)
        }
    }

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
            service = (binder as HapticService.LocalBinder).service()
            bound = true
            syncControls()
            render()
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            service = null
            bound = false
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        if (Build.VERSION.SDK_INT >= 33) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
        val strength = findViewById<SeekBar>(R.id.strengthBar)
        strength.max = 100
        strength.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(bar: SeekBar?, progress: Int, fromUser: Boolean) {
                findViewById<TextView>(R.id.strengthLabel).text = "Strength $progress%"
                if (fromUser) service?.setStrength(progress)
            }

            override fun onStartTrackingTouch(bar: SeekBar?) = Unit
            override fun onStopTrackingTouch(bar: SeekBar?) = Unit
        })
        findViewById<SwitchMaterial>(R.id.keepAwake).setOnCheckedChangeListener { _, checked ->
            service?.setKeepAwake(checked)
        }
        findViewById<SwitchMaterial>(R.id.bluetoothSwitch).setOnCheckedChangeListener { _, checked ->
            if (suppressSwitch) return@setOnCheckedChangeListener
            setBluetoothPref(checked)
            if (checked) {
                enableBluetooth()
            } else {
                service?.setBluetoothEnabled(false)
            }
        }
        findViewById<Button>(R.id.pairButton).setOnClickListener { makeDiscoverable() }
        findViewById<Button>(R.id.startButton).setOnClickListener { toggleService() }
        findViewById<Button>(R.id.batteryButton).setOnClickListener { askBattery() }
        findViewById<Button>(R.id.testAllButton).setOnClickListener { testAll() }
        buildEffectButtons()
        val prefs = getSharedPreferences(HapticService.PREFS, MODE_PRIVATE)
        strength.progress = prefs.getInt(HapticService.KEY_STRENGTH, 80)
        findViewById<SwitchMaterial>(R.id.keepAwake).isChecked = prefs.getBoolean(HapticService.KEY_AWAKE, true)
        suppressSwitch = true
        findViewById<SwitchMaterial>(R.id.bluetoothSwitch).isChecked = prefs.getBoolean(HapticService.KEY_BLUETOOTH, false)
        suppressSwitch = false
        findViewById<TextView>(R.id.strengthLabel).text = "Strength ${strength.progress}%"
    }

    override fun onStart() {
        super.onStart()
        polling = true
        handler.post(poll)
        val intent = Intent(this, HapticService::class.java)
        if (!offeredStart && HapticService.instance == null) {
            offeredStart = true
            startForegroundService(intent)
        }
        if (!bound) {
            bindService(intent, connection, Context.BIND_AUTO_CREATE)
        }
        if (bluetoothPref()) enableBluetooth()
        render()
    }

    override fun onStop() {
        polling = false
        handler.removeCallbacks(poll)
        if (bound) {
            unbindService(connection)
            bound = false
            service = null
        }
        super.onStop()
    }

    private fun toggleService() {
        if (HapticService.instance != null) {
            startService(Intent(this, HapticService::class.java).setAction(HapticService.ACTION_STOP))
            if (bound) {
                unbindService(connection)
                bound = false
                service = null
            }
            render()
            return
        }
        startAndBind()
    }

    private fun startAndBind() {
        val intent = Intent(this, HapticService::class.java)
        startForegroundService(intent)
        if (!bound) {
            bindService(intent, connection, Context.BIND_AUTO_CREATE)
        }
    }

    private fun testAll() {
        startAndBind()
        val effects = intArrayOf(
            Protocol.Effect.SHIFT_LIGHT,
            Protocol.Effect.GEAR_SHIFT,
            Protocol.Effect.KERB,
            Protocol.Effect.ABS,
            Protocol.Effect.WHEEL_LOCK,
            Protocol.Effect.WHEELSPIN,
            Protocol.Effect.IMPACT,
            Protocol.Effect.REV_LIMITER,
        )
        effects.forEachIndexed { index, effect ->
            handler.postDelayed({ service?.preview(effect) }, index * 700L + 400L)
        }
    }

    private fun buildEffectButtons() {
        val container = findViewById<LinearLayout>(R.id.effectContainer)
        val effects = listOf(
            Protocol.Effect.ABS to "ABS",
            Protocol.Effect.KERB to "Kerb",
            Protocol.Effect.GEAR_SHIFT to "Gear",
            Protocol.Effect.REV_LIMITER to "Rev limiter",
            Protocol.Effect.SHIFT_LIGHT to "Shift light",
            Protocol.Effect.WHEEL_LOCK to "Wheel lock",
            Protocol.Effect.WHEELSPIN to "Wheelspin",
            Protocol.Effect.IMPACT to "Impact",
        )
        effects.forEach { (effect, label) ->
            val button = Button(this)
            button.text = "Test $label"
            button.setOnClickListener {
                startAndBind()
                handler.postDelayed({ service?.preview(effect) }, 150)
            }
            container.addView(button)
        }
    }

    private fun askBattery() {
        val power = getSystemService(PowerManager::class.java)
        if (power.isIgnoringBatteryOptimizations(packageName)) return
        val intent = Intent(
            Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
            Uri.parse("package:$packageName"),
        )
        startActivity(intent)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_BLUETOOTH && grantResults.all { it == PackageManager.PERMISSION_GRANTED }) {
            service?.setBluetoothEnabled(true)
        } else if (requestCode == REQUEST_BLUETOOTH) {
            setBluetoothPref(false)
            suppressSwitch = true
            findViewById<SwitchMaterial>(R.id.bluetoothSwitch).isChecked = false
            suppressSwitch = false
            service?.setBluetoothEnabled(false)
        }
    }

    private fun bluetoothPref(): Boolean {
        return getSharedPreferences(HapticService.PREFS, MODE_PRIVATE).getBoolean(HapticService.KEY_BLUETOOTH, false)
    }

    private fun setBluetoothPref(enabled: Boolean) {
        getSharedPreferences(HapticService.PREFS, MODE_PRIVATE)
            .edit()
            .putBoolean(HapticService.KEY_BLUETOOTH, enabled)
            .apply()
    }

    private fun enableBluetooth() {
        setBluetoothPref(true)
        val missing = bluetoothPermissions().filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.toTypedArray(), REQUEST_BLUETOOTH)
            return
        }
        service?.setBluetoothEnabled(true)
    }

    private fun bluetoothPermissions(): List<String> {
        if (Build.VERSION.SDK_INT < 31) return emptyList()
        return listOf(Manifest.permission.BLUETOOTH_CONNECT, Manifest.permission.BLUETOOTH_ADVERTISE)
    }

    private fun makeDiscoverable() {
        val missing = bluetoothPermissions().filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.toTypedArray(), REQUEST_BLUETOOTH)
            return
        }
        val intent = Intent(BluetoothAdapter.ACTION_REQUEST_DISCOVERABLE)
        intent.putExtra(BluetoothAdapter.EXTRA_DISCOVERABLE_DURATION, 120)
        try {
            startActivity(intent)
        } catch (_: Exception) {
            findViewById<TextView>(R.id.btStatus).text = "Turn Bluetooth on, then tap Make discoverable again."
        }
    }

    private fun syncControls() {
        val current = service ?: return
        val bar = findViewById<SeekBar>(R.id.strengthBar)
        bar.progress = current.strengthPercent()
        findViewById<TextView>(R.id.strengthLabel).text = "Strength ${bar.progress}%"
        findViewById<SwitchMaterial>(R.id.keepAwake).isChecked = current.keepAwake()
        suppressSwitch = true
        findViewById<SwitchMaterial>(R.id.bluetoothSwitch).isChecked = current.bluetoothEnabled()
        suppressSwitch = false
    }

    private fun render() {
        val running = HapticService.instance != null
        findViewById<Button>(R.id.startButton).text = if (running) "Stop" else "Start"
        val lines = HapticService.addressLines()
        val ipText = if (lines.isEmpty()) {
            "No network address yet. Plug in USB or join Wi-Fi."
        } else {
            lines.joinToString("\n")
        }
        findViewById<TextView>(R.id.ipText).text = ipText
        val haptic = service?.player
        val caps = if (haptic == null) {
            "Start the listener to see what this phone's motor can do."
        } else {
            val amplitude = if (haptic.hasAmplitudeControl) "yes" else "no (on/off only)"
            val primitives = if (haptic.hasPrimitives) "yes" else "no"
            "Amplitude control: $amplitude\nVibration primitives: $primitives"
        }
        findViewById<TextView>(R.id.capsText).text = caps
        val current = service
        val status = when {
            current == null -> "Stopped. Press Start, then leave this app open or let it sit behind the notification. The screen can be off."
            current.errorText.isNotEmpty() && current.lastAt == 0L -> current.errorText
            current.lastAt == 0L -> "Listening on UDP ${Protocol.CUE_PORT} and TCP ${Protocol.CUE_PORT}.\nWaiting for the PC."
            else -> {
                val age = (SystemClock.elapsedRealtime() - current.lastAt) / 100f / 10f
                val fresh = SystemClock.elapsedRealtime() - current.lastAt < 1000
                val link = if (fresh) current.lastVia else "${current.lastVia} (idle)"
                "Live · $link\nLast cue: ${Protocol.effectName(current.lastEffect)}  from ${current.lastRemote}\nPackets: ${current.packets.get()}   age ${"%.1f".format(age)}s"
            }
        }
        val bt = when {
            current == null -> "Bluetooth is off until you start the app and turn the switch on."
            current.btStatus.isNotEmpty() -> current.btStatus
            else -> "Bluetooth is off. Turn the switch on to pair without Wi-Fi or ADB."
        }
        findViewById<TextView>(R.id.btStatus).text = bt
        findViewById<TextView>(R.id.statusText).text = status
        findViewById<View>(R.id.liveDot).setBackgroundColor(
            if (current != null && SystemClock.elapsedRealtime() - current.lastAt < 1000) 0xFFE10600.toInt() else 0xFF8B939E.toInt(),
        )
    }

    companion object {
        private const val REQUEST_BLUETOOTH = 2
    }
}
