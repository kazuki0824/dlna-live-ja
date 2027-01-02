"""Test an extracted distribution ZIP in an isolated process. Does not claim Kodi GUI coverage."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile


def probe(root, python):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    config = {
        "bind_ip": "127.0.0.1", "port": port,
        "credentials_dir": None,
    }
    command = [python, "-I", "-S", str(root / "worker.py")]
    with subprocess.Popen(command, stdin=subprocess.PIPE, text=True, encoding="utf-8") as child:
        try:
            child.stdin.write(json.dumps(config) + "\n")
            child.stdin.flush()
            # Loopback only; no actual device or credentials, no protected output.
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            url = f"http://127.0.0.1:{port}/pydtcpip/"
            deadline = time.monotonic() + 20
            while True:
                if child.poll() is not None:
                    raise RuntimeError(f"Worker exited: {child.returncode}")
                try:
                    with opener.open(url, timeout=1) as reply:
                        if reply.status != 200:
                            raise RuntimeError("Unexpected listener status")
                    break
                except (OSError, urllib.error.URLError):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Worker did not listen") from None
                    time.sleep(0.1)
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                raise RuntimeError("Worker did not exit on pipe EOF")
        if child.returncode != 0:
            raise RuntimeError("Worker exit failed")
    print("PASS: extracted ZIP, isolated dependency imports, loopback HTTP, shutdown on EOF")


def contracts(root):
    """Exercise the extracted implementation with synthetic TS bytes, never a real recorder."""
    import asyncio
    import types
    import xml.etree.ElementTree as ET
    from decimal import Decimal
    sys.path[:0] = [str(root / "resources" / "lib"), str(root)]
    from aiohttp import ClientSession
    from kodi_pydtcpip_server.config import Config, PLUGIN_ROOT
    from kodi_pydtcpip_server.shares import register_sources
    from kodi_pydtcpip_server.selection import Selection
    from kodi_pydtcpip_server.uris import recording_uri, reported_duration
    from kodi_pydtcpip_server.http_service import start

    assert reported_duration("1:02:03.125") == Decimal("3723.125")
    assert reported_duration("0:04:33") == Decimal("273")
    assert all(reported_duration(v) is None for v in (None, "0:00:00", "1:99:00", "bad", "0:00:NaN"))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sources.xml"
        path.write_text('<sources><video><source><name>EDCB</name><path>nfs://edcb/recordings/</path><allowsharing>true</allowsharing></source></video></sources>')
        resource = "http://192.0.2.1:57080/pydtcpip/"
        assert register_sources(path, resource)
        before = path.read_bytes()
        assert not register_sources(path, resource)
        assert before == path.read_bytes()
        assert register_sources(path, "http://192.0.2.2:57080/pydtcpip/")
        tree = ET.parse(path)
        assert tree.findtext("video/source/path") == "nfs://edcb/recordings/"
        assert [s.findtext("path") for s in tree.findall("video/source")] == ["nfs://edcb/recordings/", PLUGIN_ROOT]
        assert [s.findtext("path") for s in tree.findall("files/source")] == ["http://192.0.2.2:57080/pydtcpip/"]
        path.write_bytes(b"<invalid>")
        try:
            register_sources(path, resource)
        except ET.ParseError:
            pass
        else:
            raise AssertionError("invalid XML overwritten")
        assert path.read_bytes() == b"<invalid>"

    async def http_contract():
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        config = Config("127.0.0.1", port)
        # Generate a short, unprotected fixture with more than one HLS segment.
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "test.ts"
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                            "-i", "testsrc2=size=160x90:rate=15:duration=9",
                            "-c:v", "mpeg2video", "-g", "15", "-f", "mpegts", str(fixture)], check=True)
            data = fixture.read_bytes()
        calls = []

        async def resolve(selection):
            calls.append(selection)
            return types.SimpleNamespace(cleartext_size=len(data) if selection.object_id.startswith("known") else None)

        def source_factory(config, selected):
            async def source(on_data):
                for pos in range(0, len(data), 32768):
                    await on_data(data[pos:pos+32768])
                return len(data)
            return source

        runner = await start(config, resolve=resolve, source_factory=source_factory)
        try:
            async with ClientSession() as client:
                for object_id, size, duration in (
                    ("known-duration", len(data), Decimal("9")),
                    ("known-no-duration", len(data), None),
                    ("unknown-duration", None, Decimal("9")),
                    ("unknown-no-duration", None, None),
                ):
                    selection = Selection("test-recorder", object_id)
                    url = recording_uri(config, selection, duration, size)
                    before = len(calls)
                    async with client.head(url) as response:
                        assert response.status == 200
                    assert len(calls) == before
                    if size is not None:
                        assert url.endswith("/stream.ts")
                        async with client.get(url, headers={"Range": "bytes=0-"}) as response:
                            assert response.status == 200
                            assert response.headers["Content-Length"] == str(size)
                            assert await response.read() == data
                    elif duration:
                        assert url.endswith("/9/index.m3u8")
                        async with client.get(url) as response:
                            assert response.status == 200
                            body = await response.text()
                            assert len(body.encode()) == int(response.headers["Content-Length"])
                            assert "#EXTINF:9," in body and body.endswith("#EXT-X-ENDLIST\n")
                            segment = next(line for line in body.splitlines() if line.startswith("http://"))
                        async with client.get(segment) as response:
                            assert response.status == 200
                            assert "Content-Length" not in response.headers
                            assert await response.read() == data
                    else:
                        assert url.endswith("/live/index.m3u8")
                        seen = set()
                        async with asyncio.timeout(45):
                            while True:
                                async with client.get(url) as response:
                                    assert response.status == 200
                                    text = await response.text()
                                    assert len(text.encode()) == int(response.headers["Content-Length"])
                                for segment in text.splitlines():
                                    if segment.startswith("http://") and segment not in seen:
                                        async with client.get(segment) as response:
                                            assert response.status == 200
                                            assert (await response.read())[0] == 0x47
                                        seen.add(segment)
                                if text.endswith("#EXT-X-ENDLIST\n"):
                                    break
                                await asyncio.sleep(0.25)
                        assert len(seen) >= 2
                        # After consuming the last segment, replay begins from a
                        # new session and the old session's segment is unavailable.
                        async with client.get(url) as response:
                            assert response.status == 200
                            replay = await response.text()
                        replay_segment = next(line for line in replay.splitlines() if line.startswith("http://"))
                        assert replay_segment not in seen and replay_segment.endswith("/seg-0.ts")
                        async with client.get(next(iter(seen))) as response:
                            assert response.status == 404
                    assert calls[-1] == selection
                async with client.get(recording_uri(config, Selection("test-recorder", "unknown"), Decimal("9"), None).replace("/9/", "/0/")) as response:
                    assert response.status == 404
        finally:
            await runner.cleanup()

    asyncio.run(http_contract())
    print("PASS: source registration, all four HTTP paths and rolling HLS EOF")



def verify(archive):
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None:
                raise RuntimeError("Corrupt ZIP")
            z.extractall(tmp)
        root = Path(tmp) / "plugin.video.pydtcpip"
        vendor = root / "resources" / "lib"
        if not vendor.is_dir() or not (root / "addon.xml").is_file():
            raise RuntimeError("Invalid Kodi package layout")
        # No prior packages in sys.path; native crypto/pydantic imports must load from ZIP.
        script = (
            "import sys; from pathlib import Path; "
            "p=Path(sys.argv[1]); sys.path.insert(0,str(p)); "
            "import aiohttp,pydtcpip,pydantic_core,cryptography.hazmat.bindings._rust as rust; "
            "mods=(aiohttp,pydtcpip,pydantic_core,rust); "
            "assert all(Path(m.__file__).resolve().is_relative_to(p) for m in mods)"
        )
        subprocess.run([sys.executable, "-I", "-S", "-c", script, str(vendor)], check=True)
        probe(root, sys.executable)
        subprocess.run([sys.executable, "-I", "-S", __file__, "--contracts", str(root)], check=True)


if __name__ == "__main__":
    if sys.argv[1] == "--contracts":
        contracts(Path(sys.argv[2]))
    else:
        verify(Path(sys.argv[1]))
