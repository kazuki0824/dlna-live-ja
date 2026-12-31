"""Provision the two standard Kodi sources while Kodi is stopped (run as Kodi user)."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kodi_pydtcpip_server.config import ADDON_ID, PLUGIN_ROOT, resource_host
from tools.source_entries import make_sources, RECORDINGS_NAME


def write_xml(path, root):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            ET.indent(root)
            ET.ElementTree(root).write(f, encoding="utf-8", xml_declaration=True)
            f.flush()
            os.fsync(f.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def provision(profile, bind_ip, host, credentials_dir, port=57080):
    from kodi_pydtcpip_server.config import _ipv4
    bind_ip, host = _ipv4(bind_ip), resource_host(host)
    if host == bind_ip:
        raise ValueError("Kodi 21.2 requires a remotely classified published host (use a DNS alias).")
    new_sources = make_sources(host, port)
    source_path = profile / "sources.xml"
    root = ET.parse(source_path).getroot() if source_path.exists() else ET.Element("sources")
    if root.tag != "sources":
        raise ValueError("Unexpected sources.xml root.")
    video = root.find("video")
    if video is None:
        video = ET.SubElement(root, "video")
    for source in list(video.findall("source")):
        paths = [p.text for p in source.findall("path")]
        if PLUGIN_ROOT in paths or (source.findtext("name") == "pydtcpip HTTP resource scope"
                                   and len(paths) == 1 and paths[0] and paths[0].endswith("/pydtcpip/")):
            video.remove(source)
    video.extend(new_sources)
    settings_path = profile / "addon_data" / ADDON_ID / "settings.xml"
    settings = ET.parse(settings_path).getroot() if settings_path.exists() else ET.Element("settings", version="2")
    if settings.tag != "settings":
        raise ValueError("Unexpected addon settings.xml root.")
    for key, value in dict(enabled="true", upnp_path="", bind_ip=bind_ip, advertised_host=host,
                           port=str(port), credentials_dir=str(credentials_dir)).items():
        node = settings.find(f"setting[@id='{key}']")
        if node is None:
            node = ET.SubElement(settings, "setting", id=key)
        node.attrib.pop("default", None)
        node.text = value
    old = settings.find("setting[@id='allowed_peers']")
    if old is not None:
        settings.remove(old)
    # Never infer permission to output protected content from credentials or network membership.
    credentials_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    credentials_dir.chmod(0o700)
    write_xml(settings_path, settings)
    write_xml(source_path, root)


def rename_existing_source(profile):
    """Upgrade the already provisioned standard source, without changing settings."""
    path = profile / "sources.xml"
    root = ET.parse(path).getroot()
    matches = [source for source in root.findall("video/source")
               if PLUGIN_ROOT in [p.text for p in source.findall("path")]]
    if len(matches) != 1 or matches[0].find("name") is None:
        raise ValueError("Expected one already registered pydtcpip video source.")
    matches[0].find("name").text = RECORDINGS_NAME
    write_xml(path, root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--bind-ip", required=True)
    parser.add_argument("--host", required=True, help="One DNS alias reachable from all clients, not client IPs")
    parser.add_argument("--credentials-dir", type=Path, default=Path("/var/lib/kodi/pydtcpip-credentials"))
    parser.add_argument("--port", type=int, default=57080)
    args = parser.parse_args()
    provision(args.profile, args.bind_ip, args.host, args.credentials_dir, args.port)
