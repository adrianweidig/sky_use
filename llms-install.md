# Install SkyUse for Cline

SkyUse is a **local stdio MCP server**. Run it on the machine that owns the desktop. Use the user's OS account. Keep existing clients and their permissions. No model, account, API key, browser extension or administrator rights are needed for direct controls.

## Before installation

1. Confirm the user wants a local SkyUse installation. If the server is already installed, use the existing connection. Never overwrite another server's settings.
2. Get the **SkyUse-Core** Python archive from [the official release](https://github.com/adrianweidig/sky_use/releases/latest) and check the digest and [GitHub provenance](https://github.com/adrianweidig/sky_use/blob/main/docs/distribution.md#check-before-opening). The commands below assume the verified file for 4.6.1 is in your working folder. With a newer version use that version's filename.
3. Use Python 3.13. On macOS 14+ and Linux install Rust and Cargo first. Read the [platform notes](https://github.com/adrianweidig/sky_use/blob/main/docs/platforms.md) for native permissions and OCR. Wayland is view-only.

## Cline CLI 3

For a fresh Cline CLI profile, run **one** command for your OS in the folder containing the verified archive. The installer uses a private virtual environment and adds only the local server. It refuses to overwrite an existing Cline configuration.

Windows

```powershell
py -3.13 SkyUse-Core-4.6.1.pyz install --client cline-cli
```

macOS or Linux

```sh
python3.13 SkyUse-Core-4.6.1.pyz install --client cline-cli
```

If Cline already has a settings file, replace `install --client cline-cli` with `config --client cline-cli` after installation. Review the JSON. Merge just `skyuse` under `mcpServers` in the active `cline_mcp_settings.json`. The current CLI uses a nested `transport` object. Never enable automatic approval.

On Windows, keep any extra quotes in the generated CLI entry. Cline CLI 3.0.77 uses the Windows command shell. If SkyUse reports an incompatible path, choose a supported install location or ask the user before changing the setup. Do not try to expand variables yourself.

## Cline extension for VS Code

Run the same installer with the argument `install` alone. Then use `config --client cline` instead of `install`. Open **MCP Servers → Configure MCP Servers** in the extension and merge the new `skyuse` entry under `mcpServers`. This format exposes `command` and `args` directly. Studio users can also copy the entry from **Connection → Connect an agent**.

## Verify

Start a fresh Cline session. Call **`skyuse_status` with no arguments** and report the SkyUse version. Do not enumerate windows or send input for this check. A missing decision service is fine. If no server appears, verify that Cline is local and that the configured interpreter and script exist. Do not commit machine-specific settings.

For a real desktop task, follow the user's scope. Start in `access=observe` for read-only work. Use input only for an authorized goal. Stop your own session on completion. Respect manual takeover and Esc.

[Other clients](https://github.com/adrianweidig/sky_use/blob/main/docs/mcp-clients.md) · [License](https://github.com/adrianweidig/sky_use/blob/main/LICENSE) · [Paid commercial use](https://github.com/adrianweidig/sky_use/blob/main/COMMERCIAL.md)
