# SPDX-License-Identifier: GPL-2.0-or-later
"""Яскравість екрана: читання з sysfs; запис — sysfs (група video, 60-sklo-backlight.rules)
або systemd-logind, коли програма належить до сеансу з екраном."""
from pathlib import Path
import time

DEVICE = "lcd-backlight"
AUTO_STATE = "run/sklo-autobright/state"
AUTO_FRESH_S = 10
IDLE_CONFIG = "etc/sklo/power.conf"
IDLE_DEFAULTS = {"SCREEN_OFF_AFTER": 120, "SLEEP_AFTER": 300}
MINIMUM_PERCENT = 5


class BacklightError(Exception):
    pass


def set_brightness(raw, node=Path("/sys/class/backlight") / DEVICE / "brightness"):
    """Служба sklo-shell не має seat, тож logind їй відмовляє: спершу sysfs."""
    try:
        with open(node, "r+b", buffering=0) as stream:
            stream.write(str(int(raw)).encode("ascii"))
        return
    except OSError:
        pass
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                      "org.freedesktop.login1.Session", "SetBrightness",
                      GLib.Variant("(ssu)", ("backlight", DEVICE, raw)), None,
                      Gio.DBusCallFlags.NONE, 3000, None)
    except Exception as error:
        raise BacklightError("Не вдалося змінити яскравість") from error


class Backlight:
    def __init__(self, root=Path("/"), setter=set_brightness):
        self.root = Path(root)
        self.setter = setter

    def _number(self, name):
        return int((self.root / "sys/class/backlight" / DEVICE / name).read_text().strip())

    def read(self):
        """Відсоток 0..100 або -1, коли підсвітки немає чи екран згашено."""
        try:
            raw, maximum = self._number("brightness"), self._number("max_brightness")
        except (OSError, ValueError):
            return -1
        if maximum <= 0 or raw <= 0:
            return -1
        return min(100, max(1, round(raw * 100 / maximum)))

    def auto(self):
        """Чи працює sklo-autobright: вона повертає рівень за освітленням."""
        try:
            return time.time() - (self.root / AUTO_STATE).stat().st_mtime < AUTO_FRESH_S
        except OSError:
            return False

    def write(self, percent):
        percent = min(100, max(MINIMUM_PERCENT, int(percent)))
        try:
            maximum = self._number("max_brightness")
        except (OSError, ValueError) as error:
            raise BacklightError("Підсвітка недоступна") from error
        self.setter(max(1, round(maximum * percent / 100)))

    def timeouts(self):
        """Чинні таймери sklo-powerkey; лише читання. {} — прочитати не вдалося.

        Ті самі правила, що в службі: немає файла чи значення — типове.
        """
        try:
            text = (self.root / IDLE_CONFIG).read_text()
        except FileNotFoundError:
            text = ""
        except (OSError, UnicodeError):
            return {}
        raw = {}
        for line in text.splitlines():
            key, separator, value = line.split("#", 1)[0].strip().partition("=")
            if separator:
                raw[key.strip()] = value.strip()
        values = {}
        for key, default in IDLE_DEFAULTS.items():
            try:
                value = int(raw[key])
                if value < 0 or (key == "SLEEP_AFTER" and value == 0):
                    raise ValueError(key)
            except (KeyError, ValueError):
                value = default
            values[key] = value
        return {"off": values["SCREEN_OFF_AFTER"], "sleep": values["SLEEP_AFTER"]}
