"""Kodi の UPnP 選択パスから既存の識別子を取り出す。"""
from dataclasses import dataclass
import re
from urllib.parse import unquote_plus, urlsplit


class SelectionError(ValueError):
    """UPnP の個別コンテンツを一意に指定できない。"""


def normalize_udn(value: str) -> str:
    """Kodi の UUID とデバイス記述の UDN の表記差を吸収する。"""
    if not isinstance(value, str):
        raise SelectionError("UDN の型が不正です。")
    value = value.strip().casefold().removeprefix("uuid:")
    if not value or not re.fullmatch(r"[a-z0-9_.-]+", value):
        raise SelectionError("UDN の形式が不正です。")
    return value


@dataclass(frozen=True)
class Selection:
    udn: str
    object_id: str


def parse_selection(path: str) -> Selection:
    """upnp://<UUID>/<CURL::Encode された ID>/ を一度だけ復号する。"""
    if not isinstance(path, str) or any(ord(c) < 32 or ord(c) == 127 for c in path):
        raise SelectionError("選択パスが不正です。")
    try:
        parts = urlsplit(path)
    except ValueError as exc:
        raise SelectionError("選択パスが不正です。") from exc
    if not path.lower().startswith("upnp://") or parts.scheme.lower() != "upnp" or not parts.netloc or parts.query or parts.fragment:
        raise SelectionError("Kodi の UPnP コンテンツを選択してください。")
    udn = normalize_udn(parts.netloc)
    encoded_id = parts.path.removeprefix("/").removesuffix("/")
    if not encoded_id or "/" in encoded_id or re.search(r"%(?![0-9a-fA-F]{2})", encoded_id):
        raise SelectionError("個別コンテンツの識別子が不正です。")
    try:
        # Kodi の CURL::Decode と同様、生の + は空白、%2B は +。
        # CURL::Encode は + を %2b に符号化する。二重復号しない。
        object_id = unquote_plus(encoded_id, encoding="utf-8", errors="strict")
    except UnicodeError as exc:
        raise SelectionError("コンテンツ識別子が不正です。") from exc
    if not object_id or any(ord(c) < 32 or ord(c) == 127 for c in object_id):
        raise SelectionError("コンテンツ識別子が不正です。")
    if object_id == "0":
        raise SelectionError("機器のルートではなく録画番組を選択してください。")
    return Selection(udn, object_id)
