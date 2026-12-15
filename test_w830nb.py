import tempfile
import unittest
from pathlib import Path

from w830nb import (
    CMD_BATTERY,
    CMD_CUSTOM_EQ,
    ProtocolError,
    build_query,
    parse_connected_devices,
    parse_custom_eq,
    take_frame,
    usb_connected,
)

# Frames captured from a real W830NB (firmware 1.0.6) on 2026-12-15.
# The custom EQ preset name was replaced with "My Custom EQ" (length and checksum recomputed).
BATTERY_RX = bytes.fromhex("bbecd00001a921")
CUSTOM_EQ_RX = bytes.fromhex(
    "bbec43002aada1a5a5a5c1adaea4a5a275a3a8a7a5aa05a0a2a6a5bae5a0acd9976bcde8dc85e6d0d6d1cac885e0f4c4"
)


class BuildQueryTest(unittest.TestCase):
    def test_battery_query_matches_known_packet(self):
        self.assertEqual(build_query(CMD_BATTERY), bytes.fromhex("aaecd0000066"))


class TakeFrameTest(unittest.TestCase):
    def test_decodes_battery_frame(self):
        buf = bytearray(BATTERY_RX)
        frame = take_frame(buf)
        self.assertEqual(frame.cmd, CMD_BATTERY)
        self.assertEqual(frame.payload, bytes([12]))
        self.assertEqual(buf, bytearray())

    def test_incomplete_frame_waits_for_more_bytes(self):
        buf = bytearray(CUSTOM_EQ_RX[:20])
        self.assertIsNone(take_frame(buf))
        buf.extend(CUSTOM_EQ_RX[20:])
        self.assertEqual(take_frame(buf).cmd, CMD_CUSTOM_EQ)

    def test_skips_garbage_before_header(self):
        buf = bytearray(b"\x00\x11" + BATTERY_RX)
        self.assertEqual(take_frame(buf).cmd, CMD_BATTERY)

    def test_two_frames_in_one_read(self):
        buf = bytearray(CUSTOM_EQ_RX + BATTERY_RX)
        self.assertEqual(take_frame(buf).cmd, CMD_CUSTOM_EQ)
        self.assertEqual(take_frame(buf).cmd, CMD_BATTERY)

    def test_bad_checksum_raises(self):
        buf = bytearray(BATTERY_RX[:-1] + b"\x00")
        with self.assertRaises(ProtocolError):
            take_frame(buf)


class ParseCustomEqTest(unittest.TestCase):
    def test_parses_real_custom_eq(self):
        eq = parse_custom_eq(take_frame(bytearray(CUSTOM_EQ_RX)).payload)
        self.assertEqual(eq.name, "My Custom EQ")
        self.assertEqual([b.frequency_hz for b in eq.bands], [100, 2000, 4000, 8000])
        self.assertEqual([b.gain_raw for b in eq.bands], [8, 6, 5, 5])
        self.assertEqual([b.q_raw for b in eq.bands], [11, 13, 7, 9])

    def test_truncated_payload_raises(self):
        with self.assertRaises(ProtocolError):
            parse_custom_eq(bytes([0x08, 0x04, 0x00]))


class ParseConnectedDevicesTest(unittest.TestCase):
    def test_picks_classic_device_over_ble(self):
        output = "Device 00:11:22:33:44:56 EDIFIER BLE\nDevice 00:11:22:33:44:55 EDIFIER W830NB\n"
        self.assertEqual(parse_connected_devices(output), "00:11:22:33:44:55")

    def test_returns_none_when_not_connected(self):
        self.assertIsNone(parse_connected_devices("Device 00:11:22:33:44:57 Some Keyboard\n"))


class UsbConnectedTest(unittest.TestCase):
    def make_sysfs(self, devices: dict[str, tuple[str, str] | None]) -> Path:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, ids in devices.items():
            (root / name).mkdir()
            if ids:
                (root / name / "idVendor").write_text(ids[0] + "\n")
                (root / name / "idProduct").write_text(ids[1] + "\n")
        return root

    def test_detects_w830nb(self):
        sysfs = self.make_sysfs({"usb1": ("1d6b", "0002"), "1-0:1.0": None, "7-1": ("2d99", "e055")})
        self.assertTrue(usb_connected(sysfs))

    def test_other_devices_only(self):
        sysfs = self.make_sysfs({"usb1": ("1d6b", "0002"), "1-2": ("3554", "f512")})
        self.assertFalse(usb_connected(sysfs))


if __name__ == "__main__":
    unittest.main()
