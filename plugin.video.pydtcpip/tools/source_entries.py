"""既存 sources.xml へ手動で追加する source 要素を生成（ファイルは変更しない）。"""
import argparse
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kodi_pydtcpip_server.config import PLUGIN_ROOT, RESOURCE_PREFIX, resource_host


RECORDINGS_NAME = "DTCP-IP recordings"


def make_sources(host: str, port: int) -> list[ET.Element]:
    host = resource_host(host)
    if not 1024 <= port <= 65535:
        raise ValueError("Specify a port in 1024..65535.")
    result = []
    for name, path in ((RECORDINGS_NAME, PLUGIN_ROOT),
                       ("pydtcpip HTTP resource scope", f"http://{host}:{port}{RESOURCE_PREFIX}")):
        node = ET.Element("source")
        ET.SubElement(node, "name").text = name
        ET.SubElement(node, "path", {"pathversion": "1"}).text = path
        ET.SubElement(node, "allowsharing").text = "true"
        ET.indent(node, space="  ")
        result.append(node)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="Published host (advertised_host, or bind_ip when unset)")
    parser.add_argument("--port", type=int, default=57080)
    args = parser.parse_args()
    try:
        for node in make_sources(args.host, args.port):
            print(ET.tostring(node, encoding="unicode"))
    except ValueError as exc:
        parser.error(str(exc))
