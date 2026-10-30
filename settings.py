from __future__ import annotations

from typing import Any, TypedDict, TYPE_CHECKING

from yarl import URL

from utils import json_load, json_save
from constants import SETTINGS_PATH, DEFAULT_LANG, PriorityMode

if TYPE_CHECKING:
    from main import ParsedArgs


class SettingsFile(TypedDict):
    proxy: URL
    language: str
    dark_mode: bool
    exclude: set[str]
    priority: list[str]
    autostart_tray: bool
    connection_quality: int
    tray_notifications: bool
    enable_badges_emotes: bool
    available_drops_check: bool
    priority_mode: PriorityMode
    window_geometry: str
    pinned_channels: list[str]
    blocked_channels: list[str]
    quiet_hours_enabled: bool
    quiet_hours_start: str
    quiet_hours_end: str
    sound_on_claim: bool
    boosted_games: list[str]
    force_watch_games: list[str]
    disable_special_games: bool


default_settings: SettingsFile = {
    "proxy": URL(),
    "priority": [],
    "exclude": set(),
    "dark_mode": False,
    "autostart_tray": False,
    "connection_quality": 1,
    "language": DEFAULT_LANG,
    "tray_notifications": True,
    "enable_badges_emotes": False,
    "available_drops_check": False,
    "priority_mode": PriorityMode.PRIORITY_ONLY,
    "window_geometry": "",
    "pinned_channels": [],
    "blocked_channels": [],
    "quiet_hours_enabled": False,
    "quiet_hours_start": "23:00",
    "quiet_hours_end": "07:00",
    "sound_on_claim": False,
    "boosted_games": [],
    "force_watch_games": [],
    "disable_special_games": False,
}


class Settings:
    # from args
    log: bool
    tray: bool
    dump: bool
    # args properties
    debug_ws: int
    debug_gql: int
    logging_level: int
    # from settings file
    proxy: URL
    language: str
    dark_mode: bool
    exclude: set[str]
    priority: list[str]
    autostart_tray: bool
    connection_quality: int
    tray_notifications: bool
    enable_badges_emotes: bool
    available_drops_check: bool
    priority_mode: PriorityMode
    window_geometry: str
    pinned_channels: list[str]
    blocked_channels: list[str]
    quiet_hours_enabled: bool
    quiet_hours_start: str
    quiet_hours_end: str
    sound_on_claim: bool
    boosted_games: list[str]
    force_watch_games: list[str]
    disable_special_games: bool

    PASSTHROUGH = ("_settings", "_args", "_altered")

    def __init__(self, args: ParsedArgs):
        self._settings: SettingsFile = json_load(SETTINGS_PATH, default_settings)
        self._args: ParsedArgs = args
        self._altered: bool = False

    # default logic of reading settings is to check args first, then the settings file
    def __getattr__(self, name: str, /) -> Any:
        if name in self.PASSTHROUGH:
            # passthrough
            return getattr(super(), name)
        elif hasattr(self._args, name):
            return getattr(self._args, name)
        elif name in self._settings:
            return self._settings[name]  # type: ignore[literal-required]
        return getattr(super(), name)

    def __setattr__(self, name: str, value: Any, /) -> None:
        if name in self.PASSTHROUGH:
            # passthrough
            return super().__setattr__(name, value)
        elif name in self._settings:
            self._settings[name] = value  # type: ignore[literal-required]
            self._altered = True
            return
        raise TypeError(f"{name} is missing a custom setter")

    def __delattr__(self, name: str, /) -> None:
        raise RuntimeError("settings can't be deleted")

    def alter(self) -> None:
        self._altered = True

    def in_quiet_hours(self) -> bool:
        """Check if current time is within quiet hours."""
        if not self.quiet_hours_enabled:
            return False
        from datetime import datetime
        now = datetime.now()
        try:
            start_h, start_m = map(int, self.quiet_hours_start.split(":"))
            end_h, end_m = map(int, self.quiet_hours_end.split(":"))
        except (ValueError, AttributeError):
            return False
        current_mins = now.hour * 60 + now.minute
        start_mins = start_h * 60 + start_m
        end_mins = end_h * 60 + end_m
        if start_mins <= end_mins:
            return start_mins <= current_mins < end_mins
        else:
            # crosses midnight (e.g. 23:00 - 07:00)
            return current_mins >= start_mins or current_mins < end_mins

    def save(self, *, force: bool = False) -> None:
        if self._altered or force:
            json_save(SETTINGS_PATH, self._settings, sort=True)
