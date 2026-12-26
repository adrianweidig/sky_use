"""Build a local SkyUse MCP bundle and optional Registry metadata from a release ZIP."""
import argparse
from contextlib import ExitStack
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit
import zipfile


REPOSITORY = "https://github.com/adrianweidig/sky_use"
LICENSE = "PolyForm-Noncommercial-1.0.0"
DESCRIPTION = "Control a desktop window with permission and verify results. Requires SkyUse installed locally."
ENTRY = "server/launch.cjs"
ICON = "docs/media/skyuse-mcp.png"
FILES = {
    "plugins/skyuse/launch.cjs": ENTRY,
    "LICENSE": "LICENSE",
    "COMMERCIAL.md": "COMMERCIAL.md",
    "LICENSES.md": "LICENSES.md",
    ICON: "icon.png",
}


def read_source(source):
    """Read only fixed members from a Git export or a prefixed release ZIP."""
    with zipfile.ZipFile(source) as archive:
        roots = [base for base in ("", "sky_use/") if base + "package.json" in archive.namelist()]
        if len(roots) != 1:
            raise ValueError("Expected one SkyUse release root.")
        base, = roots
        files = {}
        for path in ("package.json", *FILES):
            name = base + path
            matches = [item for item in archive.infolist() if item.filename.lower() == name.lower()]
            if not matches and path == ICON:
                continue
            if len(matches) != 1 or matches[0].orig_filename != name:
                raise ValueError(f"Missing or ambiguous release file {path}.")
            item, = matches
            if (stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                    or not 0 < item.file_size <= 1024 * 1024):
                raise ValueError(f"Invalid release file {path}.")
            files[path] = archive.read(item)
    package = json.loads(files.pop("package.json"))
    if not isinstance(package, dict) or package.get("name") != "skyuse" or package.get("license") != LICENSE:
        raise ValueError("Expected the SkyUse package and PolyForm Noncommercial license.")
    version = package.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Expected a numeric SkyUse release version.")
    homepage = package.get("homepage")
    url = urlsplit(homepage if isinstance(homepage, str) else "")
    if url.scheme != "https" or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("Expected a public HTTPS homepage.")
    return package, {FILES[path]: data for path, data in files.items()}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def bundle(package, files):
    manifest = {
        "manifest_version": "0.3",
        "name": "skyuse",
        "display_name": "SkyUse",
        "version": package["version"],
        "description": DESCRIPTION,
        "long_description": "Install SkyUse on this computer first. This launcher connects to the local "
                            "installation over stdio. It does not download the runtime or start a model. "
                            "Review permissions before allowing input. Commercial use requires a separate license.",
        "author": {"name": "SkyUse"},
        "homepage": package["homepage"],
        "repository": {"type": "git", "url": REPOSITORY},
        "license": package["license"],
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"node": ">=18.0.0"}},
        "server": {
            "type": "node",
            "entry_point": ENTRY,
            "mcp_config": {"command": "node", "args": ["${__dirname}/" + ENTRY]},
        },
        "tools_generated": True,
    }
    if "icon.png" in files:
        manifest["icon"] = "icon.png"
    payload = {**files, "manifest.json": encode(manifest)}
    result = BytesIO()
    # Storing these small files uncompressed keeps bytes independent of the host's zlib.
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_STORED) as archive:
        for path, data in sorted(payload.items()):
            info = zipfile.ZipInfo(path, (2020, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return result.getvalue()


def registry_entry(package, data):
    version = package["version"]
    return {
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": "io.github.adrianweidig/skyuse",
        "title": "SkyUse",
        "version": version,
        "description": DESCRIPTION,
        "websiteUrl": package["homepage"],
        "repository": {"source": "github", "url": REPOSITORY},
        "packages": [{
            "registryType": "mcpb",
            "identifier": f"{REPOSITORY}/releases/download/v{version}/SkyUse-{version}.mcpb",
            "fileSha256": hashlib.sha256(data).hexdigest(),
            "transport": {"type": "stdio"},
        }],
    }


def assemble(source, output, metadata=None):
    package, files = read_source(source)
    data = bundle(package, files)
    outputs = [(output, data)]
    if metadata is not None:
        outputs.append((metadata, encode(registry_entry(package, data))))
    # Never overwrite an existing artifact. Roll back our new files if either write fails.
    with ExitStack() as cleanup:
        for path, content in outputs:
            with path.open("xb") as stream:
                cleanup.callback(path.unlink, missing_ok=True)
                stream.write(content)
        cleanup.pop_all()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True, help="SkyUse release ZIP or Git archive.")
    parser.add_argument("output", type=Path, help="New SkyUse-VERSION.mcpb file.")
    parser.add_argument("--metadata", nargs="?", const=True, type=Path, metavar="FILE",
                        help="Also write Registry metadata. Defaults to server.json beside the bundle.")
    args = parser.parse_args(argv)
    metadata = args.output.with_name("server.json") if args.metadata is True else args.metadata
    try:
        assemble(args.source, args.output, metadata)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
