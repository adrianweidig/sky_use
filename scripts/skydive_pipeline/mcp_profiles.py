"""Build pasteable MCP entries from SkyUse's local stdio launcher."""

import argparse
import json
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

CLIENTS = ("vscode", "cline", "cline-cli", "cursor", "claude", "gemini", "zed", "antigravity", "copilot", "opencode")

# These clients use lists to select visible tools. Approval stays with the host.
_TOOLS = (
    "skyuse_status", "skyuse_windows", "skyuse_start", "skyuse_inspect",
    "skyuse_observe", "skyuse_run", "skyuse_stop",
)


def launcher(python, script):
    return {"command": str(python), "args": ["-I", "-B", "-X", "utf8", str(script)]}


def cli(server, args):
    parser = argparse.ArgumentParser(prog="skyuse config", allow_abbrev=False,
                                     description="Print local MCP settings. No host files are changed.")
    parser.add_argument("--client", choices=CLIENTS, help="Omit for a generic mcpServers object.")
    parser.add_argument("--link", action="store_true", help="Print a VS Code import link for review.")
    opts = parser.parse_args(args)
    if opts.link and opts.client != "vscode":
        parser.error("--link requires --client vscode")
    for path in (server["command"], server["args"][-1]):
        if not Path(path).is_absolute() or not Path(path).is_file():
            raise RuntimeError("Install SkyUse on this computer before exporting an MCP profile.")
    config = profile(opts.client or "claude", server)
    if opts.link:
        data = {"name": "skyuse", **config["servers"]["skyuse"]}
        print("vscode:mcp/install?" + quote(json.dumps(data, separators=(",", ":")), safe=""))
    else:
        print(json.dumps(config, indent=2))
    return 0


def connect_cline(server, destination):
    """For a fresh Cline CLI profile only. Existing settings are never rewritten."""
    if not destination.is_absolute() or destination.name != "cline_mcp_settings.json" or destination.is_symlink():
        raise ValueError("Check the absolute Cline CLI settings path.")
    expected = profile("cline-cli", server)
    destination.parent.mkdir(exist_ok=True, parents=True)
    data = (json.dumps(expected, indent=2) + "\n").encode()
    try:
        # Publish a complete file exclusively. A concurrent host always wins.
        import os
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
            staged = Path(handle.name)
            try:
                handle.write(data)
                handle.flush()
            except OSError:
                handle.close()
                staged.unlink(missing_ok=True)
                raise
        try:
            os.link(staged, destination)
        finally:
            staged.unlink(missing_ok=True)
    except FileExistsError:
        # Only an exact byte match to the entry we create counts as a no-op.
        if destination.is_file() and not destination.is_symlink() and destination.stat().st_size == len(data):
            if destination.read_bytes() == data:
                return False
        raise RuntimeError("Cline settings already exist. Merge the output of config --client cline-cli in the host.") from None
    return True


def _cline_windows_arg(value: str) -> str:
    """Cline CLI on Windows joins these arguments for cmd.exe (shell: true)."""
    if not value.isprintable() or any(char in value for char in '"%!') or value.endswith("\\"):
        raise ValueError("This path cannot be safely represented in Cline CLI on Windows.")
    if not value or any(char.isspace() or char in "&|<>^()" for char in value):
        return f'"{value}"'
    return value


def profile(client: str, server: dict) -> dict:
    """Format bootstrap.server() without reading settings or passing on unrelated fields."""
    if not isinstance(client, str) or client not in CLIENTS:
        raise ValueError("Unknown MCP client.")
    if not isinstance(server, dict):
        raise ValueError("Expected a local MCP server entry.")
    command, args = server.get("command"), server.get("args")
    if not isinstance(command, str) or not command.strip() or "://" in command or "\0" in command:
        raise ValueError("Expected a local executable.")
    if not isinstance(args, list) or any(not isinstance(arg, str) or "\0" in arg for arg in args):
        raise ValueError("Expected a list of string arguments.")

    if client == "opencode":
        entry = {"type": "local", "command": [command, *args]}
        return {"mcp": {"servers": {"skyuse": entry}}}

    entry = {"command": command, "args": args.copy()}
    if client == "zed":
        return {"context_servers": {"skyuse": entry}}
    if client == "cline-cli":
        if PureWindowsPath(command).is_absolute():
            entry = {"command": _cline_windows_arg(command),
                     "args": [_cline_windows_arg(value) for value in args]}
        return {"mcpServers": {"skyuse": {"transport": {"type": "stdio", **entry}}}}
    if client in ("vscode", "cursor"):
        entry["type"] = "stdio"
    elif client == "antigravity":
        entry["enabledTools"] = list(_TOOLS)
    elif client == "copilot":
        entry["type"] = "local"
        entry["tools"] = list(_TOOLS)
    section = "servers" if client == "vscode" else "mcpServers"
    return {section: {"skyuse": entry}}
