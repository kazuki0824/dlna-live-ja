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
        "upnp_path": "upnp://test-only/", "source_udn": "test-only",
        "bind_ip": "127.0.0.1", "port": port,
        "credentials_dir": None, "output_authorized": False,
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


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
