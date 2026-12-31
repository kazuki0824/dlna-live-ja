"""管理者設定。接続先・許可範囲はリクエストから決定しない。"""
from dataclasses import dataclass
from ipaddress import IPv4Address, AddressValueError
from pathlib import Path
import re
from urllib.parse import urlsplit

from .selection import Selection, SelectionError, normalize_udn, parse_selection

ADDON_ID = "plugin.video.pydtcpip"
PLUGIN_ROOT = f"plugin://{ADDON_ID}/"
RESOURCE_PREFIX = "/pydtcpip/"


class ConfigError(ValueError):
    """利用者設定が不足・不正。"""


def parse_folder_path(path: str) -> tuple[str, Selection | None]:
    try:
        if not isinstance(path, str) or any(ord(c) < 32 or ord(c) == 127 for c in path):
            raise SelectionError("invalid path")
        p = urlsplit(path)
        if not path.startswith("upnp://") or p.scheme != "upnp" or not p.netloc or p.query or p.fragment:
            raise SelectionError("invalid path")
        udn = normalize_udn(p.netloc)
        if p.path in ("", "/", "/0", "/0/"):
            return udn, None
        return udn, parse_selection(path)
    except (ValueError, SelectionError) as exc:
        raise ConfigError("Kodi の UPnP 機器・フォルダーパスが不正です。") from exc


def _ipv4(value: str) -> str:
    try:
        ip = IPv4Address(value.strip())
    except AddressValueError as exc:
        raise ConfigError("IPv4 アドレスを指定してください。") from exc
    if ip.is_unspecified or ip.is_multicast or ip.is_link_local or ip == IPv4Address("255.255.255.255"):
        raise ConfigError("具体的なユニキャスト IPv4 アドレスを指定してください。")
    return str(ip)


def resource_host(value: str) -> str:
    """管理者が指定する公開用 IPv4 または DNS ホスト名。URL は受け付けない。"""
    host = value.strip().lower()
    if re.fullmatch(r"[0-9.]+", host):
        return _ipv4(host)
    host = host.removesuffix(".")
    if len(host) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        raise ConfigError("公開用ホスト名または IPv4 アドレスが不正です。")
    return host


@dataclass(frozen=True)
class Config:
    upnp_path: str
    source_udn: str
    bind_ip: str
    port: int
    credentials_dir: Path | None = None
    output_authorized: bool = False
    advertised_host: str | None = None

    @property
    def resource_root(self) -> str:
        return f"http://{self.advertised_host or self.bind_ip}:{self.port}{RESOURCE_PREFIX}"

    @classmethod
    def from_addon(cls, addon, translate_path=lambda x: x):
        path = addon.getSetting("upnp_path").strip()
        udn = ""
        if path:
            udn, folder = parse_folder_path(path)
            from .uris import native_path
            path = native_path(udn, folder.object_id if folder else None)
        bind = _ipv4(addon.getSetting("bind_ip"))
        advertised = addon.getSetting("advertised_host").strip()
        advertised = resource_host(advertised) if advertised else None
        try:
            port = int(addon.getSetting("port"))
        except ValueError as exc:
            raise ConfigError("HTTP ポートが不正です。") from exc
        if not 1024 <= port <= 65535:
            raise ConfigError("HTTP ポートは 1024～65535 の範囲で指定してください。")
        credentials = addon.getSetting("credentials_dir").strip()
        credentials_dir = Path(translate_path(credentials)).expanduser() if credentials else None
        if credentials_dir is not None and not credentials_dir.is_absolute():
            raise ConfigError("pydtcpip のデータディレクトリは絶対パスで指定してください。")
        return cls(path, udn, bind, port, credentials_dir,
                   addon.getSetting("output_authorized") == "true", advertised)
