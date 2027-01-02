"""Kodi の ID を損なわず、HTTP リソースに接続する。"""
import base64
import binascii
import re
from decimal import Decimal

from .config import PLUGIN_ROOT, Config
from .selection import Selection, SelectionError, normalize_udn

MAX_ID_BYTES = 1024


def encode_id(value: str) -> str:
    raw = value.encode("utf-8")
    if not raw or len(raw) > MAX_ID_BYTES or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise SelectionError("コンテンツ ID が不正です。")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_id(token: str, *, allow_root=False) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,1366}", token):
        raise SelectionError("コンテンツ ID が不正です。")
    try:
        value = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True).decode("utf-8")
        if encode_id(value) != token or (value == "0" and not allow_root):
            raise SelectionError("コンテンツ ID が不正です。")
        return value
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise SelectionError("コンテンツ ID が不正です。") from exc


def folder_uri(selection: Selection) -> str:
    return PLUGIN_ROOT + "browse/" + selection.udn + "/" + encode_id(selection.object_id) + "/"


def requested_folder(url: str) -> Selection | None:
    if url.rstrip("/") == PLUGIN_ROOT.rstrip("/"):
        return None
    if not url.startswith(PLUGIN_ROOT + "browse/"):
        raise SelectionError("提供フォルダーの URI が不正です。")
    token = url.removeprefix(PLUGIN_ROOT + "browse/").removesuffix("/")
    udn, sep, token = token.partition("/")
    if not sep or normalize_udn(udn) != udn:
        raise SelectionError("提供対象機器が一致しません。")
    return Selection(udn, decode_id(token, allow_root=True))


# A finite VOD playlist must declare the reported duration; do not invent it.
def reported_duration(value: str | None) -> Decimal | None:
    if not isinstance(value, str) or not value:
        return None
    match = re.fullmatch(r"([0-9]{1,8}):([0-5]?[0-9]):([0-5]?[0-9](?:\.[0-9]{1,6})?)", value)
    if match is None:
        return None
    hours, minutes, seconds = match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + Decimal(seconds)
    return duration if 0 < duration <= 2**31 - 1 else None


def reported_size(value) -> int | None:
    return value if type(value) is int and 0 < value <= 2**63 - 1 else None


def recording_uri(config: Config, selection: Selection, duration: Decimal | None,
                  cleartext_size: int | None) -> str:
    if normalize_udn(selection.udn) != selection.udn or selection.object_id == "0":
        raise SelectionError("提供対象機器が一致しません。")
    root = config.resource_root + "recording/" + selection.udn + "." + encode_id(selection.object_id) + "/"
    if reported_size(cleartext_size) is not None:
        return root + "stream.ts"
    return root + (format(duration, "f") if duration else "live") + "/index.m3u8"


def resource_selection(token: str) -> Selection:
    udn, sep, content = token.rpartition(".")
    if not sep or normalize_udn(udn) != udn:
        raise SelectionError("提供対象機器が一致しません。")
    return Selection(udn, decode_id(content))
