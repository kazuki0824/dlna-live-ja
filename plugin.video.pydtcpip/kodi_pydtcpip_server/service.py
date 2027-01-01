"""Kodi service: supervise one bundled-library worker, without native imports in Kodi."""
from dataclasses import asdict
import json
from pathlib import Path
import platform
import shutil
import subprocess

from .config import Config, ConfigError
from .shares import register_sources

ROOT = Path(__file__).resolve().parents[1]


def worker_command(root: Path) -> list[str]:
    """Only accept the CPython minor version and architecture used to build the bundle."""
    try:
        bundle = json.loads((root / "resources" / "bundle.json").read_text())
        major, minor = bundle["python"]
        if (major != 3 or type(minor) is not int or minor < 13 or
                bundle["platform"] != platform.system() or bundle["machine"] != platform.machine()):
            raise ConfigError("Incompatible dependency bundle.")
        if not (root / "resources" / "lib").is_dir():
            raise ConfigError("Dependency bundle is missing.")
        interpreter = shutil.which(f"python{major}.{minor}")
        if interpreter is None:
            raise ConfigError("System Python matching the ZIP is missing.")
        return [interpreter, "-I", "-S", str(root / "worker.py")]
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise ConfigError("Missing or invalid dependency bundle.") from exc


def catalog_entries(config, url, *, root=ROOT):
    """A single isolated worker per browse; no cached listing or native import in Kodi."""
    from .catalog import Entry, CatalogError
    try:
        result = subprocess.run(worker_command(root) + ["--catalog"],
                                input=config_line(config) + json.dumps(url) + "\n",
                                capture_output=True, text=True, check=True, timeout=40)
        values = json.loads(result.stdout)
        if not isinstance(values, list):
            raise ValueError("Invalid catalog result")
        return [Entry(**value) for value in values]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        raise CatalogError("Media server catalog unavailable.") from exc


def config_line(config: Config) -> str:
    values = asdict(config)
    values["credentials_dir"] = str(config.credentials_dir) if config.credentials_dir else None
    return json.dumps(values) + "\n"


def stop_worker(process):
    # Closing the private pipe also stops the child if Kodi itself exits unexpectedly.
    try:
        if process.stdin is not None:
            process.stdin.close()
    except BrokenPipeError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def serve(config, monitor, *, root=ROOT):
    process = subprocess.Popen(worker_command(root), stdin=subprocess.PIPE,
                               text=True, encoding="utf-8")
    try:
        process.stdin.write(config_line(config))
        process.stdin.flush()
        while not monitor.abortRequested():
            status = process.poll()
            if status is not None:
                raise RuntimeError(f"Worker exited ({status}).")
            monitor.waitForAbort(0.25)
    finally:
        stop_worker(process)


def run(xbmc, addon, xbmcvfs):
    if addon.getSetting("enabled") != "true":
        return
    try:
        config = Config.from_addon(addon, xbmcvfs.translatePath)
        # Kodi loads CMediaSourceSettings only when loading the profile.
        # RestartApp is handled by the standard Linux kodi launcher (exit 65).
        path = Path(xbmcvfs.translatePath("special://profile/sources.xml"))
        if register_sources(path, config.resource_root):
            xbmc.log("[plugin.video.pydtcpip] standard shared sources registered; restarting Kodi", xbmc.LOGINFO)
            xbmc.executebuiltin("RestartApp")
            return
        serve(config, xbmc.Monitor())
    except ConfigError:
        xbmc.log("[plugin.video.pydtcpip] invalid configuration or incompatible/missing dependency bundle", xbmc.LOGERROR)
    except (OSError, ValueError, SyntaxError):
        xbmc.log("[plugin.video.pydtcpip] cannot register standard shared sources; check sources.xml", xbmc.LOGERROR)
    except Exception:
        xbmc.log("[plugin.video.pydtcpip] recording worker failed; check system Python and listener", xbmc.LOGERROR)
