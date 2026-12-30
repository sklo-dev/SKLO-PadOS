#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Native QML shell, step 3г: built-in settings and a shared clock."""

from __future__ import annotations

import argparse
import json
import math
import time
import os
from pathlib import Path
import re
import sys

# Avoid writing interpreter/QML caches in the running session.
sys.dont_write_bytecode = True
os.environ["QML_DISABLE_DISK_CACHE"] = "1"

from sources import Sources, Tone, clock_data
from launcher import Launcher, app_workspace, installed_settings
from dock_model import RunningOrder, dock_entries, decorated_dock, app_menus
from user_dock import UserDock
from recent_apps import RecentApps
from builtin_programs import (BUILTIN_IDS, RETIRED_IDS, TILES, LEGACY_FILE_APPS,
                              LEGACY_GAME_APPS)

HERE = Path(__file__).resolve().parent
from app_icons import BUILTIN_ICONS as APP_ICONS, valid_icon, icon_sources


class ConfigError(ValueError):
    """Invalid or missing configuration."""


def _object(value, path, keys, optional=()):
    if not isinstance(value, dict):
        raise ConfigError(f"{path}: очікується об'єкт JSON")
    missing = set(keys) - value.keys()
    extra = value.keys() - set(keys) - set(optional)
    if missing:
        raise ConfigError(f"{path}: відсутнє поле {', '.join(sorted(missing))}")
    if extra:
        raise ConfigError(f"{path}: невідоме поле {', '.join(sorted(extra))}")
    return value


def _text(value, path):
    if not isinstance(value, str) or not value.strip() or any(
        ord(ch) < 32 or ord(ch) == 127 for ch in value
    ):
        raise ConfigError(f"{path}: потрібний непорожній однорядковий текст")
    return value


def _color(value, path):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ConfigError(f"{path}: колір має бути #RRGGBB")


def _tile(value, path, allowed, application=False):
    keys = ("name", "color", "icon")
    obj = _object(value, path, keys + ("command", "app_id") if application else keys,
                  ("keyboard", "fallback_icon") if application else ())
    _text(obj["name"], path + ".name")
    _color(obj["color"], path + ".color")
    icon = obj["icon"]
    if not (valid_icon(icon) if application else isinstance(icon, str) and icon in allowed):
        raise ConfigError(f"{path}.icon: невідома іконка")
    if application:
        _text(obj["app_id"], path + ".app_id")
        if "fallback_icon" in obj and (not isinstance(obj["fallback_icon"], str) or obj["fallback_icon"] not in APP_ICONS):
            raise ConfigError(f"{path}.fallback_icon: потрібна власна іконка")
        command = obj["command"]
        if not isinstance(command, list) or not command or len(command) > 64:
            raise ConfigError(f"{path}.command: потрібен непорожній масив рядків (до 64)")
        for i, arg in enumerate(command):
            _text(arg, f"{path}.command[{i}]")
        if "keyboard" in obj and type(obj["keyboard"]) is not bool:
            raise ConfigError(f"{path}.keyboard: потрібне true/false")
    return obj


def _app_list(value, path, limit, icons, *, builtin_pins=False):
    if not isinstance(value, list) or len(value) > limit:
        raise ConfigError(f"{path}: потрібний масив від 0 до {limit} елементів")
    ids = set()
    for i, app in enumerate(value):
        if (builtin_pins and isinstance(app,dict) and isinstance(app.get("app_id"),str)
                and (app["app_id"] in BUILTIN_IDS or app["app_id"] in LEGACY_GAME_APPS)
                and "command" not in app):
            _object(app,f"{path}[{i}]",("app_id",),("name","icon","color"))
            for k in ("name","icon","color"):
                if k in app: _text(app[k],f"{path}[{i}].{k}")
        else:
            _tile(app, f"{path}[{i}]", icons, application=True)
        if app["app_id"] in ids:
            raise ConfigError(f"{path}: повторний app_id")
        ids.add(app["app_id"])
    return value


