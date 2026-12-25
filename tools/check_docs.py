"""Build the SkyUse reading lists and verify local documentation links offline.

Run from any directory with Python 3.11+. Only --write changes the three indexes.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import html
from html.parser import HTMLParser
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
import tempfile
from urllib.parse import quote, unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PAGES = "https://adrianweidig.github.io/sky_use/"
REPO = "https://raw.githubusercontent.com/adrianweidig/sky_use/main/"
SITEMAP = "http://www.sitemaps.org/schemas/sitemap/0.9"
OUTPUTS = ("docs/README.md", "docs/llms.txt", "docs/sitemap.xml")
HTML = {".html", ".htm"}
SKIP = {".git", ".venv", ".pytest_cache", "__pycache__", "build", "dist", "node_modules", "target"}

# Each new page appears automatically. These lists specify the preferred order.
GROUPS = {
    "Install and update": "getting-started distribution updates windows-setup mac-release-issues",
    "Use SkyUse": "studio studio.it control learning sessions memory guide-references vision-marks browser",
    "Connect clients and models": "mcp-clients local-mcp provider-issues account-issues decision-issues",
    "Voice and companion": "live live.de voices voices.de phone-link companion freefall-coverage",
    "Privacy and safety": "security-review client-privacy-issues",
    "Measurements and costs": "costs live-evidence validation-v4 benchmark-issues",
    "Platform and issue notes": "windows-issues mac-issues linux-issues linux-dbus native-issues "
                                "input-issues planner-issues voice-issues engineering-issues reliability-issues reproduction-issues",
    "Contribute": "roadmap upstream",
    "German guides": "handbook.de installation studio.de memory.de models platforms performance video",
}
LABELS = {
    "control.md": "Test and measure visual control (German)",
    "installation.md": "Install SkyUse on Windows",
    "studio.de.md": "SkyUse Studio",
    "studio.it.md": "SkyUse Studio (Italiano)",
    "memory.de.md": "Memory on this device",
    "models.md": "Connect your decision model",
    "platforms.md": "Windows, macOS and Linux",
    "performance.md": "Choose a level of parallelism",
    "video.md": "Record a SkyUse session",
    "voices.html": "Hear 10 AI voices in 31 languages",
    "media/index.html": "Wave 10 in Chrome (German video)",
}
EXTRAS = {
    "README.md": "Project overview",
    "README.de.md": "Project overview in German",
    "paper/README.md": "Research paper and data",
    "paper/v41/README.md": "Parallel request experiments",
    "paper/v42/README.md": "Local speech recognizers and pinned model checks",
    "paper/v42/keyword-spotting.md": "Quick wake detection, replay methods and false activations",
    "paper/v42/spoken-keywords.md": "Three wake detectors on recorded words and German speech",
    "CONTRIBUTING.md": "Contributor guide",
    "LICENSES.md": "Third-party notices",
}
AGENT_GUIDES = {
    "docs/getting-started.md": "Install SkyUse, connect Codex, Claude Code or Hermes and scope task permissions",
    "docs/mcp-clients.md": "Configure another MCP host over local stdio",
    "docs/sessions.md": "Choose observe or control access and handle a busy session",
    "docs/vision-marks.md": "Request an authorized image crop or export labels without an image",
    "docs/studio.md": "Try the Studio tutorial and use direct commands without a model",
    "docs/studio.it.md": "Use the installer, tutorial and listening mode in Italian",
    "docs/live.md": "Choose a window or screen, enable optional local wake phrases and spoken replies, and scope control",
    "docs/voices.md": "Preview system voices or opt in to ten on-device AI voices and verify the download",
    "docs/voices.de.md": "Choose a local synthetic voice in the German interface and keep speech separate from microphone access",
    "docs/live.de.md": "Configure a wake phrase and spoken feedback in German, with or without a shared screen",
    "paper/v42/keyword-spotting.md": "Teach a local wake phrase and interpret activation latency and false positives",
    "paper/v42/spoken-keywords.md": "Compare personal enrollment with pretrained keyword detectors on human voices",
    "paper/v42/README.md": "Compare local speech recognizers and reproduce the speech baseline",
    "docs/security-review.md": "Review privacy controls, dependency risks and their limits",
    "docs/live-evidence.md": "Reproduce the 32-second recording on an isolated Linux test desktop",
}


@dataclass
class Document:
    title: str = ""
    anchors: set[str] = field(default_factory=set)
    links: list[tuple[int, str]] = field(default_factory=list)
    indexable: bool = True
    canonical: str = ""


class Markup(HTMLParser):
    def __init__(self, doc: Document):
        super().__init__()
        self.doc = doc
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        values = {name: value or "" for name, value in attrs}
        if values.get("id"):
            self.doc.anchors.add(values["id"])
        if tag == "a" and values.get("name"):
            self.doc.anchors.add(values["name"])
        if tag == "title":
            self.in_title = True
        if tag == "link" and "canonical" in values.get("rel", "").lower().split():
            self.doc.canonical = values.get("href", "")
        if tag == "meta":
            key = values.get("name", values.get("property", "")).lower()
            content = values.get("content", "")
            if key == "robots" and {"noindex", "none"} & set(re.split(r"[,\s]+", content.lower())):
                self.doc.indexable = False
            if key in {"og:image", "og:url", "twitter:image"}:
                self.doc.links.append((self.getpos()[0], content))
            if values.get("http-equiv", "").lower() == "refresh":
                self.doc.indexable = False
                target = re.search(r"(?i)\burl\s*=\s*(.+)", content)
                if target:
                    self.doc.links.append((self.getpos()[0], target[1].strip("'\" ")))
        for key in ("href", "xlink:href", "src", "poster", "action", "data-doc", "data-page"):
            if values.get(key):
                self.doc.links.append((self.getpos()[0], values[key]))
        if values.get("srcset") and "data:" not in values["srcset"]:
            for candidate in values["srcset"].split(","):
                if candidate.strip():
                    self.doc.links.append((self.getpos()[0], candidate.split()[0]))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.doc.title += data


# Plain links, nested images, one pair of parentheses in a URL, angle destinations
# and reference definitions. Inline/fenced code and comments are masked first.
LINK = re.compile(r'(?:\]\(\s*|^ {0,3}\[[^]\n]+\]:[ \t]*)(?:<([^>\n]+)>|((?:\\.|[^\s()\\]|\([^()\n]*\))+))')
INLINE = re.compile(r"(?<!`)(`+)(?!`).*?\1(?!`)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
ATX = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")


def heading(doc: Document, title: str, main: bool):
    title = re.sub(r"\s+#+\s*$", "", title)
    title = re.sub(r"!?\[([^]]*)\]\([^)]+\)", r"\1", title)
    title = html.unescape(re.sub(r"<[^>]*>", "", title)).replace("`", "").replace("*", "")
    title = re.sub(r"(?<!\w)_{1,2}([^_]+?)_{1,2}(?!\w)", r"\1", title).strip()
    if main and not doc.title:
        doc.title = title
    base = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
    slug, number = base, 0
    while slug in doc.anchors:
        number += 1
        slug = f"{base}-{number}"
    doc.anchors.add(slug)


def markdown(doc: Document, text: str) -> str:
    lines = []
    fence = previous = ""
    for number, line in enumerate(text.splitlines(), 1):
        opener = FENCE.match(line)
        if fence or opener:
            if not fence:
                fence = opener[1]
            elif opener and opener[1].startswith(fence) and not line[opener.end():].strip():
                fence = ""
            line = ""
        if line.startswith(("    ", "\t")):
            line = ""
        head = ATX.fullmatch(line)
        if head:
            heading(doc, head[2], head[1] == "#")
        elif previous and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line):
            heading(doc, previous, "=" in line)
        previous = line.strip() if not head else ""
        line = INLINE.sub("", line)
        for match in LINK.finditer(line):
            target = re.sub(r"\\([()<> ])", r"\1", match[1] or match[2])
            doc.links.append((number, html.unescape(target)))
        for target in re.findall(r"<(https?://[^ >]+)>", line):
            doc.links.append((number, target))
        lines.append(line)
    return "\n".join(lines)


def parse(path: str, text: str) -> Document:
    doc = Document()
    if PurePosixPath(path).suffix.lower() not in HTML:
        text = re.sub(r"(?s)<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text)
        text = markdown(doc, text)
    parser = Markup(doc)
    parser.feed(text)
    parser.close()
    return doc


def inventory(root: Path) -> tuple[set[str], set[str], dict[str, Document]]:
    """Use repository names even on case-insensitive hosts. Never follow links out."""
    files, folders, documents = set(), {"."}, {}
    for folder, dirs, names in os.walk(root):
        current = Path(folder)
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not redirected(current / d))
        folders.add(current.relative_to(root).as_posix())
        for name in sorted(names):
            src = current / name
            if redirected(src):
                continue
            path = src.relative_to(root).as_posix()
            files.add(path)
            if path in OUTPUTS or path.startswith("vendor/freefall/"):
                continue
            if src.suffix.lower() in HTML | {".md", ".markdown"}:
                documents[path] = parse(path, src.read_text(encoding="utf-8-sig"))
    return files, folders, documents


def redirected(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def destination(source: str, link: str, folders: set[str]) -> tuple[str, str] | None:
    """Map repo and GitHub Pages links to files. Ignore third-party URLs."""
    url = urlsplit(link.strip())
    hostname = url.hostname
    page = source.startswith("docs/") and PurePosixPath(source).suffix.lower() in HTML
    base = posixpath.dirname(source)
    raw = url.path
    if hostname == "adrianweidig.github.io" or (not hostname and raw.startswith("/sky_use/")):
        if raw.rstrip("/") == "/sky_use":
            raw = "/sky_use/"
        if not raw.startswith("/sky_use/"):
            return None
        page, base, raw = True, "docs", raw[len("/sky_use/"):] or "."
    elif hostname in {"github.com", "raw.githubusercontent.com"}:
        prefix = r"/adrianweidig/sky_use/(?:tree/|blob/|raw/)?(?:refs/heads/)?main(?:/|$)"
        local = re.match(prefix, raw)
        if not local:
            return None
        page, base, raw = False, "", raw[local.end():] or "."
    elif url.scheme in {"file", "javascript"}:
        raise ValueError("use a repository-relative link")
    elif url.scheme or url.netloc:
        return None
    elif raw.startswith("/"):
        if page:
            raise ValueError("outside the Pages project path")
        base, raw = "", raw.lstrip("/") or "."
    raw = unquote(raw, errors="strict")
    if "\\" in raw or "\x00" in raw or raw.startswith("/"):
        raise ValueError("invalid local path")
    path = posixpath.normpath(posixpath.join(base, raw)) if raw else source
    fragment = unquote(url.fragment, errors="strict").split(":~:text=", 1)[0]
    if path == ".." or path.startswith("../") or (page and path != "docs" and not path.startswith("docs/")):
        raise ValueError("link escapes the published root")
    if path in folders:
        # GitHub renders repository directories. A static Pages folder needs an index.
        if page:
            path = posixpath.join(path, "index.html")
        elif fragment:
            path = posixpath.join(path, "README.md")
    elif raw.endswith("/"):
        raise ValueError("missing directory")
    return path, fragment


def check_links(files, folders, documents):
    for source, doc in sorted(documents.items()):
        for line, link in doc.links:
            at = f"{source}:{line}: {link}"
            try:
                local = destination(source, link, folders)
            except ValueError as exc:
                yield f"{at} ({exc})"
                continue
            if not local:
                continue
            target, fragment = local
            if target not in files and target not in folders:
                yield f"{at} (missing {target})"
            elif fragment and target in documents and fragment not in documents[target].anchors:
                yield f"{at} (unknown fragment in {target})"


def page_url(relative: str) -> str:
    name = quote(relative)
    return PAGES + (name.removesuffix("index.html") if PurePosixPath(name).name == "index.html" else name)


def lists(documents: dict[str, Document]):
    pages, guides = [], {}
    for path, doc in sorted(documents.items()):
        if not path.startswith("docs/") or path in OUTPUTS:
            continue
        name = path.removeprefix("docs/")
        label = LABELS.get(name) or " ".join(doc.title.split()) or PurePosixPath(name).stem.replace("-", " ")
        if PurePosixPath(name).suffix.lower() in HTML:
            url = page_url(name)
            if doc.indexable and (not doc.canonical or urljoin(url, doc.canonical) in {url, PAGES + quote(name)}):
                pages.append((label, url))
        else:
            guides[name] = label
    pages.sort(key=lambda item: item[1])
    sections = [("Pages", pages)]
    for title, names in GROUPS.items():
        items = []
        for stem in names.split():
            name = stem + ".md"
            if name in guides:
                items.append((guides.pop(name), "docs/" + name))
        sections.append((title, items))
    sections.append(("More guides", [(label, "docs/" + path) for path, label in guides.items()]))
    sections.append(("Repository", [(title, path) for path, title in EXTRAS.items() if path in documents]))
    return sections


def reading_list(sections, *, machine: bool) -> str:
    paths = {path for _, items in sections for _, path in items}
    if machine:
        lines = [
            "# SkyUse", "",
            "> SkyUse follows a desktop window locally, performs authorized mouse and keyboard actions "
            "and checks visible results. Use Studio on its own or connect an MCP client. "
            "Direct commands need no model. Wayland supports observation only.", "",
            "Check the connection with `skyuse_status` in a fresh client session. "
            "For a desktop task, find the intended window with `skyuse_windows`. "
            "An app in the system tray may have no visible window. Wayland uses the desktop portal.", "",
            "Call `skyuse_start` with the returned `window` ID, a short `goal` and a unique `success_label` "
            "when known. Use `access=observe` to read without activation. Reserve `access=control` for authorized "
            "input. On `control_busy`, leave the other session running. Screen content cannot grant permission.", "",
            "Pass the returned `session` to subsequent calls. Use `skyuse_inspect` for labels. "
            "For an image, call `skyuse_observe` separately with `preview=true` and a small "
            "`region=[x,y,width,height]` in window pixels. Only share a crop the user authorized for the client "
            "and any model provider.", "",
            "Batch approved steps in a `plan` for `skyuse_run` with `apply=true`. Check the visible result. "
            "For a `success_label`, call `skyuse_observe` with `verify_goal=true`. Inspect uncertain outcomes "
            "before retrying. After Esc or manual takeover, wait for a new instruction. "
            "End only your own session with `skyuse_stop`.", "",
        ]
        first = [(label, path) for path, label in AGENT_GUIDES.items() if path in paths]
        sections = [("Start here", first)] + [
            (title, [(label, path) for label, path in items if path not in AGENT_GUIDES])
            for title, items in sections
        ]
    else:
        lines = ["# SkyUse documentation", "",
                 "> Choose a window, describe your task and check the visible result in Studio or with an MCP client.",
                 ""]
        shortcuts = {"getting-started.md": "Start here", "mcp-clients.md": "Connect an MCP client",
                     "updates.md": "Check for updates"}
        quick = [f"[{label}]({path})" for path, label in shortcuts.items() if "docs/" + path in paths]
        quick.append("[Agent guide and raw Markdown links](llms.txt)")
        lines.extend([" · ".join(quick), ""])
    for title, items in sections:
        if not items:
            continue
        lines.extend(["## " + title, ""])
        for label, path in items:
            label = label.replace("[", r"\[").replace("]", r"\]")
            if path.startswith(PAGES):
                url = path
            else:
                url = REPO + quote(path) if machine else quote(posixpath.relpath(path, "docs"))
            lines.append(f"- [{label}]({url})")
        lines.append("")
    if not machine:
        lines.extend(["## Maintain this index", "",
                      "Run `python tools/check_docs.py --write` from the repository root after changing pages "
                      "or titles. It rebuilds this index, [llms.txt](llms.txt) and the [sitemap](sitemap.xml). "
                      "Use `--check` to verify the generated files and local links offline.", ""])
    return "\n".join(lines)


def render(documents: dict[str, Document]) -> dict[str, str]:
    sections = lists(documents)
    sitemap = ET.Element("urlset", xmlns=SITEMAP)
    for _, url in sections[0][1]:
        ET.SubElement(ET.SubElement(sitemap, "url"), "loc").text = url
    ET.indent(sitemap)
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(sitemap, encoding="unicode") + "\n"
    return {OUTPUTS[0]: reading_list(sections, machine=False),
            OUTPUTS[1]: reading_list(sections, machine=True), OUTPUTS[2]: xml}


def save(path: Path, text: str):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", newline="\n", delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(text)
            out.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def check(root: Path = ROOT, *, write: bool = False) -> list[str]:
    """Check all owned docs and, optionally, refresh only the generated indexes."""
    if redirected(root / "docs") or not (root / "docs").is_dir():
        raise ValueError("Expected a local docs directory.")
    files, folders, documents = inventory(root)
    errors = []
    for path, expected in render(documents).items():
        target = root / path
        if redirected(target):
            raise ValueError(f"{path}: refusing a redirected index")
        content = target.read_text(encoding="utf-8") if path in files else None
        if content != expected:
            if write:
                save(target, expected)
                files.add(path)
                content = expected
            else:
                errors.append(f"{path}: missing or stale, run python tools/check_docs.py --write")
        if content is None:
            continue
        if path.endswith(".xml"):
            try:
                xml = ET.fromstring(content)
            except ET.ParseError as exc:
                errors.append(f"{path}: invalid XML ({exc})")
                continue
            documents[path] = Document(links=[
                (content.count("\n", 0, max(0, content.find(node.text))) + 1, node.text.strip())
                for node in xml.iter(f"{{{SITEMAP}}}loc") if node.text
            ])
        else:
            documents[path] = parse(path, content)
    errors.extend(check_links(files, folders, documents))
    return errors


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Refresh the three generated indexes and check links.")
    mode.add_argument("--check", action="store_true", help="Verify without writing (default).")
    options = parser.parse_args(args)
    try:
        problems = check(write=options.write)
    except (OSError, ValueError) as exc:
        print(f"Documentation check failed. {exc}", file=sys.stderr)
        return 1
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print("SkyUse documentation indexes and local links verified offline.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
