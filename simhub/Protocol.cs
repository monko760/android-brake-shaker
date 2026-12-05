// Standalone encoder for the 16-byte haptic packet.
// Matches pc-bridge/abs_bridge/protocol.py. No SimHub types.

using System;

namespace PhoneHaptics
{
    public static class HapticProtocol
    {
        public const int Abs = 1;
        public const int Kerb = 2;
        public const int GearShift = 3;
        public const int RevLimiter = 4;
        public const int ShiftLight = 5;
        public const int WheelLock = 6;
        public const int Wheelspin = 7;
        public const int Impact = 8;

        public const int Continuous = 0x01;
        public const int Stop = 0x02;
        public const int Oneshot = 0x04;
        public const int Test = 0x08;

        static int sequence;

        public static byte[] Encode(int effect, int intensity, int flags, int durationMs, int pattern)
        {
            sequence = (sequence + 1) & 0xFFFF;
            var body = new byte[14];
            body[0] = (byte)'I';
            body[1] = (byte)'H';
            body[2] = (byte)'A';
            body[3] = (byte)'P';
            body[4] = 1;
            body[5] = (byte)effect;
            body[6] = (byte)intensity;
            body[7] = (byte)flags;
            WriteU16(body, 8, durationMs);
            WriteU16(body, 10, pattern);
            WriteU16(body, 12, sequence);
            int crc = Crc16(body, 0, 14);
            var packet = new byte[16];
            Buffer.BlockCopy(body, 0, packet, 0, 14);
            WriteU16(packet, 14, crc);
            return packet;
        }

        public static int Crc16(byte[] data, int offset, int length)
        {
            int crc = 0xFFFF;
            for (int i = offset; i < offset + length; i++)
            {
                crc ^= data[i] << 8;
                for (int bit = 0; bit < 8; bit++)
                {
                    if ((crc & 0x8000) != 0)
                        crc = ((crc << 1) ^ 0x1021) & 0xFFFF;
                    else
                        crc = (crc << 1) & 0xFFFF;
                }
            }
            return crc;
        }

        static void WriteU16(byte[] data, int offset, int value)
        {
            data[offset] = (byte)(value & 0xFF);
            data[offset + 1] = (byte)((value >> 8) & 0xFF);
        }
    }
}
