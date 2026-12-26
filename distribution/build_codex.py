"""Build or reproduce the local Codex preview from the tracked source. Requires Python 3.11+."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("distribution/codex")
ENTRIES = (
    "plugin.json", "mcp.json", "skills/skyuse/SKILL.md",
    "server/backend.cjs", "server/contract.cjs", "server/index.cjs", "server/session.cjs",
)
SCHEMA = "https://agent-plugins.org/schemas/1.0.0/"
SITE = "https://adrianweidig.github.io/sky_use/"
LOGO = "assets/skyuse.png"
VIDEO = "media/skyuse-codex-review.mp4"
COMMAND = {"type": "stdio", "command": "node", "args": ["${PLUGIN_ROOT}/server/index.cjs"],
           "cwd": "${PLUGIN_ROOT}"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_file(root, name, maximum=1 << 20):
    path = root
    for part in Path(name).parts:
        path = path / part
        require(not path.is_symlink() and not getattr(path, "is_junction", lambda: False)(),
                f"Linked path in preview source: {name}")
    require(path.is_file() and path.resolve().is_relative_to(root) and 0 < path.stat().st_size <= maximum,
            f"Missing or invalid preview source: {name}")
    return path.read_bytes()


def check_text(value, size):
    return isinstance(value, str) and 0 < len(value.strip()) <= size and len(value) <= size


def validate(files, root=ROOT):
    plugin = json.loads(files["plugin.json"])
    require((plugin["$schema"], plugin["name"], plugin["license"]) ==
            (SCHEMA + "plugin.schema.json", "skyuse", "PolyForm-Noncommercial-1.0.0"), "Unexpected manifest")
    release = json.loads(read_file(root, "package.json"))
    require(re.fullmatch(r"4\.[0-9]+\.[0-9]+", plugin["version"]), "Missing preview version")
    require(release["name"] == plugin["name"] and release["version"] == plugin["version"],
            "Preview name and version must match package.json")
    require(json.loads(files["mcp.json"]) ==
            {"$schema": SCHEMA + "mcp.schema.json", "mcpServers": {"skyuse": COMMAND}},
            "Expected one local stdio server with a fixed entry point")
    ext = plugin["extensions"]["com.openai"]
    ui = ext["interface"]
    require(ui["logo"] == ui["composerIcon"] == "./" + LOGO, "Unexpected icon path")
    for field, limit in (("displayName", 30), ("shortDescription", 30),
                         ("longDescription", 4000), ("defaultPrompt", 128)):
        require(check_text(ui[field], limit), f"Invalid {field}")
    for field, page in (("websiteURL", ""), ("privacyPolicyURL", "privacy.html"),
                        ("supportURL", "support.html"), ("termsOfServiceURL", "terms.html")):
        require(ui[field] == SITE + "plugin/" + page, f"Unexpected {field}")
    review = ext["review"]
    require(review["demo_recording_url"] == SITE + VIDEO and review["commerce"] is False,
            "Check recording and commerce declaration")
    positive, negative = (review["test_cases"][key] for key in ("positive", "negative"))
    require(len(positive) == 5 and len(negative) == 3 and
            [case["prompt"] for case in positive] == review["prompts"], "Expected five demos and three refusals")
    require(len({" ".join(case["prompt"].casefold().split()) for case in positive + negative}) == 8,
            "Repeated review prompt")
    for case in positive + negative:
        for field in ("description", "prompt"):
            require(check_text(case[field], 4000), f"Invalid review {field}")
    for case in positive:
        for field in ("tools_triggered", "expected_behavior"):
            require(check_text(case[field], 4000), f"Missing {field}")
    for entry in ext["publication"]["translations"].values():
        require(check_text(entry["subtitle"], 30) and check_text(entry["description"], 4000),
                "Check translated listing")
    icon = files[LOGO]
    require(icon.startswith(b"\x89PNG\r\n\x1a\n") and len(icon) >= 24 and
            struct.unpack(">II", icon[16:24]) == (512, 512), "Expected the 512px SkyUse icon")
    require(files["skills/skyuse/SKILL.md"].startswith(b"---\nname: skyuse\n"), "Invalid skill metadata")


def payload(root=ROOT):
    root = root.resolve()
    # Read individual names only. Extra files in a developer checkout never enter the archive.
    files = {name: read_file(root, PACKAGE / name) for name in ENTRIES}
    files[LOGO] = read_file(root, "docs/media/skyuse-mcp.png")
    files["LICENSE"] = read_file(root, "LICENSE")
    notice, = [line for line in read_file(root, "LICENSES.md").splitlines() if line.startswith(b"Required Notice: ")]
    require(notice in read_file(root, "COMMERCIAL.md").splitlines(), "Inconsistent Required Notice")
    files["NOTICE"] = notice + b"\n"
    for name in list(files):
        if name != LOGO:
            files[name] = files[name].decode("utf-8").replace("\r\n", "\n").encode()
    for page in ("index.html", "privacy.html", "support.html", "terms.html"):
        read_file(root, "docs/plugin/" + page)
    read_file(root, "docs/" + VIDEO, maximum=10 << 20)
    validate(files, root)
    return files


def build(root=ROOT):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        for name, blob in sorted(payload(root).items()):
            # Stored entries, a fixed timestamp and portable file modes produce the
            # same bytes across supported Python and zlib versions.
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, blob, compress_type=zipfile.ZIP_STORED)
    return result.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true", help="Compare an existing ZIP with a fresh build.")
    parser.add_argument("archive", type=Path, help="Local ZIP to create or check.")
    args = parser.parse_args(argv)
    try:
        data = build()
        if args.check:
            require(args.archive.stat().st_size == len(data) and args.archive.read_bytes() == data,
                    "Preview differs from this checkout")
        else:
            with args.archive.open("xb") as target:
                target.write(data)
    except (OSError, KeyError, ValueError, TypeError) as err:
        parser.error(str(err))
    print(hashlib.sha256(data).hexdigest(), args.archive.name)


if __name__ == "__main__":
    main()
