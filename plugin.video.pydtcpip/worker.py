"""Standalone Python entry point, managed only by Kodi's service extension."""
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent


async def serve(config, input_fd, *, start_service):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_reader(input_fd, stop.set)
    try:
        runner = await start_service(config)
        try:
            await stop.wait()
        finally:
            await runner.cleanup()
    finally:
        loop.remove_reader(input_fd)


def main():
    if sys.version_info < (3, 13):
        raise RuntimeError("Python 3.13+ required")
    bundle = json.loads((ROOT / "resources" / "bundle.json").read_text())
    if tuple(bundle["python"]) != sys.version_info[:2]:
        raise RuntimeError("Python version does not match bundle")
    # -I -S suppresses user/system site-packages; the bundle is the only package root.
    sys.path[:0] = [str(ROOT / "resources" / "lib"), str(ROOT)]
    from kodi_pydtcpip_server.config import Config
    from kodi_pydtcpip_server.metadata import load_dependency
    from kodi_pydtcpip_server.catalog import catalog
    from dataclasses import asdict
    from kodi_pydtcpip_server.http_service import start

    values = json.loads(sys.stdin.readline())
    values["credentials_dir"] = Path(values["credentials_dir"]) if values["credentials_dir"] else None
    config = Config(**values)
    if sys.argv[1:] == ["--catalog"]:
        url = json.loads(sys.stdin.readline())
        print(json.dumps([asdict(entry) for entry in asyncio.run(catalog(config, url))]))
        return
    # Fail on missing/incompatible libraries before advertising a working listener.
    load_dependency()
    asyncio.run(serve(config, sys.stdin.fileno(), start_service=start))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[plugin.video.pydtcpip] worker startup/serve failure: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
