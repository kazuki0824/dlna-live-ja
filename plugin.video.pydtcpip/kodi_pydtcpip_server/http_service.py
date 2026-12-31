"""Kodi DMS が公開する HTTP リソースの提供。UPnP サーバーは実装しない。"""
import asyncio
from collections.abc import Callable
import logging

from aiohttp import web

from .config import Config, RESOURCE_PREFIX
from .errors import PlaybackError
from .metadata import load_dependency, resolve_recording
from .selection import SelectionError
from .source import make_source
from .uris import resource_selection

_LOGGER = logging.getLogger(__name__)

# TS と M2TS の順方向再生用。シーク能力や長さを捏造しない。
MEDIA_HEADERS = {
    "Content-Type": "video/mp2t",
    "Accept-Ranges": "none",
    "Cache-Control": "no-store",
}


def source_for(config: Config, recording):
    api = load_dependency()
    store = api.DeviceStore(data_dir=config.credentials_dir) if config.credentials_dir else api.DeviceStore()
    return make_source(recording, library=api, store=store)


def _check_range(request):
    # Kodi/FFmpeg が初回接続に bytes=0- を付ける場合、200 の全体応答で開始できる。
    # 非ゼロ・末尾・有限範囲・複数範囲の要求は未対応。206 を偽装しない。
    if request.headers.get("Range") not in (None, "bytes=0-"):
        raise web.HTTPRequestRangeNotSatisfiable(headers={"Accept-Ranges": "none"})
    if request.headers.get("TimeSeekRange.dlna.org") is not None:
        raise web.HTTPNotAcceptable(text="Time seek is not implemented.")


class RecordingService:
    def __init__(self, config: Config, *, resolve=resolve_recording,
                 source_factory=source_for, startup_timeout: float = 60.0,
                 write_timeout: float = 30.0):
        self.config = config
        self.resolve = resolve
        self.source_factory = source_factory
        self.startup_timeout = startup_timeout
        self.write_timeout = write_timeout
        self._active = False

    def application(self) -> web.Application:
        app = web.Application()
        app.router.add_get(RESOURCE_PREFIX + "recording/{token}/{filename}", self.handle)
        # ルートは Kodi で HTTP ソース共有許可を設定するためのもの。
        # 一覧は plugin source から提供し、ここでは独自 HTTP 一覧を二重実装しない。
        app.router.add_get(RESOURCE_PREFIX, self.root)
        return app

    async def root(self, request):
        return web.Response(text="<html><body>Recording resources; use Kodi video add-on for browsing.</body></html>",
                            content_type="text/html", headers={"Cache-Control": "no-store"})

    async def handle(self, request):
        filename = request.match_info["filename"]
        if not filename.endswith(".ts") or len(filename) > 80 or any(c in filename for c in "/\\\x00\r\n"):
            raise web.HTTPNotFound()
        try:
            selection = resource_selection(self.config, request.match_info["token"])
        except SelectionError:
            raise web.HTTPNotFound() from None
        _check_range(request)
        if request.method == "HEAD":
            # Kodi の BrowseMetadata/Exists 用。機器の認証や受信開始は行わない。
            return web.Response(status=200, headers=MEDIA_HEADERS)
        if not self.config.output_authorized:
            raise web.HTTPServiceUnavailable(text="Output is disabled.")
        if self._active:
            raise web.HTTPServiceUnavailable(text="Another playback session is active.", headers={"Retry-After": "2"})
        self._active = True
        response = web.StreamResponse(status=200, headers=MEDIA_HEADERS)
        response.force_close()
        sent = 0
        try:
            # 初回チャンクまでは有限時間。長尺録画全体には総時間制限を付けない。
            async with asyncio.timeout(self.startup_timeout) as initial_deadline:
                selected = await self.resolve(selection)
                source = self.source_factory(self.config, selected)

                async def on_data(data: bytes):
                    nonlocal sent
                    if not isinstance(data, bytes):
                        raise PlaybackError("Invalid media data.")
                    if not data:
                        return
                    if not response.prepared:
                        await response.prepare(request)
                        initial_deadline.reschedule(None)
                    # 受信 callback に逆圧を返す。中間ファイルや無制限キューを作らない。
                    for pos in range(0, len(data), 65536):
                        chunk = data[pos:pos + 65536]
                        async with asyncio.timeout(self.write_timeout):
                            await response.write(chunk)
                        sent += len(chunk)
                        await asyncio.sleep(0)

                result = await source(on_data)
            if not sent or result != sent:
                raise PlaybackError("Incomplete media transfer.")
            async with asyncio.timeout(self.write_timeout):
                await response.write_eof()
            return response
        except asyncio.CancelledError:
            # handler_cancellation によりクライアント切断・Kodi 終了で上流の async context も解放。
            raise
        except Exception:
            _LOGGER.warning("Recording playback failed (no device URL, credentials or content logged)")
            if not response.prepared:
                raise web.HTTPBadGateway(text="Recording is unavailable.") from None
            # 途中失敗を正常な chunked EOF として伝えない。
            transport = request.transport
            if transport is not None:
                transport.abort()
            return response
        finally:
            self._active = False


async def start(config: Config, **kwargs):
    """サービスを 1 インターフェースで起動し、停止用 runner を返す。"""
    app = RecordingService(config, **kwargs).application()
    runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=2.0)
    try:
        await runner.setup()
        await web.TCPSite(runner, config.bind_ip, config.port).start()
        return runner
    except BaseException:
        await runner.cleanup()
        raise
