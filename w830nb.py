"""Read-only status tool for the Edifier W830NB over Bluetooth SPP (RFCOMM)."""

import argparse
import json
import re
import socket
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

DEVICE_NAME = "EDIFIER W830NB"
USB_VENDOR_ID = "2d99"
USB_PRODUCT_ID = "e055"
USB_SYSFS = Path("/sys/bus/usb/devices")
CONTROL_CHANNEL = 30
# RFCOMM 13 is the BES firmware-update service. Writing to it can brick the headphone.
OTA_CHANNEL = 13

HEADER_TX = 0xAA
HEADER_RX = 0xBB
APP_CODE = 0xEC
# Every payload byte, in both directions, is XORed with this key.
XOR_KEY = 0xA5

CMD_BATTERY = 0xD0
CMD_VERSION = 0xC6
CMD_EQ_PRESET = 0xD5
CMD_CUSTOM_EQ = 0x43
CMD_ANC = 0xCC

EQ_BAND_SIZE = 6
EQ_UNKNOWN_BLOCK_SIZE = 4


class ProtocolError(Exception):
    pass


class DeviceNotFound(Exception):
    pass


def parse_connected_devices(bluetoothctl_output: str) -> str | None:
    # The headphone also exposes a separate "EDIFIER BLE" device; only the
    # Classic one named W830NB carries the RFCOMM control channel.
    for line in bluetoothctl_output.splitlines():
        match = re.match(r"Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) (.+)", line.strip())
        if match and match.group(2).startswith(DEVICE_NAME):
            return match.group(1)
    return None


def find_address() -> str:
    try:
        result = subprocess.run(
            ["bluetoothctl", "devices", "Connected"], capture_output=True, text=True, timeout=10, check=True
        )
    except FileNotFoundError:
        raise DeviceNotFound("bluetoothctl is not installed; pass the address with --addr")
    except subprocess.CalledProcessError as e:
        raise DeviceNotFound(f"bluetoothctl failed: {e.stderr.strip() or e}")
    addr = parse_connected_devices(result.stdout)
    if addr is not None:
        return addr
    if usb_connected():
        raise DeviceNotFound(
            "the headphone is connected by USB cable, which turns its Bluetooth off; "
            "this tool only works over Bluetooth, so unplug the cable and connect via Bluetooth"
        )
    raise DeviceNotFound(f"no connected device named {DEVICE_NAME!r}; is the headphone connected?")


def usb_connected(sysfs: Path = USB_SYSFS) -> bool:
    for device in sysfs.glob("*"):
        try:
            vendor = (device / "idVendor").read_text().strip()
            product = (device / "idProduct").read_text().strip()
        except FileNotFoundError:
            continue
        if (vendor, product) == (USB_VENDOR_ID, USB_PRODUCT_ID):
            return True
    return False


@dataclass
class Frame:
    cmd: int
    payload: bytes


@dataclass
class EqBand:
    index: int
    filter_type: int
    frequency_hz: int
    gain_raw: int
    q_raw: int


@dataclass
class CustomEq:
    header: list[int]
    bands: list[EqBand]
    unknown: str
    name: str


def checksum(data: bytes) -> int:
    return sum(data) & 0xFF


def xor(data: bytes) -> bytes:
    return bytes(b ^ XOR_KEY for b in data)


def build_query(cmd: int) -> bytes:
    body = bytes([HEADER_TX, APP_CODE, cmd, 0x00, 0x00])
    return body + bytes([checksum(body)])


def take_frame(buffer: bytearray) -> Frame | None:
    """Pop one complete frame off the front of buffer, or return None if it is incomplete."""
    start = buffer.find(bytes([HEADER_RX, APP_CODE]))
    if start == -1:
        del buffer[: max(len(buffer) - 1, 0)]
        return None
    del buffer[:start]
    if len(buffer) < 6:
        return None
    length = buffer[3] << 8 | buffer[4]
    if len(buffer) < 6 + length:
        return None
    raw = bytes(buffer[: 6 + length])
    del buffer[: 6 + length]
    if checksum(raw[:-1]) != raw[-1]:
        raise ProtocolError(f"checksum mismatch in frame {raw.hex(' ')}")
    return Frame(cmd=raw[2], payload=xor(raw[5:-1]))


