"""録画機器とコンテンツの識別子。"""
from dataclasses import dataclass
import re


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
