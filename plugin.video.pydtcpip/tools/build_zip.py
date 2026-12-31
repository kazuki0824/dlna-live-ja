"""Build a native Linux Kodi ZIP; validate its extracted dependencies before publishing."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCY_ZIP_SHA256 = "50eb8029639641bb20f9d3dc5048b86b1e665fa3f544afab29a6857050acdd1e"


def stage_addon(stage):
    for name in ("addon.xml", "default.py", "service.py", "worker.py", "README_JA.md"):
        shutil.copy2(ROOT / name, stage / name)
    for name in ("kodi_pydtcpip_server", "resources"):
        shutil.copytree(ROOT / name, stage / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "lib", "bundle.json"))
    (stage / "tools").mkdir()
    for name in ("provision.py", "source_entries.py"):
        shutil.copy2(ROOT / "tools" / name, stage / "tools" / name)
    (stage / "resources" / "bundle.json").write_text(json.dumps({
        "python": list(sys.version_info[:2]),
        "platform": platform.system(),
        "machine": platform.machine(),
    }) + "\n")


def reuse_dependencies(archive, stage):
    # The 0.3.4 dependency bundle is unchanged for this source-management release.
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != DEPENDENCY_ZIP_SHA256:
            raise RuntimeError("Unexpected dependency ZIP checksum")
    prefix = stage.name + "/resources/"
    with zipfile.ZipFile(archive) as z:
        if z.read(prefix + "bundle.json") != (stage / "resources/bundle.json").read_bytes():
            raise RuntimeError("Dependency ZIP ABI differs from the build target")
        for entry in z.infolist():
            if entry.filename.startswith(prefix + "lib/"):
                z.extract(entry, stage.parent)


def build(output_dir, dependency_zip=None):
    if sys.platform != "linux" or sys.implementation.name != "cpython" or sys.version_info < (3, 13):
        raise SystemExit("Build on the target Linux distribution with CPython 3.13+ and pip.")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    manifest = ET.parse(ROOT / "addon.xml").getroot()
    addon_id, version = manifest.get("id"), manifest.get("version")
    name = f"{addon_id}-{version}-linux-{platform.machine()}-cp{sys.version_info.major}{sys.version_info.minor}.zip"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / name
    # Never publish a partial package or overwrite a known-good binary on a failed build.
    with tempfile.TemporaryDirectory(dir=output_dir) as tmp:
        work = Path(tmp)
        stage = work / addon_id
        stage.mkdir()
        stage_addon(stage)
        vendor = stage / "resources" / "lib"
        if dependency_zip is None:
            subprocess.run([sys.executable, "-m", "pip", "--disable-pip-version-check", "install",
                            "--target", str(vendor), "--ignore-installed", "--no-compile",
                            *project["dependencies"]], check=True)
        else:
            reuse_dependencies(dependency_zip, stage)
        # pip-generated command scripts are not used. Keep wheel metadata, licenses,
        # native extensions and all dependency data files.
        if (vendor / "bin").is_dir():
            shutil.rmtree(vendor / "bin")
        archive = work / name
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(stage.rglob("*")):
                if p.is_file():
                    if p.name == "credentials.env":
                        raise RuntimeError("Credentials must never be packaged.")
                    z.write(p, p.relative_to(work))
        subprocess.run([sys.executable, str(ROOT / "tools" / "verify_zip.py"), str(archive)], check=True)
        archive.replace(output)
    print(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT.parent / "dist")
    parser.add_argument("--dependency-zip", type=Path, help="Reuse the checksum-pinned 0.3.4 Linux CPython dependency bundle")
    args = parser.parse_args()
    build(args.output_dir.resolve(), args.dependency_zip)