def validate_config(value):
    """Validate settings, accepting the legacy static fields for migration."""
    config = dict(_object(value, "config", (
        "font", "search", "apps", "dock",
    ), ("clock", "date", "batteryPercent", "tone", "day_lux", "night_lux", "hold_s",
        "status", "renderer", "weather", "today", "home", "projects", "chrome_popups",
        "files_in_dock", "terminal_in_dock", "external_keyboard")))
    for key in ("font", "search"):
        _text(config[key], key)
    # Accept old configurations, but never use their time or charge data.
    for key in ("clock", "date"):
        if key in config:
            _text(config[key], key)
    if "clock" in config and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", config["clock"]):
        raise ConfigError("clock: очікується час ГГ:ХХ у 24-годинному форматі")
    if "batteryPercent" in config:
        battery = config["batteryPercent"]
        if type(battery) is not int or not 0 <= battery <= 100:
            raise ConfigError("batteryPercent: ціле число від 0 до 100")
    defaults = {"renderer": "software", "tone": "auto", "day_lux": 40, "night_lux": 10,
                "hold_s": 20, "chrome_popups": True}
    for key, default in defaults.items():
        config.setdefault(key, default)
    if not isinstance(config["renderer"], str) or config["renderer"] not in ("software", "gpu"):
        raise ConfigError("renderer: очікується software або gpu")
    for key in ("files_in_dock", "terminal_in_dock"):
        if key in config and type(config[key]) is not bool:
            raise ConfigError(f"{key}: потрібне true/false")
    if config.get("external_keyboard", "squeekboard") not in ("squeekboard", "sklo"):
        raise ConfigError("external_keyboard: очікується squeekboard або sklo")
    if type(config["chrome_popups"]) is not bool:
        raise ConfigError("chrome_popups: потрібне true/false")
    if config["tone"] not in ("auto", "day", "night"):
        raise ConfigError("tone: очікується auto, day або night")
    for key, minimum, maximum in (("day_lux", 0, 1000000), ("night_lux", 0, 1000000), ("hold_s", 1, 3600)):
        v = config[key]
        if type(v) not in (int, float) or not minimum <= v <= maximum or not math.isfinite(v):
            raise ConfigError(f"{key}: неприпустимий поріг")
    if config["night_lux"] >= config["day_lux"]:
        raise ConfigError("night_lux має бути меншим за day_lux")
    # Obsolete widget/status fields remain accepted for Lab migration;
    # neither their values nor their validation influence the new desktop.
    for key in ("status", "weather", "today", "home", "projects"):
        config.pop(key, None)
    _app_list(config["apps"], "apps", 12, APP_ICONS)
    dock = _object(config["dock"], "dock", ("menu", "apps"))
    _tile(dock["menu"], "dock.menu", {"grid"})
    _app_list(dock["apps"], "dock.apps", 5, APP_ICONS, builtin_pins=True)
    by_id, names = {}, {}
    for app in config["apps"] + dock["apps"]:
        if "command" not in app: continue
        name = app["name"]
        if (name.casefold() in {"next", "prev", "next_on_output", "prev_on_output",
                                "back_and_forth", "current", "number", "дім"}
                or name.startswith("--") or "$" in name):
            raise ConfigError("apps/dock.apps.name: недопустима назва робочого простору sway")
        app_id = app["app_id"]
        identity = (app["name"], app["command"], app.get("keyboard", False))
        if app_id in by_id and by_id[app_id] != identity:
            raise ConfigError("apps/dock.apps: однаковий app_id має узгоджені name, command, keyboard")
        for label in (name, app_workspace(app)):
            if label in names and names[label] != app_id:
                raise ConfigError("apps/dock.apps: назви робочих просторів мають бути різними")
            names[label] = app_id
        by_id[app_id] = identity
    return config


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError(f"повторний ключ JSON: {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ConfigError(f"неприпустима константа JSON: {value}")


def load_config(path):
    try:
        with Path(path).open(encoding="utf-8") as handle:
            value = json.load(handle, object_pairs_hook=_unique_pairs,
                              parse_constant=_invalid_constant)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ConfigError(f"{path}: {error}") from error
    return validate_config(value)


def parser():
    cli = argparse.ArgumentParser(description="SKLO Pad OS — оболонка, крок 3г")
    cli.add_argument("--config", type=Path, required=True, help="файл налаштувань JSON")
    cli.add_argument("--screen", choices=("home", "apps", "settings"), default="home")
    cli.add_argument("--settings-page", choices=("root","wifi","bluetooth","power","battery","shutdown","advanced","volume","status","gestures","programs","datetime","keyboard","display"), default="root",
                     help="початкова сторінка лише для офлайн-знімка Налаштувань")
    cli.add_argument("--tone", choices=("day", "night"), help="примусовий тон")
    cli.add_argument("--fake-root", type=Path, help="корінь підроблених sys/proc/run для проб")
    cli.add_argument("--preview-pipewire", action="store_true", help="показати стан PipeWire в офлайн-прев’ю")
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--screenshot", type=Path, metavar="PNG",
                       help="рендер 1536×2048 без композитора; завершити")
    group.add_argument("--validate-only", action="store_true",
                       help="перевірити JSON без імпорту Qt")
    return cli


