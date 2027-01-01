"""Register only this add-on's two sources in Kodi's standard sources.xml."""
import os
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from .config import PLUGIN_ROOT

HTTP_NAME = "pydtcpip HTTP resources"


def _ensure(root, category, name, uri):
    section = root.find(category)
    if section is None:
        section = ET.SubElement(root, category)
        ET.SubElement(section, "default", pathversion="1")
    for source in section:
        if source.tag not in ("source", "bookmark"):
            continue
        paths = source.findall("path")
        if len(paths) != 1 or (paths[0].text or "").rstrip("/") != uri.rstrip("/"):
            continue
        if source.find("lockmode") is not None:
            raise ValueError("The add-on source is locked")
        sharing = source.find("allowsharing")
        if sharing is not None and sharing.text == "true":
            return False
        if sharing is None:
            sharing = ET.SubElement(source, "allowsharing")
        sharing.text = "true"
        return True
    # Update only our own previously registered HTTP source when its address changes.
    if category == "files":
        for source in section.findall("source"):
            paths = source.findall("path")
            if (source.findtext("name") == HTTP_NAME and len(paths) == 1
                    and (paths[0].text or "").startswith("http://")
                    and (paths[0].text or "").endswith("/pydtcpip/")):
                if source.find("lockmode") is not None:
                    raise ValueError("The add-on source is locked")
                paths[0].text = uri
                sharing = source.find("allowsharing")
                if sharing is None:
                    sharing = ET.SubElement(source, "allowsharing")
                sharing.text = "true"
                return True
    source = ET.SubElement(section, "source")
    ET.SubElement(source, "name").text = name
    ET.SubElement(source, "path", pathversion="1").text = uri
    ET.SubElement(source, "allowsharing").text = "true"
    return True


def register_sources(path: Path, resource_root: str) -> bool:
    """Preserve unrelated sources; do not rewrite invalid XML or unchanged files."""
    if path.exists():
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        root = ET.parse(path, parser=parser).getroot()
        if root.tag != "sources":
            raise ValueError("Invalid Kodi sources.xml")
    else:
        root = ET.Element("sources")
    changed = _ensure(root, "video", "DTCP-IP recordings", PLUGIN_ROOT)
    # A source registered by an older installation is already a valid share.
    existing_http = any(
        len(source.findall("path")) == 1
        and (source.findtext("path") or "").rstrip("/") == resource_root.rstrip("/")
        and source.find("lockmode") is None
        and source.findtext("allowsharing") == "true"
        for category in ("video", "files", "music", "pictures", "programs")
        for source in root.findall(f"{category}/source")
    )
    if not existing_http:
        changed = _ensure(root, "files", HTTP_NAME, resource_root) or changed
    if not changed:
        return False
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            ET.ElementTree(root).write(f, encoding="UTF-8", xml_declaration=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return True