def parse_custom_eq(payload: bytes) -> CustomEq:
    if len(payload) < 2:
        raise ProtocolError(f"custom EQ payload too short: {len(payload)} bytes")
    band_count = payload[1]
    bands_end = 2 + band_count * EQ_BAND_SIZE
    name_start = bands_end + EQ_UNKNOWN_BLOCK_SIZE
    if len(payload) < name_start:
        raise ProtocolError(
            f"custom EQ payload is {len(payload)} bytes, expected at least {name_start} for {band_count} bands"
        )
    bands = []
    for i in range(band_count):
        b = payload[2 + i * EQ_BAND_SIZE : 2 + (i + 1) * EQ_BAND_SIZE]
        bands.append(
            EqBand(
                index=b[0],
                filter_type=b[1],
                frequency_hz=b[2] << 8 | b[3],
                gain_raw=b[4],
                q_raw=b[5],
            )
        )
    return CustomEq(
        header=list(payload[:2]),
        bands=bands,
        unknown=payload[bands_end:name_start].hex(" "),
        name=payload[name_start:].decode("utf-8", errors="replace"),
    )


class Headphone:
    def __init__(self, addr: str, channel: int = CONTROL_CHANNEL, timeout: float = 3.0):
        if channel == OTA_CHANNEL:
            raise ValueError("RFCOMM channel 13 is the firmware-update endpoint; refusing to open it")
        self.addr = addr
        self.channel = channel
        self.timeout = timeout
        self.sock: socket.socket | None = None
        self.buffer = bytearray()

    def __enter__(self) -> "Headphone":
        self.sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        self.sock.settimeout(self.timeout)
        try:
            self.sock.connect((self.addr, self.channel))
        except OSError:
            self.sock.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        if self.sock:
            self.sock.close()

    def query(self, cmd: int) -> bytes:
        assert self.sock is not None
        self.sock.sendall(build_query(cmd))
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            frame = take_frame(self.buffer)
            if frame is not None:
                if frame.cmd == cmd:
                    return frame.payload
                continue
            try:
                chunk = self.sock.recv(1024)
            except socket.timeout:
                break
            if not chunk:
                raise ProtocolError("headphone closed the connection")
            self.buffer.extend(chunk)
        raise ProtocolError(f"no reply to command {cmd:#04x} within {self.timeout}s")


def read_status(hp: Headphone) -> dict:
    readers = {
        "battery_percent": lambda: hp.query(CMD_BATTERY)[0],
        "firmware": lambda: ".".join(str(b) for b in hp.query(CMD_VERSION)),
        "eq_preset_index": lambda: hp.query(CMD_EQ_PRESET)[0],
        "anc_raw": lambda: hp.query(CMD_ANC).hex(" "),
        "custom_eq": lambda: asdict(parse_custom_eq(hp.query(CMD_CUSTOM_EQ))),
    }
    status: dict = {}
    errors: dict = {}
    for key, read in readers.items():
        try:
            status[key] = read()
        except (ProtocolError, IndexError) as e:
            errors[key] = str(e) or type(e).__name__
    if errors:
        status["errors"] = errors
    return status


def print_status(status: dict) -> None:
    print(f"Battery       : {status.get('battery_percent', '?')}%")
    print(f"Firmware      : {status.get('firmware', '?')}")
    print(f"EQ preset     : index {status.get('eq_preset_index', '?')}")
    print(f"ANC (raw)     : {status.get('anc_raw', '?')}")
    eq = status.get("custom_eq")
    if eq:
        print(f"Custom EQ     : {eq['name']!r}")
        print("  band  freq      gain(raw)  Q(raw)")
        for b in eq["bands"]:
            print(f"  {b['index']:<5} {b['frequency_hz']:>6} Hz  {b['gain_raw']:>9}  {b['q_raw']:>6}")
    for key, msg in status.get("errors", {}).items():
        print(f"error [{key}]: {msg}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only status for the Edifier W830NB.")
    parser.add_argument("--addr", help="Bluetooth Classic address (default: auto-detect via bluetoothctl)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args()

    try:
        addr = args.addr or find_address()
    except DeviceNotFound as e:
        print(e, file=sys.stderr)
        return 1

    try:
        with Headphone(addr) as hp:
            status = read_status(hp)
    except OSError as e:
        print(f"cannot connect to {addr} on RFCOMM {CONTROL_CHANNEL}: {e}", file=sys.stderr)
        print("is the headphone on and connected to this laptop?", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(status, indent=2))
    else:
        print_status(status)
    return 2 if "errors" in status else 0


if __name__ == "__main__":
    sys.exit(main())
