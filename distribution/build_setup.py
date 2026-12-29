"""Build the single-file installer from a clean Git export, never a working environment."""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "distribution"))
from setup_main import INDEX, safe, unpack
sys.path.insert(0, str(ROOT / "scripts"))
from skyuse_profiles import CORE_FILES, core_file


EXACT = {
    "bootstrap.py", "setup_studio.py", "setup_downloads.py", "setup.cmd", "setup.sh", "requirements-core.txt", "requirements-studio.txt",
    ".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json",
    "LICENSE", "COMMERCIAL.md", "LICENSES.md", "README.md", "README.de.md", "native/Cargo.toml", "native/Cargo.lock",
    "scripts/stream-31.dll", "scripts/features.dll",
    "docs/media/skyuse-studio.png", "docs/media/skyuse-learning.png", "docs/media/skyuse-poster.jpg",
    "docs/media/skyuse-icon.png", "docs/media/skyuse-workflow.svg", "docs/media/skyuse-latency.svg", "docs/media/skyuse-listening.png",
    "docs/media/skyuse-input-test.png", "docs/media/skyuse-wake-check.png", "docs/media/skyuse-quick-wake.png",
    "docs/media/skyuse-companion-states.png", "docs/media/skyuse-nicknames.png", "docs/media/skyuse-live.png",
    "docs/media/skyuse-live-voice-de.png", "docs/media/skyuse-live-voice-en.png",
    "vendor/freefall/skyuse-runtime.json", "vendor/freefall/SKYUSE.md",
}


# The full installer can service an existing managed ARM64 installation through
# its original updater. These files are never deployed by a portable install.
MANAGED = {
    "distribution/managed_install.ps1", "distribution/managed_files.ps1", "distribution/retire_codex.py",
    "requirements-pipeline.txt", "scripts/config.yaml", "enable_hermes.py", "hermes/plugin.yaml",
    "hermes/__init__.py", "agents/openai.yaml", "SKILL.md", "skyuse.cmd", "skydivelocal.cmd",
    "sky_use.cmd", "freefall.cmd", "bin/skyuse-managed.cmd", "bin/freefall-managed.cmd",
    "catalog/.agents/plugins/marketplace.json", "catalog/plugins/skyuse/.mcp.json",
    "catalog/plugins/skyuse/mcp.json", "catalog/plugins/skyuse/plugin.json",
    "catalog/plugins/skyuse/.codex-plugin/plugin.json", "catalog/plugins/skyuse/launch.cmd",
    "benchmarks/fixtures/labels.json", "benchmarks/fixtures/text-actions.json",
    *(f"benchmarks/fixtures/case-{i:02}.jpg" for i in range(12)),
}


def include(name):
    path = PurePosixPath(name)
    parent = str(path.parent)
    if name in EXACT or name in MANAGED or (parent == "benchmarks" and path.suffix == ".py"):
        return True
    if name.startswith("plugins/skyuse/"):
        return path.suffix in {".json", ".cmd", ".py", ".md", ".cjs"}
    return ((parent in ("scripts", "scripts/skydive_pipeline") and path.suffix == ".py")
            or (parent in ("scripts/x64", "scripts/x86") and path.name in ("features.dll", "stream-31.dll"))
            or (parent == "native/src" and path.suffix == ".rs")
            or (parent == "docs" and path.suffix == ".md"))


def assemble(source, output, *, core=False):
    with zipfile.ZipFile(source) as src:
        roots = [n[:-len("bootstrap.py")] for n in src.namelist()
                 if n in ("bootstrap.py", "sky_use/bootstrap.py")]
        if len(roots) != 1:
            raise ValueError("Use the SkyUse release ZIP or the repository Git export.")
        base, = roots
        paths = {n[len(base):]: n for n in src.namelist() if n.startswith(base) and not n.endswith("/")}
        version = json.loads(src.read(paths["package.json"]))["version"]
        selector = core_file if core else include
        payload = {name: src.read(original) for name, original in paths.items() if selector(name)}
        required = (CORE_FILES | {name for name in EXACT if core_file(name)}) if core else EXACT
        if not core and MANAGED.intersection(paths):
            required = required | MANAGED
        if not required <= payload.keys():
            raise ValueError(f"Missing files: {sorted(required - payload.keys())}")
        vendor = {} if core else json.loads(payload["vendor/freefall/skyuse-runtime.json"])["files"]
        for path, digest in vendor.items():
            name = "vendor/freefall/" + path
            payload[name] = src.read(paths[name])
            if hashlib.sha256(payload[name]).hexdigest() != digest:
                raise ValueError(f"Freefall runtime mismatch in {name}")
        payload["__main__.py"] = src.read(paths["distribution/setup_main.py"])
    if not all(safe(n) for n in payload):
        raise ValueError("Non-portable filename in installer.")
    manifest = dict(version=version, profile="core" if core else "studio", files={n: hashlib.sha256(b).hexdigest() for n, b in payload.items()})
    payload[INDEX] = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    # Fixed timestamps, simple permissions and a stable entry order.
    result = BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        for name, data in sorted(payload.items()):
            info = zipfile.ZipInfo(name, (2020,1,1,0,0,0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(result) as archive:
        unpack(archive)
    with output.open("xb") as f:
        f.write(result.getvalue())
    print(f"SkyUse {version} · {len(payload)-1} bundled files · {output.stat().st_size} bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,help="Official SkyUse ZIP. Default is git archive HEAD.")
    parser.add_argument("--core", action="store_true", help="Build just the local MCP runtime and CLI.")
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    source = args.source or BytesIO(subprocess.check_output(
        ["git","archive","--format=zip","HEAD"], cwd=ROOT))
    assemble(source,args.output,core=args.core)


if __name__ == "__main__":
    main()
