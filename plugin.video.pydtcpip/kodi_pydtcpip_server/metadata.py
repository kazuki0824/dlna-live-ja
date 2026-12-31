"""選択された1件に限定し、pydtcpip の既存 API で不足情報を補う。"""
import asyncio
from typing import Any
from dataclasses import dataclass
from importlib import import_module

from .selection import Selection, SelectionError, normalize_udn


class LookupErrorBase(RuntimeError):
    """メタデータ補完に失敗した。"""


class DependencyUnavailable(LookupErrorBase):
    """必要な依存ライブラリが実行環境にない。"""


@dataclass(frozen=True)
class RecordingInfo:
    title: str
    device_name: str
    duration: str | None
    has_dtcp_resource: bool
    has_original_resource: bool


@dataclass(frozen=True)
class ResolvedRecording:
    info: RecordingInfo
    resource: Any


def load_dependency():
    """依存宣言は pyproject.toml のみ。導入・更新処理は持たない。"""
    try:
        return import_module("pydtcpip")
    except (ImportError, SyntaxError, OSError) as exc:
        raise DependencyUnavailable("pydtcpip を現在の Kodi Python 環境で読み込めません。") from exc


def is_recorded_video(item):
    media_class = item.upnp_class.casefold()
    if media_class.startswith("object.item.videoitem.videobroadcast"):
        return False
    if media_class == "object.item.videoitem" or media_class.startswith("object.item.videoitem."):
        return True
    # Some devices provide a generic item class; use their declared protected video format.
    if media_class not in ("", "object.item"):
        return False
    resource = item.original_resource
    return resource is not None and any(
        key.casefold() == "contentformat" and value.casefold().startswith("video/")
        for key, value in resource.protocol_info.content_type_parameters.items())


async def resolve_recording(selection: Selection, *, library=None) -> ResolvedRecording:
    """既存 UPnP 選択の UDN と object ID を照合し、BrowseMetadata のみ実行する。"""
    api = library if library is not None else load_dependency()
    try:
        async with asyncio.timeout(20):
            async with api.DLNAClient(timeout=8.0) as client:
                # Kodi の公開 API が Device Description URL を返さないため、
                # 選択済み UDN の照合に限って依存ライブラリの探索を利用する。
                servers = await client.discover(timeout=3.0)
                matches = []
                for server in servers:
                    try:
                        udn = normalize_udn(server.description.udn)
                    except SelectionError:
                        continue
                    if udn == selection.udn:
                        matches.append(server)
                if len(matches) != 1:
                    raise LookupErrorBase("選択した機器を一意に照合できません。")
                server = matches[0]
                item = await server.get_metadata(selection.object_id)
                if not isinstance(item, api.Recording):
                    raise LookupErrorBase("選択対象は録画番組ではありません。")
                if item.id != selection.object_id:
                    raise LookupErrorBase("選択したコンテンツの識別子と応答が一致しません。")
                if not is_recorded_video(item):
                    raise LookupErrorBase("選択対象は録画映像ではありません。")
                original = item.original_resource
                info = RecordingInfo(
                    title=item.title,
                    device_name=server.description.friendly_name,
                    duration=item.duration,
                    has_dtcp_resource=any(res.protocol_info.is_dtcp for res in item.resources),
                    has_original_resource=original is not None,
                )
                return ResolvedRecording(info, original)
    except TimeoutError as exc:
        raise LookupErrorBase("録画情報の取得がタイムアウトしました。") from exc
    except api.PyDTCPIPError as exc:
        # 機器の URL や通信内容を UI/ログに展開しない。
        raise LookupErrorBase("DLNA 機器から録画情報を取得できませんでした。") from exc


async def lookup_recording(selection: Selection, *, library=None) -> RecordingInfo:
    """従来のメタデータ参照用 API。"""
    return (await resolve_recording(selection, library=library)).info
