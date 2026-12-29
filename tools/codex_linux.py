"""Print a Codex TOML section for a trusted, unpacked SkyUse directory plugin on Linux."""
import argparse
import json
from pathlib import Path
import stat


ENV_VARS = ("DISPLAY", "XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS",
            "XDG_RUNTIME_DIR", "XAUTHORITY", "XDG_DATA_HOME")
SERVER = {"type": "stdio", "command": "node", "args": ["${PLUGIN_ROOT}/server/index.cjs"],
          "cwd": "${PLUGIN_ROOT}"}
PREVIEW_VERSIONS = ("4.5.0", "4.6.1", "4.7.0", "4.7.1", "4.7.2", "4.7.3")


def regular(path):
    try:
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and info.st_size > 0
    except OSError:
        return False


def metadata(path):
    try:
        if regular(path) and path.stat().st_size <= 65536:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, RecursionError):
        pass
    raise ValueError(f"Missing or invalid {path.name}. Select the unpacked plugin root.")


def section(plugin):
    try:
        root = plugin.resolve(strict=True)
        if not root.is_dir() or any(not c.isprintable() for c in str(root)):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise ValueError("Select an existing, unpacked SkyUse plugin directory.") from None
    manifest = metadata(root / "plugin.json")
    if manifest.get("name") != "skyuse" or manifest.get("version") not in PREVIEW_VERSIONS:
        raise ValueError(f"Expected plugin.json for SkyUse preview {' or '.join(PREVIEW_VERSIONS)}.")
    if metadata(root / "mcp.json").get("mcpServers") != {"skyuse": SERVER}:
        raise ValueError("Expected the SkyUse node stdio server in mcp.json.")
    folder = root / "server"
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected a server directory inside the unpacked plugin.")
    for name in ("index.cjs", "backend.cjs", "contract.cjs", "session.cjs"):
        if not regular(folder / name):
            raise ValueError(f"Missing or invalid server/{name}. Unpack the complete plugin.")
    args = json.dumps([str(folder / "index.cjs")], ensure_ascii=False)
    return (f'[mcp_servers.skyuse]\ncommand = "node"\nargs = {args}\n'
            f'env_vars = {json.dumps(ENV_VARS)}\ntool_timeout_sec = 135')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--plugin", required=True, help="Directory containing plugin.json and mcp.json.")
    args = parser.parse_args(argv)
    if not args.plugin:
        parser.error("Provide the unpacked plugin directory.")
    try:
        output = section(Path(args.plugin))
    except OSError:
        parser.error("Cannot read the supplied plugin directory.")
    except ValueError as exc:
        parser.error(str(exc))
    print(output)


if __name__ == "__main__":
    main()
