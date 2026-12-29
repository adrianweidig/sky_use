"""Check release declarations and public download links offline. Never publish."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "https://github.com/adrianweidig/sky_use/releases"
REGISTRY = "https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/"
DOWNLOAD = re.compile(re.escape(RELEASE) + r"/download/v([^/]+)/([\w.+-]+)")
VERSION = r"\d+\.\d+\.\d+"
MANIFESTS = (
    "distribution/codex/plugin.json", "plugins/skyuse/plugin.json",
    "plugins/skyuse/.codex-plugin/plugin.json", "plugins/skyuse/.claude-plugin/plugin.json",
    "catalog/plugins/skyuse/plugin.json", "catalog/plugins/skyuse/.codex-plugin/plugin.json",
)


def check(root=ROOT, *, published=False):
    def read(name):
        return (root / name).read_text(encoding="utf-8")

    version = json.loads(read("package.json"))["version"]
    if not re.fullmatch(VERSION, version):
        raise ValueError("Expected a numeric SkyUse version in package.json")
    # Enforce the full checklist on ordinary CI runs once the site offers direct downloads.
    published = published or 'data-preparing="true"' not in read("docs/index.html")
    for path in ("README.md", "README.de.md", "docs/distribution.md", "docs/mcp-clients.md",
                 "llms.txt", "llms-full.txt", "docs/llms.txt", "docs/llms-full.txt"):
        targets = set(re.findall(re.escape(REGISTRY) + r"([^\s)\]\"']+)", read(path)))
        if targets != {version} and (published or targets != {"latest"}):
            yield f"{path} needs the current MCP Registry record"
    for path in MANIFESTS:
        if json.loads(read(path))["version"] != version:
            yield f"{path} version does not match package.json"
    marketplace = json.loads(read(".claude-plugin/marketplace.json"))["plugins"]
    if [p["version"] for p in marketplace if p["name"] == "skyuse"] != [version]:
        yield "Claude marketplace version does not match package.json"
    for path, key in (("bootstrap.py", "VERSION"), ("scripts/skytools.py", "VERSION"),
                      ("scripts/skydive_pipeline/__init__.py", "__version__"), ("hermes/plugin.yaml", "version")):
        matches = re.findall(rf"^{key}\s*[:=]\s*['\"]?({VERSION})['\"]?\s*$", read(path), re.M)
        if matches != [version]:
            yield f"{path} must declare {version} exactly once"
    source = f"SkyUse-{version}.zip"
    windows = f"SkyUse-Setup-{version}.exe"
    core, full = f"SkyUse-Core-{version}.pyz", f"SkyUse-{version}.pyz"
    preview = "SkyUse-Codex-preview.zip"
    bundle = f"SkyUse-{version}.mcpb"
    files = {source, windows, core, full, preview, bundle, f"skyuse-{version}.tgz",
             "server.json", "SHA256SUMS", "skyuse-sbom.spdx.json"}
    expected = {
        "README.md": {core, full, windows}, "README.de.md": {core, full, windows},
        "docs/index.html": {full, windows, source}, "docs/freefall.html": {source},
        "docs/distribution.md": files - {"server.json"}, "docs/mcp-clients.md": {bundle},
        "docs/getting-started.md": {core, full, windows, source}, "docs/windows-setup.md": {windows},
        "docs/installation.md": {windows, source}, "docs/handbook.de.md": {windows, full, source},
        "docs/codex-preview.md": {preview, "SHA256SUMS"},
    }
    for path in (*expected, "llms-install.md", "docs/mac-release-issues.md", "docs/review.md",
                 "paper/README.md", "paper/opening.tex"):
        text = read(path)
        if path != "docs/freefall.html" and version not in text:
            yield f"{path} is missing the current version {version}"
        found = set()
        for tag, name in DOWNLOAD.findall(text):
            if tag != version or name not in files:
                yield f"{path} has an outdated or unknown download {tag}/{name}"
            found.add(name)
        if published:
            for name in sorted(expected.get(path, set()) - found):
                yield f"{path} needs a direct link to {name}"
            if path in {"docs/index.html", "docs/freefall.html"} and (
                    f'data-t="release" href="{RELEASE}/tag/v{version}"' not in text or "data-preparing" in text):
                yield f"{path} needs the published release notes and download state"
        if path == "docs/index.html":
            schema = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
            if not schema or json.loads(schema[1]).get("softwareVersion") != version:
                yield "Pages softwareVersion does not match package.json"
            if published and f"{RELEASE}/tag/v{version}" not in text:
                yield "Pages does not link to the current tag"
        if path == "docs/codex-preview.md" and published and not re.search(
                r"--source-digest [a-f0-9]{40}\b", text):
            yield "The preview instructions need the tested source commit"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help="Require direct links after publication.")
    args = parser.parse_args()
    errors = list(check(published=args.published))
    for error in errors:
        print(error, file=sys.stderr)
    if not errors:
        print("SkyUse release declarations and download references agree.")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