class LaunchRequests:
    """GUI-thread request gate; the worker owns all window/child state."""
    def __init__(self, launcher, executor, programs, notify=lambda app_id, kind: None, completed=lambda future: None):
        self.launcher, self.executor, self.programs = launcher, executor, programs
        self.notify = notify
        self.completed = completed
        self.launch_future = None
        self.active_id = None
        self.active_kind = None
        self.repeat_queued = False

    def launch_requested(self, app_id):
        self.request(app_id, self.launcher.begin_launch, "open")

    def focus_requested(self, app_id):
        self.request(app_id, self.launcher.repeat_open, "open")

    def focus_window_requested(self, app_id, con_id):
        self.request(app_id, self.launcher.focus_window, "focus", con_id)

    def quit_requested(self, app_id):
        self.request(app_id, self.launcher.quit_app, "close")

    def force_requested(self, app_id):
        self.request(app_id, self.launcher.force_app, "close")

    def request(self, app_id, action, kind, *args):
        if app_id not in self.programs:
            return
        if self.launch_future is not None and not self.launch_future.done():
            if kind == self.active_kind == "open" and app_id == self.active_id:
                # One follow-up focus-only operation on the serial executor.
                # It can never launch another copy. Pending placement gets
                # renewed if the window is still not there.
                if not self.repeat_queued:
                    self.repeat_queued = True
                    self.launch_future = self.executor.submit(self.launcher.repeat_open,
                                                              self.programs[app_id])
                    self.launch_future.add_done_callback(self.finished)
                self.notify(app_id, "open")
            else:
                print("Dock: інша операція ще виконується; повторіть дію", file=sys.stderr)
            return
        self.active_id, self.active_kind, self.repeat_queued = app_id, kind, False
        self.notify(app_id, kind)
        self.launch_future = self.executor.submit(action, self.programs[app_id], *args)
        self.launch_future.add_done_callback(self.finished)

    def finished(self, future):
        if not future.cancelled() and future.exception() is not None:
            print("Помилка запуску: внутрішня помилка", file=sys.stderr)
        self.completed(future)


def external_settings(config):
    """Reserved built-in identities cannot become external processes or pins."""
    from copy import deepcopy
    result = deepcopy(config)
    def external(item):
        return (item["name"].strip().casefold() != "налаштування" and
                item["app_id"] not in ("sklo-settings", "design-Налаштування") and
                item["app_id"] not in BUILTIN_IDS | RETIRED_IDS)
    result["apps"] = [item for item in result["apps"] if external(item)]
    # A pin-only built-in identity is accepted; its appearance comes from TILES.
    tiles={tile["app_id"]:tile for tile in TILES}
    pins=[]
    for item in result["dock"]["apps"]:
        ident=item["app_id"]
        if "command" not in item:
            ident=LEGACY_GAME_APPS.get(ident,ident)
        if ident in tiles and "command" not in item:
            if all(pin["app_id"]!=ident for pin in pins):
                pins.append(deepcopy(tiles[ident]))
        elif external(item):
            pins.append(item)
    result["dock"]["apps"] = pins
    return result


def migrate_file_apps(config):
    """Translate legacy external roles before installed-program filtering."""
    from copy import deepcopy
    result=deepcopy(config)
    tiles={tile["app_id"]:tile for tile in TILES}
    result["apps"]=[app for app in result["apps"] if app["app_id"] not in LEGACY_FILE_APPS]
    pins=[]
    seen=set()
    for app in result["dock"]["apps"]:
        ident=LEGACY_FILE_APPS.get(app["app_id"],app["app_id"])
        if ident not in seen:
            pins.append(deepcopy(tiles[ident]) if ident in tiles else app)
            seen.add(ident)
    result["dock"]["apps"]=pins
    result.pop("files_in_dock",None)
    result.pop("terminal_in_dock",None)
    return result


def connect_shell_keyboard(root, observer, launcher, executor):
    """Legacy OSK route, intentionally NOT wired for local 029a fields.

    Retained for compatibility and the 038a guard tests; external protocol
    routing is a separate task, not enabled by this helper's presence.
    """
    def keyboard_allowed():
        return not (observer.stopped or observer.osk_blocked or launcher.stopping.is_set())

    def show_keyboard_if_home():
        if keyboard_allowed() and launcher.confirmed_home() and keyboard_allowed():
            launcher.keyboard(True)

    def show_shell_keyboard():
        if (not observer.stopped and root.property("screenName") in ("program", "apps", "settings") and
                not root.property("oskBlocked") and root.property("homeWorkspace")):
            executor.submit(show_keyboard_if_home)

    root.showKeyboardRequested.connect(show_shell_keyboard)


