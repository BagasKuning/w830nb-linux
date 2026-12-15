# w830nb-linux

Read-only status tool for the **Edifier W830NB** headphones on Linux, with a CLI and a GTK4 app.

It reads battery, firmware version, the active EQ preset, the ANC state and the custom EQ over the headphone's Bluetooth serial (SPP) control channel. It does **not** change any setting.

Tested on one W830NB, firmware 1.0.6. Other Edifier models are untested and may use a different protocol.

## Requirements

- Linux with BlueZ (`bluetoothctl`) and Python 3.10+
- The headphone paired and connected to the computer over Bluetooth. Connecting the USB cable turns the headphone's Bluetooth off, so the tool cannot reach it in wired mode.
- For the GUI: GTK 4 and libadwaita with PyGObject (preinstalled on recent Ubuntu/Fedora GNOME)

No Python packages need to be installed.

## Usage

```bash
python3 w830nb.py           # text output
python3 w830nb.py --json    # JSON output
python3 w830nb_gui.py       # GTK app
./install.sh                # add the GTK app to your app launcher
./install.sh --uninstall
```

The headphone address is found with `bluetoothctl devices Connected`. Use `--addr XX:XX:XX:XX:XX:XX` (CLI) or pass the address as the first argument (GUI) to override it.

Gain, Q and ANC are shown as raw values, because their encoding is not decoded yet.

## Protocol notes

Control runs over RFCOMM channel 30 (service UUID `edf00000-edfe-dfed-fedf-edfedfedfedf`).

```
request:  AA EC <cmd> <len_hi> <len_lo> <payload> <checksum>
response: BB EC <cmd> <len_hi> <len_lo> <payload> <checksum>
checksum = sum of all previous bytes & 0xFF
```

Every payload byte is XORed with `0xA5`.

| cmd | meaning | decoded payload |
|---|---|---|
| `D0` | battery | 1 byte, percent |
| `C6` | firmware version | 3 bytes, `major.minor.patch` |
| `D5` | EQ preset | 1 byte, preset index |
| `CC` | ANC state | 2 bytes, meaning unknown |
| `43` | custom EQ | `08 <band_count>`, then per band `<index> <type> <freq_hi> <freq_lo> <gain> <q>`, then 4 unknown bytes, then the preset name |

Frequencies are big-endian Hz. The gain and Q scales are unknown.

The framing and opcodes come from the Edifier test page by [Pragmatic Audio](https://www.pragmaticaudio.com/bluetooth/devicePEQTest.html). The XOR obfuscation and the custom EQ layout were worked out in this project.

> [!WARNING]
> RFCOMM channel 13 (`BESOTA`) and the BLE characteristic `77777777-…` are the firmware-update endpoints of the BES chip. Writing to them can brick the headphone. This tool refuses to open channel 13.

## Tests

```bash
python3 -m unittest -v
```

## License

[MIT](LICENSE). Not affiliated with Edifier. Use at your own risk.
