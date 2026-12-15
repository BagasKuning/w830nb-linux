import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from w830nb import CONTROL_CHANNEL, DeviceNotFound, Headphone, find_address, read_status


class StatusWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, addr: str | None):
        super().__init__(application=app, title="Edifier W830NB", default_width=440, default_height=720)
        self.addr = addr

        self.refresh_button = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh")
        self.refresh_button.connect("clicked", lambda _b: self.refresh())
        self.spinner = Gtk.Spinner()

        header = Adw.HeaderBar()
        header.pack_start(self.refresh_button)
        header.pack_end(self.spinner)

        self.battery_bar = Gtk.LevelBar(min_value=0, max_value=100, valign=Gtk.Align.CENTER, width_request=120)
        self.battery_label = Gtk.Label(label="–", width_chars=5, xalign=1)
        battery_row = Adw.ActionRow(title="Battery")
        battery_row.add_suffix(self.battery_bar)
        battery_row.add_suffix(self.battery_label)

        self.firmware_row = Adw.ActionRow(title="Firmware", subtitle="–")
        self.preset_row = Adw.ActionRow(title="EQ preset", subtitle="–")
        self.anc_row = Adw.ActionRow(title="ANC", subtitle="–")

        status_group = Adw.PreferencesGroup(title="Status")
        for row in (battery_row, self.firmware_row, self.preset_row, self.anc_row):
            status_group.add(row)

        self.eq_group = Adw.PreferencesGroup(
            title="Custom EQ",
            description="Gain and Q are raw values: their scale is not decoded yet.",
        )
        self.eq_rows: list[Adw.ActionRow] = []

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=24, margin_bottom=24, margin_start=12, margin_end=12)
        content.append(status_group)
        content.append(self.eq_group)

        self.toasts = Adw.ToastOverlay(child=Gtk.ScrolledWindow(child=Adw.Clamp(child=content)))
        toolbar = Adw.ToolbarView(content=self.toasts)
        toolbar.add_top_bar(header)
        self.set_content(toolbar)

        self.refresh()

    def refresh(self) -> None:
        self.refresh_button.set_sensitive(False)
        self.spinner.start()
        threading.Thread(target=self._read_in_background, daemon=True).start()

    def _read_in_background(self) -> None:
        try:
            addr = self.addr or find_address()
            with Headphone(addr) as hp:
                status = read_status(hp)
        except DeviceNotFound as e:
            GLib.idle_add(self._on_failed, str(e))
            return
        except OSError as e:
            GLib.idle_add(self._on_failed, f"Cannot connect on RFCOMM {CONTROL_CHANNEL}: {e.strerror or e}")
            return
        GLib.idle_add(self._on_status, status)

    def _finish(self) -> None:
        self.spinner.stop()
        self.refresh_button.set_sensitive(True)

    def _on_failed(self, message: str) -> bool:
        self._finish()
        self.toasts.add_toast(Adw.Toast(title=message, timeout=6))
        return GLib.SOURCE_REMOVE

    def _on_status(self, status: dict) -> bool:
        self._finish()

        battery = status.get("battery_percent")
        self.battery_bar.set_value(battery or 0)
        self.battery_label.set_label(f"{battery}%" if battery is not None else "?")
        self.firmware_row.set_subtitle(str(status.get("firmware", "?")))
        self.preset_row.set_subtitle(f"index {status['eq_preset_index']}" if "eq_preset_index" in status else "?")
        self.anc_row.set_subtitle(f"raw {status['anc_raw']}" if "anc_raw" in status else "?")

        for row in self.eq_rows:
            self.eq_group.remove(row)
        self.eq_rows.clear()
        eq = status.get("custom_eq")
        if eq:
            self.eq_group.set_title(f"Custom EQ · {eq['name']}")
            for band in eq["bands"]:
                row = Adw.ActionRow(title=format_freq(band["frequency_hz"]), subtitle=f"Band {band['index']}")
                row.add_suffix(Gtk.Label(label=f"gain {band['gain_raw']}   Q {band['q_raw']}", css_classes=["dim-label", "numeric"]))
                self.eq_group.add(row)
                self.eq_rows.append(row)

        errors = status.get("errors", {})
        if errors:
            self.toasts.add_toast(Adw.Toast(title=f"Some reads failed: {', '.join(errors)}", timeout=6))
            for key, msg in errors.items():
                print(f"error [{key}]: {msg}", file=sys.stderr)
        return GLib.SOURCE_REMOVE


def format_freq(hz: int) -> str:
    return f"{hz / 1000:g} kHz" if hz >= 1000 else f"{hz} Hz"


def main() -> int:
    addr = sys.argv[1] if len(sys.argv) > 1 else None
    app = Adw.Application(application_id="local.edifier.W830NB")
    app.connect("activate", lambda a: StatusWindow(a, addr).present())
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