def run_qt(config, screen, screenshot, fake_root=None, tone_override=None, settings_page='root', *,
           preview_pipewire=False):
    # Do this before Qt imports, threads, and any child process starts.
    ready = os.environ.pop("SKLO_SHELL_READY_FD", None)
    ready_fd = None
    if ready is not None:
        ready_fd = int(ready)
        if ready_fd < 3:
            raise ValueError("invalid shell readiness descriptor")
        os.set_inheritable(ready_fd, False)

    # The standalone screenshot uses an actual native-sized Qt render target,
    # independent of compositor scaling. No image enlargement after capture.
    if screenshot is not None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QT_QUICK_BACKEND"] = "software"
        os.environ["QT_SCALE_FACTOR"] = "1"
        os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
        os.environ.pop("QT_FONT_DPI", None)

    else:
        if "QT_QUICK_BACKEND" in os.environ:
            print(f"Рендер: QT_QUICK_BACKEND={os.environ['QT_QUICK_BACKEND']} (з оточення)",
                  file=sys.stderr)
        else:
            if config["renderer"] == "software":
                os.environ["QT_QUICK_BACKEND"] = "software"
            print(f"Рендер: {config['renderer']}", file=sys.stderr)

    try:
        from PySide6.QtCore import QObject, QTimer, QUrl, Qt, Signal, Slot
        from PySide6.QtGui import QGuiApplication, QFontDatabase
        from PySide6.QtQuick import QQuickView
        from polling import SourcePoller
        from settings_model import SettingsModel
        from desktop_runtime import DesktopRuntime
        from keyboard_bridge import attach_keyboard
    except ImportError as error:
        print(f"Помилка: потрібні PySide6 та Qt Quick: {error}", file=sys.stderr)
        return 1

    # Offscreen captures are explicit visual fixtures, not a way to launch
    # programs on the development machine.
    can_launch = screenshot is None and fake_root is None
    from shell_config_mode import load_external_keyboard, save_external_keyboard
    mode = config.get("external_keyboard", "squeekboard")
    keyboard_error = ""
    if can_launch:
        mode, keyboard_error = load_external_keyboard(Path.home(), mode)
        config = dict(config, external_keyboard=mode)
    config = migrate_file_apps(external_settings(config))
    user_dock = UserDock(installed_settings(config), builtin_tiles=TILES) if can_launch else None
    recent = None
    if can_launch:
        config = user_dock.effective()
        recent = RecentApps(user_dock.by_id, path=user_dock.path.with_name("recent.json"))
    if os.environ.get("QT_WAYLAND_SHELL_INTEGRATION") == "layer-shell":
        # KDE 6.3.4 uses per-window QML roles and rejects this global override.
        os.environ.pop("QT_WAYLAND_SHELL_INTEGRATION")
    app = QGuiApplication([sys.argv[0]])
    if config["font"].casefold() not in {f.casefold() for f in QFontDatabase.families()}:
        print(f"Помилка: шрифт {config['font']} не знайдено", file=sys.stderr)
        return 1
    sources = Sources(fake_root if fake_root is not None else Path("/"))
    from theme_preference import load_tone, save_tone
    saved_tone, tone_error = load_tone(Path.home(), config["tone"]) if can_launch else (config["tone"], "")
    from sun import SunClock
    sun = SunClock(fake_root if fake_root is not None else Path("/"))
    tone = Tone(tone_override or saved_tone, config["day_lux"], config["night_lux"], config["hold_s"])
    live = {"battery": {"state": "unknown", "percent": -1, "severity": "normal"},
            "wifi": {"state": "unknown", "arcs": 0}, "bluetooth": "absent",
            "bluetoothDevices": [], "bluetoothExtra": 0, "wifiBand": "",
            "tone": tone.mode if tone.mode != "auto" else "night"}
    view = QQuickView()
    view.setFlags(Qt.WindowType.FramelessWindowHint)
    view.setTitle("SKLO Pad OS")
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    from time_client import TimeClient
    save_keyboard = (lambda mode: save_external_keyboard(Path.home(), mode)) if can_launch else None
    settings_model = SettingsModel(view, fixture=not can_launch,
                                   external_keyboard_mode=config.get("external_keyboard", "squeekboard"),
                                   external_keyboard_save=save_keyboard,
                                   external_keyboard_error=keyboard_error,
                                   tone_mode=tone.mode, tone_error=tone_error, sun=sun,
                                   tone_save=((lambda mode: save_tone(Path.home(), mode))
                                              if can_launch and not tone_override else None),
                                   audio_enabled=None if can_launch else preview_pipewire,
                                   time_client=TimeClient() if can_launch else None,
                                   time_home=Path.home() if can_launch else None)
    def clock_reading():
        return clock_data(format24=settings_model.data["timePrefs"]["format24"])

    live.update(clock_reading())
    if can_launch:
        from calibration_model import CalibrationModel
        settings_model.attach_calibration(CalibrationModel(view))
    app.aboutToQuit.connect(settings_model.stop)
    runtime = DesktopRuntime(view) if can_launch else None
    if runtime is not None:
        runtime.sample.connect(settings_model.desktopSample)
        runtime.saved.connect(settings_model.iconsSaved)
        settings_model.saveIconsRequested.connect(runtime.saveRequested)
        runtime.gesturesSaved.connect(settings_model.gesturesSaved)
        settings_model.saveGesturesRequested.connect(runtime.saveGesturesRequested)
        settings_model.radioChanged.connect(runtime.refreshBluetooth)
        app.aboutToQuit.connect(runtime.stop)
    notifications = None
    if (can_launch and app.platformName().startswith("wayland") and
            os.environ.get("SKLO_NOTIFICATIONS") != "0"):
        from notification_bus import NotificationBus
        from notification_model import NotificationModel
        notifications = NotificationModel(NotificationBus(log=lambda msg: print(msg, file=sys.stderr)), view)
        app.aboutToQuit.connect(notifications.stop)
    # Only the real session may read/write personal program data or alert.
    program_model = None
    if can_launch:
        from programs_model import ProgramsModel
        from news_model import HELPER as NEWS_HELPER
        notify = (lambda summary, body: notifications.bus.submit_clock(
            summary, body, acknowledge=summary == "Календар")) if notifications is not None else None
        from files_model import PreviewProvider
        files_provider = PreviewProvider()
        view.engine().addImageProvider("sklo-files", files_provider)
        from time_client import WakeAdapter
        program_model = ProgramsModel(view, notify=notify, files_provider=files_provider, wake=WakeAdapter(),
                                      vault_screen_on=sources.screen_on if app.platformName().startswith("wayland") else lambda: True,
                                      vault_screen_generation=sources.screen_generation if app.platformName().startswith("wayland") else lambda:None,
                                      vault_can_open=lambda: screenshot_model is None or not screenshot_model.busy,
                                      capture_alarm_keys=settings_model.audioEnabled,
                                      reminder_notify=notifications.bus.submit_reminder if notifications is not None else None,
                                      calendar_notify=notifications.bus.submit_calendar if notifications is not None else None,
                                      news_helper=NEWS_HELPER)
        app.aboutToQuit.connect(program_model.stop)
    manager = None
    if can_launch or settings_page=="programs":
        from app_manager import AppManager
        manager = AppManager(view, config=user_dock.config if user_dock is not None else config,
                             tiles=TILES, programs=program_model, fixture=not can_launch)
        manager.syncDock(config)
        app.aboutToQuit.connect(manager.stop)
    screenshot_model = None
    if can_launch and app.platformName().startswith("wayland"):
        from screenshot_model import ScreenshotModel
        screenshot_model = ScreenshotModel(
            view, notify=(lambda summary, body: notifications.bus.submit(
                ("back-notify", summary, body))) if notifications is not None else None,
            audible=lambda: not settings_model.muted and settings_model.volume > 0,
            allowed=lambda: program_model is None or (not program_model.vault_active() and not program_model.ringing))
        app.aboutToQuit.connect(screenshot_model.stop)
    keyboard_bridge = attach_keyboard(view, home=Path.home() if can_launch else None)
    external_keyboard = None
    sklo_osk = config.get("external_keyboard", "squeekboard") == "sklo"
    if sklo_osk and can_launch and app.platformName().startswith("wayland"):
        from external_keyboard import ExternalKeyboard
        external_keyboard = ExternalKeyboard(view, log=lambda msg: print(msg, file=sys.stderr))
        app.aboutToQuit.connect(external_keyboard.stop)
    view.setInitialProperties({"settings": config, "screenName": screen, "live": live,
                               "keyboardBridge": keyboard_bridge, "externalKeyboard": external_keyboard,
                               "screenshotModel": screenshot_model,
                               "appManager": manager,
                               "programModel": program_model, "programTiles": list(TILES),
                               "iconSources": icon_sources(user_dock.config if user_dock is not None else config),
                               "notificationModel": notifications,
                               "settingsModel": settings_model, "settingsPage": settings_page,
                               "appMenus": app_menus(config, [], builtin_tiles=TILES),
                               "dockModel": decorated_dock(config, [], builtin_tiles=TILES, include_open=True,
                                                           recent_ids=list(recent.ids) if recent is not None else []),
                               "asyncAssets": screenshot is None})
    warnings = []

    def on_warnings(errors):
        for error in errors:
            message = error.toString()
            warnings.append(message)
            print(message, file=sys.stderr)

    view.engine().warnings.connect(on_warnings)
    if screenshot is not None:
        view.resize(1536, 2048)
    else:
        view.resize(view.screen().size())
    view.setSource(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    if view.status() != QQuickView.Status.Ready or view.rootObject() is None:
        if screenshot_model is not None: screenshot_model.stop()
        if manager is not None: manager.stop()
        if program_model is not None:
            program_model.stop()
        for error in view.errors():
            print(error.toString(), file=sys.stderr)
        print("Помилка: QML не завантажено", file=sys.stderr)
        return 1

    root = view.rootObject()
    if notifications is not None:
        notifications.start()
    layers = None
    if can_launch and app.platformName().startswith("wayland"):
        try:
            from layer_surfaces import create_layers
            layers = create_layers(view, app.platformName(), log=lambda msg: print(msg, file=sys.stderr))
        except Exception as error:
            print(f"Layer-shell: помилка запуску ({type(error).__name__}); звичайна оболонка",
                  file=sys.stderr)
    if external_keyboard is not None:
        if layers is None or not root.property("layered"):
            print("Системна клавіатура: layer-shell недоступний; поверніть Squeekboard у конфігурації",
                  file=sys.stderr)
        else:
            external_keyboard.start()
        def external_allowed():
            external_keyboard.set_allowed(bool(root.property("layered")) and
                                          not root.property("homeWorkspace") and
                                          not root.property("oskBlocked"))
            if not root.property("layered"):
                external_keyboard.stop()
        root.homeWorkspaceChanged.connect(external_allowed)
        root.oskBlockedChanged.connect(external_allowed)
        root.layeredChanged.connect(external_allowed)
        external_allowed()
    readers = {"battery": sources.battery, "wifi": sources.wifi}
    if not can_launch:
        readers["bluetooth"] = sources.bluetooth
    # «Авто» — за сходом і заходом сонця (рішення Андрія 06.12 і 18.12); датчик
    # світла лише тоді, коли невідомі ні місце, ні часовий пояс.
    readers["ambient_lux"] = sources.ambient_lux
    poller = SourcePoller(readers, view)
    app.aboutToQuit.connect(poller.stop)
    initial_pending = {name for name in readers if name != "ambient_lux" or (tone.mode == "auto" and sun.tone() is None)}

    def update(values):
        if any(live.get(k) != v for k, v in values.items()):
            live.update(values)
            root.setProperty("live", dict(live))

    settings_model.dataChanged.connect(lambda: update(clock_reading()))

    def received(name, value):
        if name == "ambient_lux":
            if tone.mode != "auto" or sun.tone() is None:
                update({"tone": tone.update(value)})
        else:
            update({name: value})
        initial_pending.discard(name)

    def source_failed(name, message):
        print(f"Помилка джерела ({name}): {message}", file=sys.stderr)
        if name == "ambient_lux":
            received(name, None)
        initial_pending.discard(name)

    poller.result.connect(received)
    poller.failed.connect(source_failed)
    poller.request(tuple(initial_pending))

    def auto_tone():
        value = sun.tone()
        if value is None:
            poller.request(("ambient_lux",))
        else:
            tone.current, tone.since = value, None
            update({"tone": value})

    def tone_changed(mode):
        tone.mode, tone.current, tone.since = mode, None, None
        if mode == "auto":
            sun.refresh()
            auto_tone()
        else:
            update({"tone": tone.update(None)})

    if tone.mode == "auto" and sun.tone() is not None:
        auto_tone()

    settings_model.toneModeChanged.connect(tone_changed)
    if runtime is not None:
        runtime.bluetoothDetails.connect(update)
        runtime.wifiBand.connect(lambda value: update({"wifiBand":value}))
        runtime.start()

    if screenshot is None:
        timers = []
        executor = None
        files_server = None
        if can_launch:
            from concurrent.futures import ThreadPoolExecutor
            from osk_block import OskBlock
            launcher = Launcher(layered=layers is not None, suppress_osk=True,
                                chrome_popups=config["chrome_popups"], system_osk=sklo_osk)
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sklo-launch")
            programs = {entry["app_id"]: entry for entry in config["apps"] + config["dock"]["apps"]
                        if entry["app_id"] not in BUILTIN_IDS}
            def notify_request(app_id, kind):
                root.setProperty("requesting", app_id if kind in ("open", "close") else "")
                root.setProperty("requestKind", kind)

            requests = LaunchRequests(launcher, executor, programs, notify_request)
            root.launchRequested.connect(requests.launch_requested)
            root.focusRequested.connect(requests.focus_requested)
            root.focusWindowRequested.connect(requests.focus_window_requested)
            root.quitRequested.connect(requests.quit_requested)
            root.forceRequested.connect(requests.force_requested)
            order = RunningOrder(programs, recent=recent)
            from window_observer import WindowObserver, RecentWriter
            recent_writer = RecentWriter(recent, executor, view)
            recent_ids = list(recent.ids)
            # Persist pruning of IDs removed from the installed catalog.
            executor.submit(recent.flush)
            from sway_ipc import watch_workspace_focus
            previous_ids = []
            previous_snapshot = {}
            previous_model = None
            previous_menus = None

            def refresh_dock():
                nonlocal previous_model, previous_menus
                menus = app_menus(config, previous_ids, previous_snapshot, builtin_tiles=TILES)
                if menus != previous_menus:
                    root.setProperty("appMenus", menus)
                    previous_menus = menus
                model = decorated_dock(config, previous_ids, previous_snapshot,
                                       builtin_tiles=TILES, include_open=True, recent_ids=recent_ids)
                if model != previous_model:
                    root.setProperty("dockModel", model)
                    previous_model = model

            def recent_saved(ids):
                nonlocal recent_ids
                recent_ids = ids
                refresh_dock()

            recent_writer.result.connect(recent_saved)
            program_model.opened.connect(recent_writer.note)
            root.forgetRecentRequested.connect(recent_writer.remove)

            def received_windows(ids):
                nonlocal previous_ids, previous_snapshot
                if ids is not None:
                    previous_ids = ids
                    previous_snapshot = launcher.snapshot
                    refresh_dock()
                # A failed observation is not evidence that windows vanished.
                # Keep the last known state; release only the transient request.
                if requests.launch_future is None or requests.launch_future.done():
                    root.setProperty("requesting", "")

            from window_observer import PinWriter
            pin_writer = PinWriter(user_dock, executor, view)

            def pins_saved(effective):
                nonlocal config
                config = effective
                manager.syncDock(config)
                refresh_dock()

            pin_writer.result.connect(pins_saved)
            root.pinRequested.connect(manager.requestPin)
            manager.pinRequested.connect(pin_writer.toggle)
            pin_writer.failed.connect(manager.pinFailed)

            def back_notice(summary, body):
                if notifications is None or not notifications.bus.submit(("back-notify", summary, body)):
                    print("Назад:", summary, body, file=sys.stderr)

            if external_keyboard is not None:
                from functools import partial
                workspace_watch = partial(watch_workspace_focus, external_focus=True)
            else:
                workspace_watch = watch_workspace_focus
            observer = WindowObserver(launcher, executor, requests, order, view,
                                      workspace_watch=workspace_watch, back_notice=back_notice,
                                      external_keyboard=external_keyboard)
            from switcher_controller import SwitcherController
            switcher = SwitcherController(root, settings_model, launcher, executor, programs, view)
            root.setProperty("switcherModel", switcher)
            osk_block = OskBlock()

            def publish_osk_block():
                blocked = root.property("oskBlocked")
                observer.osk_blocked = blocked
                if blocked:
                    observer.invalidate_external()
                try:
                    osk_block.set(blocked)
                except BlockingIOError:
                    # The external Menu script may be probing the lock.
                    QTimer.singleShot(20, view, publish_osk_block)
                except OSError as error:
                    print(f"Клавіатура: стан накладки недоступний: {error}", file=sys.stderr)

            root.oskBlockedChanged.connect(publish_osk_block)
            publish_osk_block()
            def power_changed(opened):
                if opened:
                    switcher.close_for_power()
                observer.show_power_menu(opened)
            settings_model.menuWorkspaceRequested.connect(power_changed)
            observer.switcher_requested.connect(lambda: switcher.toggle() if not program_model.ringing else None)
            observer.dock_requested.connect(root.showDockOverlay)
            observer.home_shortcut.connect(root.closeDockOverlay)
            observer.home_shortcut.connect(root.cancelDockSelection)
            root.dockHomeRequested.connect(observer.return_home_for_dock)
            observer.dock_home_ready.connect(root.dockHomeReady, Qt.ConnectionType.QueuedConnection)
            observer.home_shortcut.connect(switcher.close_for_home)
            observer.long_back_requested.connect(root.longBack)
            root.backHomeRequested.connect(observer.return_home_from_overlay)
            observer.result.connect(lambda _ids: switcher.refresh())
            app.aboutToQuit.connect(switcher.stop)
            root.hideKeyboardRequested.connect(observer.hide_keyboard)
            observer.home_arrived.connect(root.homeArrived, Qt.ConnectionType.QueuedConnection)
            observer.workspace_visible.connect(lambda name: root.setProperty("homeWorkspace", name == "дім"))
            if layers is not None:
                def layer_mode_changed():
                    if not observer.stopped and not root.property("layered"):
                        executor.submit(launcher.leave_layer_mode)
                root.layeredChanged.connect(layer_mode_changed)
            requests.completed = observer.operation_completed.emit
            observer.result.connect(received_windows)
            app.aboutToQuit.connect(observer.stop)
            observer.start()
            if app.platformName().startswith("wayland"):
                from files_open import OpenServer
                from threading import Event
                class FolderRequests(QObject):
                    requested = Signal(object)
                    def __init__(self,parent):
                        super().__init__(parent)
                        self.requested.connect(self.deliver,Qt.ConnectionType.QueuedConnection)
                    def submit(self,path):
                        done=Event()
                        result=[False]
                        self.requested.emit((path,done,result,time.monotonic()+1.5))
                        return done.wait(1.5) and result[0]
                    @Slot(object)
                    def deliver(self,req):
                        path,done,result,deadline=req
                        if time.monotonic()<deadline:
                            result[0]=bool(root.openExternalFolder(path))
                        done.set()
                folder_requests=FolderRequests(view)
                root.filesOpenFailed.connect(lambda:print("Файли: зовнішнє відкриття не завершено",file=sys.stderr))
                files_server=OpenServer(folder_requests.submit,log=lambda msg:print(msg,file=sys.stderr))
                try:
                    files_server.start()
                except (OSError,ValueError):
                    print("Файли: локальний канал відкриття недоступний",file=sys.stderr)
                    files_server=None

        # Single-shot aligned to the next wall-clock second; a minute
        # rollover and system clock change are reflected without accumulation.
        clock_timer = QTimer(view)
        clock_timer.setSingleShot(True)
        clock_timer.setTimerType(Qt.TimerType.PreciseTimer)
        def tick_clock():
            update(clock_reading())
            clock_timer.start(max(1, 1000 - (time.time_ns() // 1_000_000) % 1000))
        clock_timer.timeout.connect(tick_clock)
        tick_clock()
        timers.append(clock_timer)

        def poll(interval, fn):
            timer = QTimer(view)
            timer.setInterval(interval)
            timer.timeout.connect(fn)
            timer.start()
            timers.append(timer)

        poll(12000, lambda: poller.request(("battery", "wifi")))
        if not can_launch:
            poll(30000, lambda: poller.request(("bluetooth",)))
        poll(2000, lambda: tone.mode == "auto" and sun.tone() is None and poller.request(("ambient_lux",)))
        poll(20000, lambda: tone.mode == "auto" and sun.tone() is not None and auto_tone())
        # A fresh inherited pipe belongs to this supervised process only.
        # Report after Qt actually swaps its first frame, not after loading QML.
        if ready_fd is not None:
            def first_frame():
                nonlocal ready_fd
                if ready_fd is None:
                    return
                fd, ready_fd = ready_fd, None
                try:
                    os.write(fd, b"1")
                except OSError:
                    print("Shell readiness notification failed", file=sys.stderr)
                finally:
                    os.close(fd)
            view.frameSwapped.connect(first_frame, Qt.ConnectionType.QueuedConnection)
        view.showFullScreen()
        try:
            return app.exec()
        finally:
            if external_keyboard is not None:
                external_keyboard.stop()
            if files_server is not None: files_server.stop()
            if layers is not None:
                root.layeredChanged.disconnect(layer_mode_changed)
                layers.close()
            if screenshot_model is not None: screenshot_model.stop()
            if manager is not None: manager.stop()
            if program_model is not None:
                program_model.stop()
            if notifications is not None:
                notifications.stop()
            settings_model.stop()
            if runtime is not None: runtime.stop()
            poller.stop()
            if executor is not None:
                root.oskBlockedChanged.disconnect(publish_osk_block)
                osk_block.set(False)
                switcher.stop()
                observer.stop()
                launcher.stop()
                recent_writer.flush()
                executor.shutdown(wait=True, cancel_futures=True)

    # QML Image loads synchronously. Still wait for exposure/rendering, and
    # require all currently used SVGs ready before saving. Hidden resources
    # are intentionally unloaded.
    view.resize(1536, 2048)
    view.show()
    attempts = 0

    def capture():
        nonlocal attempts
        attempts += 1
        root = view.rootObject()
        assets = [obj for obj in root.findChildren(QObject) if obj.objectName() == "svgAsset"]
        icons = [obj for obj in root.findChildren(QObject) if obj.objectName() == "systemAppIcon"]
        if (initial_pending or not view.isExposed() or not assets
                or not all(obj.property("ready") for obj in assets)
                or any(obj.property("loading") for obj in icons)):
            if attempts < 50:
                QTimer.singleShot(100, capture)
                return
            print("Помилка: джерела, зображення або вікно не готові", file=sys.stderr)
            app.exit(1)
            return
        if warnings:
            print("Помилка: рендер має попередження QML", file=sys.stderr)
            app.exit(1)
            return
        image = view.grabWindow()
        if warnings:
            print("Помилка: рендер має попередження QML", file=sys.stderr)
            app.exit(1)
            return
        if image.isNull() or (image.width(), image.height()) != (1536, 2048):
            print(f"Помилка: отримано {image.width()}×{image.height()}, потрібно 1536×2048",
                  file=sys.stderr)
            app.exit(1)
            return
        if not image.save(str(screenshot), "PNG"):
            print(f"Помилка запису PNG: {screenshot}", file=sys.stderr)
            app.exit(1)
            return
        print(f"Знімок: {screenshot} (1536×2048, {screen})")
        app.exit(0)

    QTimer.singleShot(200, capture)
    try:
        return app.exec()
    finally:
        if manager is not None: manager.stop()
        settings_model.stop()
        poller.stop()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as error:
        print(f"Помилка налаштувань: {error}", file=sys.stderr)
        return 2
    if args.validate_only:
        print("Налаштування: OK")
        return 0
    if args.screenshot is not None:
        if args.screenshot.exists() or args.screenshot.is_symlink():
            print(f"Помилка: файл уже існує: {args.screenshot}", file=sys.stderr)
            return 2
        if not args.screenshot.parent.is_dir():
            print(f"Помилка: тека не існує: {args.screenshot.parent}", file=sys.stderr)
            return 2
    if args.fake_root is not None and not args.fake_root.is_dir():
        print("Помилка: --fake-root має бути наявною текою", file=sys.stderr)
        return 2
    if args.settings_page != "root" and (args.screen != "settings" or args.screenshot is None):
        print("Помилка: --settings-page лише для офлайн-знімка Налаштувань", file=sys.stderr)
        return 2
    if args.preview_pipewire and args.screenshot is None and args.fake_root is None:
        print("Помилка: --preview-pipewire потребує --screenshot або --fake-root", file=sys.stderr)
        return 2
    options = {"preview_pipewire": True} if args.preview_pipewire else {}
    return run_qt(config, args.screen, args.screenshot, args.fake_root, args.tone, args.settings_page,
                  **options)


if __name__ == "__main__":
    sys.exit(main())
