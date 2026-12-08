# Cue protocol v1

Both the PC bridge and the Android app speak this protocol. It is original to this project.

A cue is a fixed **16-byte** little-endian packet. One UDP datagram carries one packet. A TCP stream (used for USB-over-ADB) carries the same packets back to back with no extra header. Readers that get a partial TCP chunk buffer until 16 bytes are available. If those 16 bytes fail the CRC, drop one byte and resync.

## Cue packet

| Offset | Size | Field |
| --- | --- | --- |
| 0 | 4 | Magic `IHAP` (`49 48 41 50`) |
| 4 | 1 | Version `1` |
| 5 | 1 | Effect id |
| 6 | 1 | Intensity 0–255 |
| 7 | 1 | Flags |
| 8 | 2 | Duration hint, milliseconds |
| 10 | 2 | Pattern id |
| 12 | 2 | Sequence number |
| 14 | 2 | CRC-16/CCITT-FALSE of the first 14 bytes |

CRC-16/CCITT-FALSE: polynomial `0x1021`, initial value `0xFFFF`, no reflection, no final xor.

### Effect ids

| Id | Name |
| --- | --- |
| 0 | Stop all |
| 1 | ABS |
| 2 | Kerb / rumble |
| 3 | Gear shift |
| 4 | Rev limiter |
| 5 | Shift light |
| 6 | Wheel lock |
| 7 | Wheelspin |
| 8 | Impact |

### Flags

| Bit | Meaning |
| --- | --- |
| `0x01` | Continuous. Keep vibrating until a stop packet or ~250 ms with no refresh. |
| `0x02` | Stop this effect. |
| `0x04` | One-shot. Play the pattern once. |
| `0x08` | Test. The cue was sent from a test button, not live telemetry. |

If neither continuous nor one-shot is set, the phone treats the cue as a one-shot. Stop wins over continuous.

The PC refreshes each continuous effect about every 100 ms so a lost packet does not leave the motor running.

### Pattern ids

| Id | Name |
| --- | --- |
| 0 | Default for the effect |
| 1 | Click |
| 2 | Buzz |
| 3 | Rumble |
| 4 | Thud |
| 5 | Tick |
| 6 | Pulse |

The phone owns the actual waveform. The pattern id is a hint. Duration is a hint for one-shots; `0` means "use the built-in length".

## Discovery packet (UDP only)

Discovery is not used for the USB-cable (ADB) link. The phone and the PC still use it for Wi-Fi and for USB tethering.

| Offset | Size | Field |
| --- | --- | --- |
| 0 | 4 | Magic `IHPD` |
| 4 | 1 | Version `1` |
| 5 | 1 | Type: `1` announce, `2` seek |
| 6 | 2 | Cue port on the phone |
| 8 | 2 | Capability bits |
| 10 | 1 | Name length N (0–32) |
| 11 | N | UTF-8 device name |
| 11+N | 2 | CRC-16 of the preceding bytes |

Capability bits: `0x01` amplitude control, `0x02` vibration composition primitives, `0x04` keep-awake is on.

Ports: discovery **UDP 47820**, cues **UDP 47821** and **TCP 47821**.

The phone broadcasts an announce about every 2 seconds and answers a seek with an announce. The PC sends a seek about every 2 seconds. The phone address is the UDP source address, not a field inside the packet.

## USB cable

The PC runs `adb -s <serial> forward tcp:47821 tcp:47821` and opens a TCP connection to `127.0.0.1:47821`. The phone accepts that connection and reads 16-byte cues. TCP_NODELAY is set on both ends. Discovery is skipped.

When more than one phone is listed by `adb devices`, the forward is pinned to the configured serial. The same host port is removed from the other phones first, so a tethered phone cannot keep the forward.

## Bluetooth

Classic Bluetooth RFCOMM (Serial Port Profile UUID `00001101-0000-1000-8000-00805F9B34FB`). The phone listens; the PC connects and writes the same 16-byte stream used on TCP. No discovery packet and no ADB. The phone prefers RFCOMM channel 1. If that channel is taken, it registers the SPP service record and the PC resolves the channel with Winsock, then tries channel 1. A dropped link is accepted again on the phone and reopened on the PC.

## USB tethering

Android USB tethering creates a small Ethernet network over the cable (often `192.168.42.0/24`). The same UDP cue and discovery packets are used. No ADB is required.
