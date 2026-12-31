"""認可された既存ライブラリ利用の境界。資格情報の取得・生成は行わない。"""
import logging

from .metadata import load_dependency
from .errors import PlaybackError

_LOGGER = logging.getLogger(__name__)

# Only event types, never event payloads or peer/credential fields.
_MILESTONES = {
    "media_info_received", "authentication_started", "peer_certificate_verified",
    "authentication_completed", "transfer_started", "transfer_received",
}


def _on_event(event):
    if event.type in _MILESTONES:
        _LOGGER.info("Playback upstream event=%s", event.type)


def make_source(resource, *, library=None, store=None):
    """選択済み録画を既存の視聴 API で受信する。Move は使用しない。"""
    api = library if library is not None else load_dependency()
    if resource is None or not resource.protocol_info.is_dtcp:
        raise PlaybackError("対応する原画質の視聴用リソースがありません。")

    # 開発環境で正当に利用を許可された資格情報が既に構成済みであることが前提。
    # 資格情報の入手・抽出・変換・配布を行わない。再生要求前に検査する。
    try:
        device_store = store if store is not None else api.DeviceStore()
        _LOGGER.info("Playback loading credentials")
        credentials = device_store.load_credentials()
        _LOGGER.info("Playback credentials validated")
        srm = device_store.load_srm()
    except (OSError, ValueError, api.PyDTCPIPError) as exc:
        raise PlaybackError("認可された機器資格情報を読み込めません。") from exc

    async def source(on_data):
        try:
            async with api.DTCPClient(credentials, srm=srm, on_srm_update=device_store.save_srm) as client:
                return await client.stream(resource, on_data, on_event=_on_event)
        except (OSError, TimeoutError, api.PyDTCPIPError) as exc:
            raise PlaybackError("録画の視聴用受信に失敗しました。") from exc
    return source
