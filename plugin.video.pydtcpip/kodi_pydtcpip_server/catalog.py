"""Convert existing pydtcpip discovery/Browse results to Kodi entries, without a cache."""
import asyncio
from dataclasses import dataclass
from urllib.parse import urlsplit

from .config import Config
from .metadata import load_dependency, is_recorded_video
from .selection import Selection, SelectionError, normalize_udn
from .uris import folder_uri, recording_uri, requested_folder


class CatalogError(RuntimeError):
    """An inventory request could not be completed."""


@dataclass(frozen=True)
class Entry:
    label: str
    uri: str
    folder: bool
    duration: int | None = None


def duration_seconds(value: str | None) -> int | None:
    if not value:
        return None
    try:
        h, m, s = value.split(":")
        total = int(h) * 3600 + int(m) * 60 + int(float(s))
        return total if total > 0 else None
    except (ValueError, OverflowError):
        return None


async def catalog(config: Config, url: str, *, library=None) -> list[Entry]:
    api = library if library is not None else load_dependency()
    selected = requested_folder(config, url)
    try:
        async with asyncio.timeout(35):
            async with api.DLNAClient(timeout=8.0) as client:
                servers = {}
                ambiguous = set()
                for server in await client.discover(timeout=3.0, interface=config.bind_ip):
                    description = server.description
                    # Never publish our own DMS back into itself.
                    if urlsplit(description.location).hostname in (config.bind_ip, "127.0.0.1", "localhost"):
                        continue
                    try:
                        udn = normalize_udn(description.udn)
                    except SelectionError:
                        continue
                    if udn in servers:
                        ambiguous.add(udn)
                    servers[udn] = server
                for udn in ambiguous:
                    servers.pop(udn)
                if selected is None:
                    return [Entry(s.description.friendly_name or udn,
                                  folder_uri(Selection(udn, "0")), True)
                            for udn, s in servers.items()]
                server = servers.get(selected.udn)
                if server is None:
                    raise CatalogError("Selected media server is unavailable.")
                entries = []
                seen = set()
                for item in await server.browse_all(selected.object_id):
                    selection = Selection(selected.udn, item.id)
                    if item.id == "0" or selection in seen:
                        continue
                    try:
                        if isinstance(item, api.Container):
                            entry = Entry(item.title or item.id, folder_uri(selection), True)
                        elif (isinstance(item, api.Recording) and is_recorded_video(item)
                              and item.original_resource is not None):
                            entry = Entry(item.title or item.id,
                                          recording_uri(config, selection, item.title or item.id),
                                          False, duration_seconds(item.duration))
                        else:
                            continue
                    except (SelectionError, UnicodeError):
                        continue
                    entries.append(entry)
                    seen.add(selection)
                return entries
    except (TimeoutError, api.PyDTCPIPError) as exc:
        raise CatalogError("Media server catalog unavailable.") from exc
