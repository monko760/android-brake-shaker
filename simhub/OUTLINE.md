# SimHub plugin outline

This is optional. The Python bridge talks to iRacing directly and does not need SimHub.

SimHub's own assemblies are not included here and are not MIT. Nothing in this folder is copied from SimHub. The sketch below is the shape of a plugin you would compile yourself against a SimHub install, then copy into SimHub's plugin folder.

The plugin would read SimHub's already-normalized game properties and send the same 16-byte packets as the Python bridge. `Protocol.cs` is a standalone encoder for that packet.

## What the plugin would do

1. On each `DataUpdate`, read the properties SimHub already publishes for the running sim, for example `ABSActive`, `Rpms`, `Gear`, `SpeedKmh`, `Throttle`, `Brake`, `AccelerationHeave`, `AccelerationSurge`, and `OrientationYawVelocity`.
2. Run the same decisions as `pc-bridge/abs_bridge/detector.py` (ABS on, gear changed, heave spike, rev limiter, and so on).
3. Send the cue:
   - USB cable: the PC has already run `adb forward tcp:47821 tcp:47821`. Open a TCP socket to `127.0.0.1:47821` with `NoDelay = true` and write the 16 bytes.
   - Wi-Fi or USB tethering: send one UDP datagram to the phone's IP on port 47821.

Keep a heartbeat about every 100 ms while a continuous effect is active, and send a stop packet (flag `0x02`) when it ends. That is what the phone expects.

## Sketch

```csharp
// Compile against SimHub's PluginManager / GameData types. This file is not
// part of a project here, on purpose: it would not build without SimHub.
public class AndroidBrakeShakerPlugin /* : IPlugin, IDataPlugin */ {
    UdpClient udp;
    TcpClient tcp;
    int gearWas;
    bool absWas;

    public void DataUpdate(/* PluginManager pluginManager, ref GameData data */) {
        // bool abs = data.NewData.ABSActive;
        // int gear = int.Parse(data.NewData.Gear);
        // double heave = data.NewData.AccelerationHeave; // G, including gravity
        // if (abs && !absWas) Send(Effect.Abs, 180, Flags.Continuous);
        // if (!abs && absWas) Send(Effect.Abs, 0, Flags.Stop);
        // if (gear != gearWas) Send(Effect.GearShift, 160, Flags.Oneshot);
        // absWas = abs;
        // gearWas = gear;
    }

    void Send(int effect, int intensity, int flags) {
        var packet = HapticProtocol.Encode(effect, intensity, flags, 0, 0);
        if (useUsb) {
            var stream = tcp.GetStream();
            stream.Write(packet, 0, packet.Length);
        } else {
            udp.Send(packet, packet.Length, phoneIp, 47821);
        }
    }
}
```

A SimHub property name that does not exist on your version should be skipped. The direct iRacing bridge remains the supported path.
