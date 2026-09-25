"""Configuration: a TOML file, overridden field by field by NCCAL_* environment variables.

Lookup order for the file: --config, then $NCCAL_CONFIG, then ~/.config/nccal/config.toml.
The password is never taken from the command line; it comes from NCCAL_PASSWORD, from
`password` in the file, or from the stdout of `password_cmd` (e.g. `pass show nextcloud`).
"""
from __future__ import annotations

import os
import shlex
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "nccal" / "config.toml"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Policy:
    """Which calendars the tool may read and write, by display name.

    `read = ["*"]` means every calendar except the hidden ones. Hidden calendars are never
    read, listed or written, even when they match "*". A calendar must be readable to be
    writable, so `write` is implicitly added to `read`.
    """

    read: frozenset[str] = frozenset({"*"})
    write: frozenset[str] = frozenset()
    hide: frozenset[str] = frozenset()

    def can_read(self, name: str) -> bool:
        if name in self.hide:
            return False
        return "*" in self.read or name in self.read or name in self.write

    def can_write(self, name: str) -> bool:
        return name not in self.hide and name in self.write


@dataclass(frozen=True)
class Config:
    url: str
    username: str
    password: str = field(repr=False)
    timezone: ZoneInfo
    policy: Policy


def _names(value) -> frozenset[str]:
    if value is None:
        return frozenset()
    if isinstance(value, str):
        value = [v for v in (p.strip() for p in value.split(",")) if v]
    return frozenset(value)


def load(path: str | os.PathLike | None = None) -> Config:
    file = Path(path or os.environ.get("NCCAL_CONFIG") or DEFAULT_PATH).expanduser()
    data: dict = {}
    if file.exists():
        if file.stat().st_mode & 0o077 and "password" in file.read_text():
            raise ConfigError(f"{file} contains a password but is readable by others; chmod 600 it")
        data = tomllib.loads(file.read_text())
    cals = data.get("calendars", {})

    url = os.environ.get("NCCAL_URL", data.get("url", ""))
    username = os.environ.get("NCCAL_USERNAME", data.get("username", ""))
    password = os.environ.get("NCCAL_PASSWORD") or data.get("password", "")
    password_cmd = os.environ.get("NCCAL_PASSWORD_CMD", data.get("password_cmd", ""))
    if not password and password_cmd:
        try:
            password = subprocess.run(shlex.split(password_cmd), check=True, capture_output=True,
                                      text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError) as e:
            raise ConfigError(f"password_cmd failed: {e}") from e
    tz = os.environ.get("NCCAL_TIMEZONE", data.get("timezone", "UTC"))

    missing = [k for k, v in (("url", url), ("username", username), ("password", password)) if not v]
    if missing:
        raise ConfigError(f"missing {', '.join(missing)} (config file {file} or NCCAL_* env vars)")

    policy = Policy(
        read=_names(os.environ.get("NCCAL_READ", cals.get("read", ["*"]))),
        write=_names(os.environ.get("NCCAL_WRITE", cals.get("write", []))),
        hide=_names(os.environ.get("NCCAL_HIDE", cals.get("hide", []))),
    )
    try:
        zone = ZoneInfo(tz)
    except Exception as e:
        raise ConfigError(f"unknown timezone {tz!r}") from e
    return Config(url=url.rstrip("/"), username=username, password=password, timezone=zone, policy=policy)
