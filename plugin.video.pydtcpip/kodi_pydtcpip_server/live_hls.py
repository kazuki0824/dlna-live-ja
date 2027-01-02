"""Generate a finite recording's HLS playlist incrementally with FFmpeg stream copy."""
import asyncio
from contextlib import suppress
import logging
from pathlib import Path
import re
import tempfile
import time
from uuid import uuid4

from aiohttp import web

from .errors import PlaybackError, error_details

_LOGGER = logging.getLogger(__name__)
SEGMENT = re.compile(r"seg-([0-9]+)\.ts")
PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
IDLE_TIMEOUT = 60


class LiveHLS:
    """One forward-only playback, a bounded rolling playlist, no persistent storage."""

    def __init__(self, token, selection, resource_root, lock, resolve, source_factory):
        self.token = token
        self.id = uuid4().hex
        self.selection = selection
        self.directory = tempfile.TemporaryDirectory(prefix="pydtcpip-hls-")
        self.path = Path(self.directory.name)
        self.last_access = time.monotonic()
        self.requested = -1
        self.finished = False
        self.failed = False
        self.final_requested = False
        self.task = asyncio.create_task(self._produce(
            resource_root + f"recording/{token}/live/{self.id}/", lock, resolve, source_factory))

    def touch(self):
        self.last_access = time.monotonic()

    async def close(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        self.directory.cleanup()

    async def _produce(self, base, lock, resolve, source_factory):
        process = None
        try:
            async with asyncio.timeout(2):
                await lock.acquire()
            try:
                async with asyncio.timeout(60):
                    resource = await resolve(self.selection)
                    source = source_factory(resource)
                    process = await asyncio.create_subprocess_exec(
                        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-re", "-f", "mpegts", "-i", "pipe:0", "-map", "0",
                        "-ignore_unknown", "-c", "copy", "-f", "hls",
                        "-hls_time", "4", "-hls_list_size", "10",
                        "-hls_flags", "temp_file+delete_segments",
                        "-hls_base_url", base, "-hls_segment_filename", "seg-%d.ts",
                        "index.m3u8", cwd=self.path, stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                sent = 0

                async def on_data(data):
                    nonlocal sent
                    for pos in range(0, len(data), 65536):
                        # Leave room in FFmpeg's rolling window for slow clients.
                        # The pipe and realtime input pacing bound read-ahead.
                        while (self.path / f"seg-{self.requested + 5}.ts").exists():
                            await asyncio.sleep(0.1)
                        chunk = data[pos:pos + 65536]
                        process.stdin.write(chunk)
                        await process.stdin.drain()
                        sent += len(chunk)

                actual = await source(on_data)
                if not sent or sent != actual:
                    raise PlaybackError("Incomplete media transfer.")
                process.stdin.close()
                async with asyncio.timeout(30):
                    if await process.wait():
                        raise PlaybackError("HLS muxer failed.")
                self.finished = True
                _LOGGER.info("Playback HLS source completed bytes_received=%d", sent)
            finally:
                try:
                    if process is not None and process.returncode is None:
                        with suppress(ProcessLookupError):
                            process.kill()
                        await process.wait()
                finally:
                    lock.release()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.failed = True
            _LOGGER.warning("Playback HLS failed error=%s", error_details(exc))

    async def playlist(self):
        self.touch()
        try:
            async with asyncio.timeout(60):
                while not self.failed:
                    path = self.path / "index.m3u8"
                    if path.exists():
                        # FFmpeg publishes a complete file by atomic rename.
                        body = path.read_text()
                        if "#EXTINF:" in body and ("#EXT-X-ENDLIST" not in body or self.finished):
                            return body
                    if self.finished:
                        break
                    await asyncio.sleep(0.1)
        except TimeoutError:
            pass
        raise web.HTTPBadGateway(text="Recording playlist unavailable.")

    def segment(self, filename, method):
        match = SEGMENT.fullmatch(filename)
        if match is None or self.failed:
            raise web.HTTPNotFound()
        path = self.path / filename
        if not path.is_file():
            raise web.HTTPNotFound()
        self.touch()
        index = int(match.group(1))
        if method == "GET":
            self.requested = max(index, self.requested)
        # A later playlist request after the last segment starts a new playback.
        if method == "GET" and self.finished:
            manifest = (self.path / "index.m3u8").read_text()
            if manifest.endswith("#EXT-X-ENDLIST\n") and manifest.splitlines()[-2].endswith("/" + filename):
                self.final_requested = True
        return web.FileResponse(path, headers={"Content-Type": "video/mp2t", "Cache-Control": "no-store"})
