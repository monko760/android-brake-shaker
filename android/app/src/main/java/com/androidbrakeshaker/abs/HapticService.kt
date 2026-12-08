package com.androidbrakeshaker.abs

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothServerSocket
import android.bluetooth.BluetoothSocket
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.Binder
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.Process
import android.os.SystemClock
import android.os.Vibrator
import java.util.UUID
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

class HapticService : Service() {
    inner class LocalBinder : Binder() {
        fun service(): HapticService = this@HapticService
    }

    private val binder = LocalBinder()
    lateinit var player: HapticPlayer
        private set

    val packets = AtomicLong()
    @Volatile var lastAt: Long = 0L
    @Volatile var lastEffect: Int = -1
    @Volatile var lastRemote: String = ""
    @Volatile var lastVia: String = ""
    @Volatile var errorText: String = ""
    @Volatile var listening: Boolean = false
    @Volatile var btStatus: String = ""

    private var udpThread: Thread? = null
    private var tcpAcceptThread: Thread? = null
    private var tcpReadThread: Thread? = null
    private var discoveryThread: Thread? = null
    private var btThread: Thread? = null
    @Volatile private var btWanted = false
    @Volatile private var btLoopRunning = false
    @Volatile private var btServer: BluetoothServerSocket? = null
    @Volatile private var btClient: BluetoothSocket? = null
    private val currentClient = AtomicReference<Socket?>(null)
    @Volatile private var running = false

