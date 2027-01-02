"""Kodi DMS が公開する HTTP リソースの提供。UPnP サーバーは実装しない。"""
import asyncio
import logging
import re
import time
from decimal import Decimal, ROUND_CEILING

from aiohttp import web

from .config import Config, RESOURCE_PREFIX
from .errors import PlaybackError, error_details
from .metadata import load_dependency, resolve_recording
from .selection import SelectionError
from .source import make_source
from .uris import resource_selection, reported_size
from .live_hls import LiveHLS, IDLE_TIMEOUT, PLAYLIST_TYPE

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
        self._session = asyncio.Lock()
        self._live_lock = asyncio.Lock()
        self._live = None

    def application(self) -> web.Application:
        app = web.Application()
        app.router.add_get(RESOURCE_PREFIX + "recording/{token}/{duration}/index.m3u8", self.manifest)
        app.router.add_get(RESOURCE_PREFIX + "recording/{token}/live/{session}/{filename}", self.live_segment)
        app.cleanup_ctx.append(self.live_lifecycle)
        app.router.add_get(RESOURCE_PREFIX + "recording/{token}/{filename}", self.handle)
        # ルートは Kodi で HTTP ソース共有許可を設定するためのもの。
        # 一覧は plugin source から提供し、ここでは独自 HTTP 一覧を二重実装しない。
        app.router.add_get(RESOURCE_PREFIX, self.root)
        return app

    async def root(self, request):
        return web.Response(text="<html><body>Recording resources; use Kodi video add-on for browsing.</body></html>",
                            content_type="text/html", headers={"Cache-Control": "no-store"})

    async def manifest(self, request):
        token = request.match_info["token"]
        value = request.match_info["duration"]
        try:
            selection = resource_selection(token)
        except SelectionError:
            raise web.HTTPNotFound() from None
        if value == "live":
            if request.method == "HEAD":
                return web.Response(status=200, headers={"Content-Type": PLAYLIST_TYPE, "Cache-Control": "no-store"})
            async with self._live_lock:
                live = self._live
                if live is not None and (live.token != token or live.final_requested or live.failed):
                    await self.close_live()
                    live = None
                if live is None:
                    live = self._live = LiveHLS(token, selection, self.config.resource_root,
                                                self._session, self.resolve,
                                                lambda resource: self.source_factory(self.config, resource))
                live.touch()
            body = await live.playlist()
            return web.Response(text=body, content_type=PLAYLIST_TYPE,
                                headers={"Cache-Control": "no-store"})
        if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,6})?", value):
            raise web.HTTPNotFound()
        duration = Decimal(value)
        if not 0 < duration <= 2**31 - 1:
            raise web.HTTPNotFound()
        # DMS proxies only this small, known-length representation. Use the
        # configured server address, never the client-supplied Host header.
        ts = self.config.resource_root + "recording/" + token + "/stream.ts"
        target = duration.to_integral_value(rounding=ROUND_CEILING)
        body = (f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{target}\n"
                f"#EXT-X-MEDIA-SEQUENCE:0\n#EXT-X-PLAYLIST-TYPE:VOD\n"
                f"#EXTINF:{value},\n{ts}\n#EXT-X-ENDLIST\n")
        return web.Response(text=body, content_type=PLAYLIST_TYPE,
                            headers={"Cache-Control": "no-store"})

    async def live_segment(self, request):
        live = self._live
        if live is None or live.token != request.match_info["token"] or live.id != request.match_info["session"]:
            raise web.HTTPNotFound()
        return live.segment(request.match_info["filename"], request.method)

    async def close_live(self):
        if self._live is not None:
            live, self._live = self._live, None
            await live.close()

    async def live_lifecycle(self, app):
        async def expire():
            while True:
                await asyncio.sleep(1)
                async with self._live_lock:
                    if self._live is not None and time.monotonic() - self._live.last_access > IDLE_TIMEOUT:
                        await self.close_live()

        task = asyncio.create_task(expire())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await self.close_live()

    async def handle(self, request):
        _LOGGER.info("Playback request method=%s", request.method)
        filename = request.match_info["filename"]
        if not filename.endswith(".ts") or len(filename) > 80 or any(c in filename for c in "/\\\x00\r\n"):
            _LOGGER.warning("Playback rejected status=404 reason=invalid_filename")
            raise web.HTTPNotFound()
        try:
            selection = resource_selection(request.match_info["token"])
        except SelectionError:
            _LOGGER.warning("Playback rejected status=404 reason=invalid_selection")
            raise web.HTTPNotFound() from None
        try:
            _check_range(request)
        except web.HTTPException as exc:
            _LOGGER.warning("Playback rejected status=%d reason=unsupported_seek", exc.status)
            raise
        if request.method == "HEAD":
            # Kodi の BrowseMetadata/Exists 用。録画一覧の各項目で再探索しない。
            # 長さの照会を省く HEAD では Content-Length を捏造しない。
            _LOGGER.info("Playback HEAD status=200")
            return web.Response(status=200, headers=MEDIA_HEADERS)
        # Starting a different playback releases a previous rolling HLS session.
        async with self._live_lock:
            await self.close_live()
        # Kodi may cancel an initial probe and immediately open the stream again.
        # Wait briefly for the cancelled upstream context to finish; never run two
        # upstream transfers concurrently.
        try:
            async with asyncio.timeout(2):
                await self._session.acquire()
        except TimeoutError:
            _LOGGER.warning("Playback rejected status=503 reason=session_active")
            raise web.HTTPServiceUnavailable(text="Another playback session is active.", headers={"Retry-After": "2"}) from None
        response = web.StreamResponse(status=200, headers=MEDIA_HEADERS)
        response.force_close()
        sent = 0
        stage = "metadata"
        try:
            # 初回チャンクまでは有限時間。長尺録画全体には総時間制限を付けない。
            async with asyncio.timeout(self.startup_timeout) as initial_deadline:
                selected = await self.resolve(selection)
                stage = "source_setup"
                # Resource.cleartext_size は DLNA の復号後サイズ。res@size は暗号化
                # HTTP 本体のサイズであり転用しない。長さが正確に分かる場合だけ通知。
                expected = reported_size(selected.cleartext_size)
                if expected is not None:
                    response.content_length = expected
                _LOGGER.info("Playback metadata resolved content_length=%s",
                             expected if expected is not None else "unknown")
                source = self.source_factory(self.config, selected)
                stage = "upstream_stream"

                async def on_data(data: bytes):
                    nonlocal sent, stage
                    if not isinstance(data, bytes):
                        raise PlaybackError("Invalid media data.")
                    if not data:
                        return
                    stage = "downstream_write"
                    if expected is not None and sent + len(data) > expected:
                        _LOGGER.warning("Playback length exceeded expected_bytes=%d bytes_received=%d",
                                        expected, sent + len(data))
                        raise PlaybackError("Media exceeds reported content length.")
                    if not response.prepared:
                        await response.prepare(request)
                        initial_deadline.reschedule(None)
                    # 受信 callback に逆圧を返す。中間ファイルや無制限キューを作らない。
                    for pos in range(0, len(data), 65536):
                        chunk = data[pos:pos + 65536]
                        async with asyncio.timeout(self.write_timeout):
                            await response.write(chunk)
                        if sent == 0:
                            _LOGGER.info("Playback first data status=200")
                        sent += len(chunk)
                        await asyncio.sleep(0)
                    stage = "upstream_stream"

                result = await source(on_data)
            stage = "transfer_completion"
            if not sent or result != sent or (expected is not None and sent != expected):
                _LOGGER.warning("Playback incomplete transfer bytes_sent=%d expected_bytes=%s",
                                sent, expected if expected is not None else "unknown")
                raise PlaybackError("Incomplete media transfer.")
            async with asyncio.timeout(self.write_timeout):
                await response.write_eof()
            _LOGGER.info("Playback completed bytes_sent=%d", sent)
            return response
        except asyncio.CancelledError:
            # handler_cancellation によりクライアント切断・Kodi 終了で上流の async context も解放。
            _LOGGER.info("Playback cancelled stage=%s bytes_sent=%d", stage, sent)
            raise
        except Exception as exc:
            _LOGGER.warning("Playback failed stage=%s status=%s bytes_sent=%d error=%s",
                            stage, "aborted" if response.prepared else "502", sent, error_details(exc))
            if not response.prepared:
                raise web.HTTPBadGateway(text="Recording is unavailable.") from None
            # 途中失敗を正常な chunked EOF として伝えない。
            transport = request.transport
            if transport is not None:
                transport.abort()
            return response
        finally:
            self._session.release()


async def start(config: Config, **kwargs):
    """サービスを 1 インターフェースで起動し、停止用 runner を返す。"""
    app = RecordingService(config, **kwargs).application()
    runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=2.0)
    try:
        await runner.setup()
        await web.TCPSite(runner, config.bind_ip, config.port).start()
        _LOGGER.info("Playback listener ready port=%d", config.port)
        return runner
    except BaseException:
        await runner.cleanup()
        raise
