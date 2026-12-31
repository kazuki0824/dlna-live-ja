"""Kodi の ID を損なわず、HTTP リソースに接続する。"""
import base64
import binascii
import re
from urllib.parse import quote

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


def _filename(title: str) -> str:
    # ID は別セグメントに保持。題名は表示補助であり識別・認証には使わない。
    title = re.sub(r"[\x00-\x1f\x7f/\\?#|:;%]", "_", title).strip(" .")
    # Kodi ServeFile の /.. 検査にも抵触しないようにする。
    title = title.replace("..", "_")[:60] or "recording"
    return quote(title, safe="-_.~") + ".ts"


def recording_uri(config: Config, selection: Selection, title: str) -> str:
    if normalize_udn(selection.udn) != selection.udn or selection.object_id == "0":
        raise SelectionError("提供対象機器が一致しません。")
    return config.resource_root + "recording/" + selection.udn + "." + encode_id(selection.object_id) + "/" + _filename(title)


def resource_selection(token: str) -> Selection:
    udn, sep, content = token.rpartition(".")
    if not sep or normalize_udn(udn) != udn:
        raise SelectionError("提供対象機器が一致しません。")
    return Selection(udn, decode_id(content))