    private var wifiLock: WifiManager.WifiLock? = null
    private var multicastLock: WifiManager.MulticastLock? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var caps: Int = 0
    private val main = Handler(Looper.getMainLooper())
    private val notifyTick = object : Runnable {
        override fun run() {
            if (!running) return
            refreshNotification()
            main.postDelayed(this, 1000)
        }
    }

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        ensureStarted()
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        btWanted = false
        instance = null
        main.removeCallbacks(notifyTick)
        player.stopAll()
        currentClient.getAndSet(null)?.closeQuiet()
        closeBluetooth()
        udpThread?.join(400)
        tcpAcceptThread?.join(400)
        tcpReadThread?.join(400)
        discoveryThread?.join(400)
        btThread?.join(400)
        releaseLocks()
        super.onDestroy()
    }

    fun setStrength(percent: Int) {
        val clamped = percent.coerceIn(0, 100)
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putInt(KEY_STRENGTH, clamped).apply()
        if (::player.isInitialized) {
            player.setStrength(clamped / 100f, SystemClock.elapsedRealtime())
        }
    }

    fun setKeepAwake(enabled: Boolean) {
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean(KEY_AWAKE, enabled).apply()
        if (enabled) acquireWake() else releaseWake()
        caps = caps and Protocol.Caps.KEEP_AWAKE.inv()
        if (enabled) caps = caps or Protocol.Caps.KEEP_AWAKE
    }

    fun strengthPercent(): Int {
        return getSharedPreferences(PREFS, MODE_PRIVATE).getInt(KEY_STRENGTH, 80)
    }

    fun keepAwake(): Boolean {
        return getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean(KEY_AWAKE, true)
    }

    fun bluetoothEnabled(): Boolean {
        return getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean(KEY_BLUETOOTH, false)
    }

    fun setBluetoothEnabled(enabled: Boolean) {
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean(KEY_BLUETOOTH, enabled).apply()
        btWanted = enabled
        closeBluetooth()
        if (!enabled) {
            btStatus = "Bluetooth is off."
            return
        }
        if (!canUseBluetooth()) {
            btStatus = "Bluetooth: allow Nearby devices so the PC can connect."
        }
        startBluetooth()
    }

    fun preview(effect: Int) {
        if (!::player.isInitialized) return
        val duration = if (effect == Protocol.Effect.GEAR_SHIFT || effect == Protocol.Effect.SHIFT_LIGHT || effect == Protocol.Effect.IMPACT) {
            40
        } else {
            450
        }
        player.offer(
            Cue(effect, 220, Protocol.Flags.ONESHOT or Protocol.Flags.TEST, duration, 0, 0),
            SystemClock.elapsedRealtime(),
        )
    }

    private fun ensureStarted() {
        if (running) {
            refreshNotification()
            return
        }
        val vibrator = if (Build.VERSION.SDK_INT >= 31) {
            val manager = getSystemService(VIBRATOR_MANAGER_SERVICE) as android.os.VibratorManager
            manager.defaultVibrator
        } else {
            @Suppress("DEPRECATION")
            getSystemService(VIBRATOR_SERVICE) as Vibrator
        }
        player = HapticPlayer(vibrator)
        player.strength = strengthPercent() / 100f
        caps = 0
        if (player.hasAmplitudeControl) caps = caps or Protocol.Caps.AMPLITUDE
        if (player.hasPrimitives) caps = caps or Protocol.Caps.PRIMITIVES
        if (keepAwake()) caps = caps or Protocol.Caps.KEEP_AWAKE
        createChannel()
        val notification = buildNotification("Waiting for the PC")
        if (Build.VERSION.SDK_INT >= 34) {
            val types = ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE or
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
            startForeground(NOTIFICATION_ID, notification, types)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
        acquireRadioLocks()
        if (keepAwake()) acquireWake()
        running = true
        instance = this
        btWanted = bluetoothEnabled()
        main.post(notifyTick)
        startUdp()
        startTcp()
        startDiscovery()
        if (btWanted) startBluetooth()
    }

    private fun startUdp() {
        udpThread = Thread({
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
            var socket: DatagramSocket? = null
            try {
                socket = DatagramSocket(null)
                socket.reuseAddress = true
                socket.broadcast = true
                socket.soTimeout = 200
                try {
                    socket.trafficClass = 0x10
                } catch (_: Exception) {
                }
                socket.bind(InetSocketAddress(Protocol.CUE_PORT))
                listening = true
                val buffer = ByteArray(64)
                val packet = DatagramPacket(buffer, buffer.size)
                while (running) {
                    try {
                        packet.length = buffer.size
                        socket.receive(packet)
                    } catch (_: SocketTimeoutException) {
                        player.tick(SystemClock.elapsedRealtime())
                        continue
                    }
                    val cue = Protocol.decode(buffer, packet.length) ?: continue
                    val remote = packet.address?.hostAddress ?: ""
                    deliver(cue, remote, classifyLink(remote, viaTcp = false, usbPrefixes()))
                }
            } catch (exc: Exception) {
                errorText = "UDP ${Protocol.CUE_PORT} failed: ${exc.message}"
            } finally {
                socket?.closeQuiet()
            }
        }, "haptic-udp")
        udpThread?.start()
    }

    private fun startTcp() {
        tcpReadThread = Thread({
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
            val scratch = ByteArray(256)
            var pending = ByteArray(0)
            var active: Socket? = null
            while (running) {
                val socket = currentClient.get()
                if (socket == null) {
                    player.tick(SystemClock.elapsedRealtime())
                    sleepQuiet(20)
                    continue
                }
                if (socket !== active) {
                    pending = ByteArray(0)
                    active = socket
                }
                try {
                    val count = socket.getInputStream().read(scratch)
                    if (count < 0) {
                        currentClient.compareAndSet(socket, null)
                        active = null
                        continue
                    }
                    if (count == 0) continue
                    val fed = Protocol.feed(pending, scratch.copyOf(count))
                    pending = fed.first
                    val remote = socket.inetAddress?.hostAddress ?: "usb"
                    for (cue in fed.second) {
                        deliver(cue, remote, "USB cable")
                    }
                } catch (_: SocketTimeoutException) {
                    player.tick(SystemClock.elapsedRealtime())
                } catch (_: Exception) {
                    currentClient.compareAndSet(socket, null)
                    active = null
                }
            }
        }, "haptic-tcp-read")
        tcpReadThread?.start()

        tcpAcceptThread = Thread({
            var server: ServerSocket? = null
            try {
                server = ServerSocket()
                server.reuseAddress = true
                server.bind(InetSocketAddress(Protocol.CUE_PORT))
                while (running) {
                    val client = server.accept()
                    client.tcpNoDelay = true
                    client.keepAlive = true
                    client.soTimeout = Haptics.TIMEOUT_MS.toInt()
                    val previous = currentClient.getAndSet(client)
                    previous?.closeQuiet()
                }
            } catch (exc: Exception) {
                if (running) errorText = "TCP ${Protocol.CUE_PORT} failed: ${exc.message}"
            } finally {
                server?.close()
            }
        }, "haptic-tcp-accept")
        tcpAcceptThread?.start()
    }

    private fun startDiscovery() {
        discoveryThread = Thread({
            var socket: DatagramSocket? = null
            try {
                socket = DatagramSocket(null)
                socket.reuseAddress = true
                socket.broadcast = true
                socket.soTimeout = 500
                socket.bind(InetSocketAddress(Protocol.DISCOVERY_PORT))
                val buffer = ByteArray(128)
                val packet = DatagramPacket(buffer, buffer.size)
                var lastAnnounce = 0L
                while (running) {
                    val now = SystemClock.elapsedRealtime()
                    if (now - lastAnnounce > 2000) {
                        broadcastAnnounce()
                        lastAnnounce = now
                    }
                    try {
                        packet.length = buffer.size
                        socket.receive(packet)
                    } catch (_: SocketTimeoutException) {
                        continue
                    }
                    val decoded = Protocol.decodeDiscovery(buffer.copyOf(packet.length)) ?: continue
                    if (decoded.first != Protocol.Disc.SEEK) continue
                    val reply = announcePacket()
                    val back = DatagramPacket(reply, reply.size, packet.address, packet.port)
                    try {
                        socket.send(back)
                    } catch (_: Exception) {
                    }
                }
            } catch (exc: Exception) {
                if (running && errorText.isEmpty()) {
                    errorText = "Discovery failed: ${exc.message}"
                }
            } finally {
                socket?.closeQuiet()
            }
        }, "haptic-discovery")
        discoveryThread?.start()
    }

    private fun deliver(cue: Cue, remote: String, via: String) {
        val now = SystemClock.elapsedRealtime()
        player.offer(cue, now)
        lastEffect = cue.effect
        lastRemote = remote
        lastVia = via
        lastAt = now
        packets.incrementAndGet()
    }

    private fun startBluetooth() {
        synchronized(this) {
            if (btLoopRunning || !btWanted) return
            btLoopRunning = true
            btThread = Thread({
                try {
                    bluetoothLoop()
                } finally {
                    synchronized(this@HapticService) { btLoopRunning = false }
                    if (running && btWanted) startBluetooth()
                }
            }, "haptic-bt")
            btThread?.start()
        }
    }

    private fun bluetoothLoop() {
        while (running && btWanted) {
            var server: BluetoothServerSocket? = null
            var client: BluetoothSocket? = null
            try {
                if (!canUseBluetooth()) {
                    btStatus = "Bluetooth: allow Nearby devices so the PC can connect."
                    sleepQuiet(1000)
                    continue
                }
                val adapter = bluetoothAdapter()
                if (adapter == null) {
                    btStatus = "This phone has no Bluetooth radio. USB and Wi-Fi still work."
                    sleepQuiet(1500)
                    continue
                }
                if (!adapter.isEnabled) {
                    btStatus = "Bluetooth is switched off. Turn it on, then pair this phone with the PC."
                    sleepQuiet(1000)
                    continue
                }
                val phoneName = try {
                    adapter.name?.takeIf { it.isNotBlank() } ?: "this phone"
                } catch (_: SecurityException) {
                    "this phone"
                }
                btStatus = "Bluetooth: waiting for the PC. Pair \"$phoneName\" in Windows Bluetooth settings, then pick it in Android Brake Shaker."
                server = openBluetoothServer(adapter)
                btServer = server
                client = server.accept()
                btClient = client
                try {
                    server.close()
                } catch (_: Exception) {
                }
                btServer = null
                val remote = try {
                    client.remoteDevice?.address ?: "PC"
                } catch (_: SecurityException) {
                    "PC"
                }
                btStatus = "Bluetooth: connected to $remote."
                readBluetooth(client, remote)
                if (running && btWanted) {
                    btStatus = "Bluetooth: link dropped. Waiting for the PC to reconnect."
                }
            } catch (exc: Exception) {
                if (running && btWanted) {
                    val reason = exc.message?.takeIf { it.isNotBlank() } ?: "could not listen"
                    btStatus = "Bluetooth: $reason. Retrying."
                    sleepQuiet(800)
                }
            } finally {
                try {
                    client?.close()
                } catch (_: Exception) {
                }
                try {
                    server?.close()
                } catch (_: Exception) {
                }
                if (btClient === client) btClient = null
                if (btServer === server) btServer = null
            }
        }
        if (!btWanted) btStatus = "Bluetooth is off."
    }

    private fun readBluetooth(client: BluetoothSocket, remote: String) {
        val scratch = ByteArray(256)
        var pending = ByteArray(0)
        val input = client.inputStream
        while (running && btWanted) {
            val count = try {
                input.read(scratch)
            } catch (_: Exception) {
                -1
            }
            if (count < 0) return
            if (count == 0) continue
            val fed = Protocol.feed(pending, scratch.copyOf(count))
            pending = fed.first
            for (cue in fed.second) {
                deliver(cue, remote, "Bluetooth")
            }
        }
    }

    private fun openBluetoothServer(adapter: BluetoothAdapter): BluetoothServerSocket {
        try {
            val channelType = Int::class.javaPrimitiveType ?: error("int")
            val method = adapter.javaClass.getMethod("listenUsingRfcommOn", channelType)
            return method.invoke(adapter, RFCOMM_CHANNEL) as BluetoothServerSocket
        } catch (_: Exception) {
            val uuid = UUID.fromString(SPP_UUID)
            return adapter.listenUsingRfcommWithServiceRecord(BT_SERVICE_NAME, uuid)
        }
    }

    private fun bluetoothAdapter(): BluetoothAdapter? {
        val manager = getSystemService(BluetoothManager::class.java) ?: return null
        return manager.adapter
    }

    private fun canUseBluetooth(): Boolean {
        if (Build.VERSION.SDK_INT < 31) return true
        return checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED
    }

    private fun closeBluetooth() {
        try {
            btServer?.close()
        } catch (_: Exception) {
        }
        try {
            btClient?.close()
        } catch (_: Exception) {
        }
        btServer = null
        btClient = null
    }

    private fun announcePacket(): ByteArray {
        val name = Build.MODEL?.take(32) ?: "phone"
        return Protocol.encodeDiscovery(Protocol.Disc.ANNOUNCE, Protocol.CUE_PORT, caps, name)
    }

    private fun broadcastAnnounce() {
        val payload = announcePacket()
        val networks = ArrayList<Network?>()
        networks.add(null)
        val manager = getSystemService(ConnectivityManager::class.java)
        if (manager != null) {
            @Suppress("DEPRECATION")
            val current = manager.allNetworks
            for (network in current) {
                val capabilities = manager.getNetworkCapabilities(network) ?: continue
                val usb = Build.VERSION.SDK_INT >= 31 &&
                    capabilities.hasTransport(NetworkCapabilities.TRANSPORT_USB)
                val wifi = capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                val ethernet = capabilities.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
                if (usb || wifi || ethernet) networks.add(network)
            }
        }
        for (network in networks) {
            var socket: DatagramSocket? = null
            try {
                socket = DatagramSocket()
                socket.broadcast = true
                if (network != null) network.bindSocket(socket)
                val packet = DatagramPacket(
                    payload,
                    payload.size,
                    InetAddress.getByName("255.255.255.255"),
                    Protocol.DISCOVERY_PORT,
                )
                socket.send(packet)
            } catch (_: Exception) {
            } finally {
                socket?.closeQuiet()
            }
        }
    }

    private fun acquireRadioLocks() {
        val wifi = applicationContext.getSystemService(WifiManager::class.java) ?: return
        try {
            val mode = if (Build.VERSION.SDK_INT >= 29) {
                WifiManager.WIFI_MODE_FULL_LOW_LATENCY
            } else {
                @Suppress("DEPRECATION")
                WifiManager.WIFI_MODE_FULL_HIGH_PERF
            }
            wifiLock = wifi.createWifiLock(mode, "android-brake-shaker").also {
                it.setReferenceCounted(false)
                it.acquire()
            }
            multicastLock = wifi.createMulticastLock("android-brake-shaker").also {
                it.setReferenceCounted(false)
                it.acquire()
            }
        } catch (_: RuntimeException) {
        }
    }

    private fun acquireWake() {
        if (wakeLock?.isHeld == true) return
        val power = getSystemService(PowerManager::class.java) ?: return
        wakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "android-brake-shaker:link").also {
            it.setReferenceCounted(false)
            it.acquire()
        }
    }

    private fun releaseWake() {
        try {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        } catch (_: RuntimeException) {
        }
        wakeLock = null
    }

    private fun releaseLocks() {
        releaseWake()
        try {
            if (wifiLock?.isHeld == true) wifiLock?.release()
        } catch (_: RuntimeException) {
        }
        try {
            if (multicastLock?.isHeld == true) multicastLock?.release()
        } catch (_: RuntimeException) {
        }
        wifiLock = null
        multicastLock = null
    }

    private fun createChannel() {
        val manager = getSystemService(NotificationManager::class.java) ?: return
        val channel = NotificationChannel(CHANNEL, getString(R.string.notification_channel), NotificationManager.IMPORTANCE_LOW)
        channel.description = getString(R.string.notification_channel_desc)
        manager.createNotificationChannel(channel)
    }

    private fun refreshNotification() {
        val manager = getSystemService(NotificationManager::class.java) ?: return
        val age = if (lastAt == 0L) -1 else SystemClock.elapsedRealtime() - lastAt
        val text = when {
            errorText.isNotEmpty() && lastAt == 0L -> errorText
            age in 0..1000 -> "${lastVia.ifEmpty { "Live" }} · ${Protocol.effectName(lastEffect)}"
            btStatus.isNotEmpty() -> btStatus
            else -> "Waiting for the PC"
        }
        manager.notify(NOTIFICATION_ID, buildNotification(text))
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val stop = PendingIntent.getService(
            this,
            1,
            Intent(this, HapticService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_haptic)
            .setContentTitle(getString(R.string.notification_title))
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build())
            .build()
    }

    companion object {
        const val ACTION_STOP = "com.androidbrakeshaker.abs.STOP"
        const val CHANNEL = "haptic-link"
        const val NOTIFICATION_ID = 1
        const val PREFS = "haptics"
        const val KEY_STRENGTH = "strength"
        const val KEY_AWAKE = "keep_awake"
        const val KEY_BLUETOOTH = "bluetooth"
        const val SPP_UUID = "00001101-0000-1000-8000-00805F9B34FB"
        const val RFCOMM_CHANNEL = 1
        const val BT_SERVICE_NAME = "Android Brake Shaker"

        @Volatile
        var instance: HapticService? = null

        fun usbPrefixes(): List<String> {
            val prefixes = ArrayList<String>()
            val interfaces = NetworkInterface.getNetworkInterfaces() ?: return prefixes
            for (iface in interfaces) {
                if (!iface.isUp) continue
                if (interfaceKind(iface.name) != "usb") continue
                for (address in iface.inetAddresses) {
                    if (address is Inet4Address && !address.isLoopbackAddress) {
                        val host = address.hostAddress ?: continue
                        val dot = host.lastIndexOf('.')
                        if (dot > 0) prefixes.add(host.substring(0, dot + 1))
                    }
                }
            }
            return prefixes
        }

        fun addressLines(): List<String> {
            val lines = ArrayList<String>()
            val interfaces = NetworkInterface.getNetworkInterfaces() ?: return lines
            for (iface in interfaces) {
                if (!iface.isUp || iface.isLoopback) continue
                for (address in iface.inetAddresses) {
                    if (address is Inet4Address && !address.isLoopbackAddress) {
                        val kind = when (interfaceKind(iface.name)) {
                            "usb" -> "USB network"
                            "wifi" -> "Wi-Fi"
                            else -> iface.name
                        }
                        lines.add("$kind: ${address.hostAddress}")
                    }
                }
            }
            return lines
        }
    }
}

private fun DatagramSocket.closeQuiet() {
    try {
        close()
    } catch (_: Exception) {
    }
}

private fun Socket.closeQuiet() {
    try {
        close()
    } catch (_: Exception) {
    }
}

private fun sleepQuiet(ms: Long) {
    try {
        Thread.sleep(ms)
    } catch (_: InterruptedException) {
    }
}
