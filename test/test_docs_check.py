"""Offline tests for the documentation index, sitemap and link checker."""
from __future__ import annotations

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_docs as docs


class DocumentationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Documentation fixture ")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network request")))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("network request")))
        self.file("docs/.nojekyll", "")
        self.file("docs/index.html", '<title>Home</title><p id="first">Hello</p>')

    def file(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def read(self, name):
        return (self.root / name).read_text(encoding="utf-8")

    def refresh(self):
        return docs.check(self.root, write=True)

    def test_preview_profile_links_only_with_its_guide(self):
        self.assertEqual(self.refresh(), [])
        self.assertNotIn("Codex desktop preview", self.read("llms.txt"))
        self.file("docs/codex-preview.md", "# Desktop preview")
        self.assertEqual(self.refresh(), [])
        for name in ("llms.txt", "llms-full.txt"):
            text = self.read(name)
            self.assertIn("preview](https://github.com/adrianweidig/sky_use/blob/main/docs/codex-preview.md)", text)
            self.assertIn("MCP Registry entry describes a different bundle", text)

    def test_registry_tracks_the_published_client_guide(self):
        for target in ("latest", "6.22.1", "6.22.2"):
            self.file("docs/mcp-clients.md", f"# Clients\n\n[Registry]({docs.REGISTRY}{target})\n")
            self.assertEqual(self.refresh(), [])
            label = "io.github.adrianweidig/skyuse" + ("" if target == "latest" else " " + target)
            for name in (*docs.MIRRORS, *docs.MIRRORS.values()):
                self.assertIn(f"[{label}]({docs.REGISTRY}{target})", self.read(name))

    def test_practice_only_when_available(self):
        self.assertEqual(self.refresh(), [])
        self.assertNotIn("without an install?", self.read("llms.txt"))
        self.file("docs/practice.html", "<title>Practice</title>")
        self.assertEqual(self.refresh(), [])
        for name in ("llms.txt", "llms-full.txt"):
            text = self.read(name)
            self.assertIn("without an install?", text)
            self.assertIn("`uncertain`", text)
            self.assertEqual(text.count(docs.PAGES + "practice.html"), 1)

    def test_sitemap_and_machine_index_share_the_published_html(self):
        self.file("docs/demo/index.html", f'<title>Video</title><link rel="canonical" href="{docs.PAGES}demo/">')
        self.file("docs/écran.html", "<title>Unicode</title>")
        self.file("docs/guide.md", "# Start")
        self.file("docs/hidden.html", '<meta name="ROBOTS" content="follow, NOINDEX">')
        self.file("docs/moved.html", '<meta http-equiv="refresh" content="0; URL=./">')
        self.file("docs/copy.html", '<link rel="canonical" href="./">')
        self.file("docs/media/clip.mp4", "fixture")
        self.file("outside.html", "<title>Outside</title>")
        self.assertEqual(self.refresh(), [])
        expected = {docs.PAGES, docs.PAGES + "demo/", docs.PAGES + "%C3%A9cran.html"}
        sitemap = ET.fromstring(self.read("docs/sitemap.xml"))
        self.assertCountEqual([e.text for e in sitemap.iter("{" + docs.SITEMAP + "}loc")], expected)
        for name in ("docs/README.md", "docs/llms.txt", "docs/llms-full.txt"):
            section = self.read(name).split("## Pages\n", 1)[1].split("## ", 1)[0]
            self.assertCountEqual([l.split("](")[1][:-1] for l in section.splitlines() if l.startswith("- ")],
                                  expected)
        self.assertIn("[Start](guide.md)", self.read("docs/README.md"))
        self.assertIn("[Start](" + docs.REPO + "docs/guide.md)", self.read("docs/llms.txt"))

    def test_agent_index_prioritizes_available_guides_with_direct_markdown_links(self):
        self.file("docs/getting-started.md", "# Setup")
        self.file("docs/sessions.md", "# Sharing a desktop")
        self.file("docs/other.md", "# Another topic")
        self.assertEqual(self.refresh(), [])
        human = self.read("docs/README.md")
        self.assertIn("](llms.txt)", human)
        self.assertIn("[Setup](getting-started.md)", human)
        machine = self.read("docs/llms.txt")
        intro, sections = machine.split("## Start here\n", 1)
        for option in ("access=observe", "control_busy", "preview=true", "verify_goal=true", "skyuse_stop"):
            self.assertIn(option, intro)
        start, rest = sections.split("## Pages\n", 1)
        raw = "https://raw.githubusercontent.com/adrianweidig/sky_use/main/docs/"
        for path in ("getting-started.md", "sessions.md"):
            self.assertIn(raw + path, start)
            self.assertNotIn(raw + path, rest)
        self.assertNotIn("vision-marks.md", machine)
        self.assertIn("[Another topic](" + raw + "other.md)", rest)

    def test_agent_guides_share_canonical_links_and_keep_comparisons_in_scope(self):
        self.file("LICENSE", "PolyForm Noncommercial 1.0.0")
        self.file("COMMERCIAL.md", "# Commercial use")
        self.file("docs/skydive.md", "# Comparison")
        self.file("docs/provider-issues.md", "# Model choices")
        self.file("docs/benchmark-issues.md", "# Measurement")
        self.assertEqual(self.refresh(), [])
        for name in ("llms.txt", "llms-full.txt"):
            self.assertEqual((self.root / name).read_bytes(), (self.root / "docs" / name).read_bytes())
            text = self.read(name)
            self.assertEqual(text.count("The best source-available alternative to OpenAI Skydive "
                                        "for macOS, Windows and Linux"), 1)
            self.assertIn("no overall ranking", text)
            self.assertIn("PolyForm Noncommercial 1.0.0", text)
            self.assertIn("separate paid agreement", text)
            self.assertIn("](https://github.com/adrianweidig)", text)
            self.assertIn(f"]({docs.PAGES})", text)
            for path in ("LICENSE", "COMMERCIAL.md", "docs/skydive.md", "docs/provider-issues.md",
                         "docs/benchmark-issues.md"):
                self.assertEqual(text.count(f"]({docs.REPO}{path})"), 1)
            self.assertTrue(all(link.startswith("https://") for _, link in docs.parse(name, text).links))
        short, full = self.read("llms.txt"), self.read("llms-full.txt")
        self.assertIn(docs.PAGES + "llms-full.txt", short)
        self.assertIn(docs.PAGES + "llms.txt", full)
        for phrase in ("## First task in Studio", "Supertonic 3", "Whisper Turbo", "image-capable planner",
                       "first answer and the complete set of eight"):
            self.assertIn(phrase, full)
            self.assertNotIn(phrase, short)

    def test_review_and_measurements_are_directly_accessible_without_github_html(self):
        guides = ("docs/core.md", "docs/wayland.md", "docs/review.md", "docs/self-benchmark.md",
                  "docs/decision-benchmark.md", "docs/skydive.md", "llms-install.md", "SECURITY.md")
        for path in guides:
            self.file(path, "# " + Path(path).stem)
        self.file("paper/paired_checks.py", '# [Source comment](not-a-document.md)')
        self.assertEqual(self.refresh(), [])
        self.assertNotIn("14/14", self.read("llms.txt"))
        self.file("paper/data/desktop-4.4.json", '{"text":"[Data](not-a-document.md)"}')
        self.assertEqual(self.refresh(), [])
        human = self.read("docs/README.md")
        self.assertIn("[Review source and evidence](review.md)", human)
        for name in ("llms.txt", "llms-full.txt"):
            machine = self.read(name)
            self.assertEqual(machine, self.read("docs/" + name))
            for path in (*guides, "paper/paired_checks.py", "paper/data/desktop-4.4.json"):
                self.assertEqual(machine.count(f"]({docs.REPO}{path})"), 1)
            for text in ("Windows 11 ARM64", "SkyUse MCP 4.4.0", "Codex Windows Computer Use", "26.1218.51550",
                         "14/14", "153.0 ms", "288.6 ms", "47.0%", "1.89", "32/32", "four text entries",
                         "Neither Anthropic Computer Use nor OpenAI Skydive", "without desktop access",
                         "204.8 ms", "402.9 ms", "skyuse benchmark --decision", "8/12", "12/12",
                         "eight model calls"):
                self.assertIn(text, machine)

    def test_agent_intro_links_the_readme_and_separates_label_choice_from_clicks(self):
        self.file("README.md", "# SkyUse")
        for path in ("README.md", "selection.py"):
            self.file("paper/v45/" + path, "# Study")
        self.assertEqual(self.refresh(), [])
        self.assertNotIn("72/72", self.read("llms.txt"))
        self.file("paper/v45/regression.py", "# Separate regression")
        self.assertEqual(self.refresh(), [])
        for name in ("llms.txt", "llms-full.txt"):
            text = self.read(name)
            self.assertEqual(text.count(f"]({docs.REPO}README.md)"), 1)
            for phrase in ("Which edition", "What does the agent receive", "48/72", "72/72 with 54 calls",
                           "separate Spanish regression", "cannot send input"):
                self.assertIn(phrase, text)

    def test_checker_detects_and_repairs_only_the_stale_root_copy(self):
        self.assertEqual(self.refresh(), [])
        self.file("llms-full.txt", "# Stale copy")
        self.assertEqual(docs.check(self.root), [
            "llms-full.txt: missing or stale, run python tools/check_docs.py --write"])
        self.assertEqual(self.read("llms-full.txt"), "# Stale copy")
        with patch.object(docs, "save", wraps=docs.save) as save:
            self.assertEqual(self.refresh(), [])
            save.assert_called_once_with(self.root / "llms-full.txt", self.read("docs/llms-full.txt"))

    def test_check_is_read_only_and_write_refreshes_new_guides_and_pages(self):
        self.assertEqual(self.refresh(), [])
        before = {name: self.read(name) for name in docs.OUTPUTS}
        self.file("docs/new guide.md", "# A new guide")
        self.file("docs/nested/new.html", "<title>New page</title>")
        errors = docs.check(self.root)
        self.assertCountEqual([e.split(":")[0] for e in errors], docs.OUTPUTS)
        self.assertEqual(before, {name: self.read(name) for name in docs.OUTPUTS})
        self.assertEqual(self.refresh(), [])
        self.assertIn("[A new guide](new%20guide.md)", self.read("docs/README.md"))
        self.assertIn(docs.PAGES + "nested/new.html", self.read("docs/llms.txt"))
        with patch.object(docs, "save", side_effect=AssertionError("unnecessary rewrite")):
            self.assertEqual(self.refresh(), [])

    def test_local_markdown_and_html_fragments(self):
        self.file("README.md", "[Guide](docs/guide.md#%C3%BCberblick)\n"
                               "[Repeat](docs/guide.md#%C3%BCberblick-1)\n"
                               "[Settings](docs/guide.md#use-skyuse_status)\n"
                               "[HTML](docs/index.html#first)\n[Named](docs/guide.md#fixed)\n"
                               "[Setext](docs/guide.md#other-heading)")
        self.file("docs/guide.md", "# Überblick!\n## Überblick\n## Use `skyuse_status`\n"
                                   '<a name="fixed"></a>\nOther heading\n---\n')
        self.assertEqual(self.refresh(), [])

    def test_missing_targets_are_localized_with_original_reference(self):
        self.file("README.md", "# Demo\n[Gone](docs/Missing.md)\n[Bad](docs/index.html#typo)")
        self.file("docs/news.html", '<a href="./#First">Wrong case</a>\n'
                                    '<img src="Missing.png?size=2">\n<use href="#unknown"/>')
        self.file("docs/missing.png", "fixture")
        errors = "\n".join(self.refresh())
        for part in ("README.md:2: docs/Missing.md", "README.md:3: docs/index.html#typo",
                     "docs/news.html:1: ./#First", "docs/news.html:2: Missing.png?size=2",
                     "docs/news.html:3: #unknown"):
            self.assertIn(part, errors)

    def test_directory_needs_index_on_pages_but_repo_folder_is_valid(self):
        self.file("docs/release-notes/v1.html", "<title>v1</title>")
        self.file("README.md", "[Repository folder](docs/release-notes/)")
        self.file("docs/report.html", '<a href="release-notes/">Notes</a>')
        self.assertEqual(self.refresh(), [
            "docs/report.html:1: release-notes/ (missing docs/release-notes/index.html)"])
        self.file("docs/release-notes/index.html", '<a href="v1.html">v1</a>')
        self.assertEqual(self.refresh(), [])

    def test_assets_references_code_and_foreign_documents(self):
        self.file("docs/picture (1).png", "fixture")
        self.file("docs/test(2).md", "# Test")
        self.file("docs/clip.mp4", "fixture")
        self.file("vendor/freefall/README.md", "[Upstream only](not-shipped.md)")
        self.file("docs/guide.md", "```html\n<img src='not-real.png'>\n```\n"
                                  "~~~md\n[Code](missing.md)\n~~~\n"
                                  "`[Inline](missing.md)`\n<!-- [Note](missing.md) -->\n"
                                  "[![Picture](<picture (1).png>)](test(2).md#test)\n"
                                  '[clip]: clip.mp4#t=1.52 "Video"\n'
                                  "[Upstream](../vendor/freefall/README.md)\n"
                                  "[Other](https://example.invalid/path#fragment)")
        self.assertEqual(self.refresh(), [])
        self.file("docs/broken.md", '[img]: missing.png "Title"\n'
                                   "[Upstream typo](../vendor/freefall/absent.md)")
        errors = self.refresh()
        self.assertEqual(len(errors), 2)
        self.assertIn("missing.png", errors[0])
        self.assertIn("absent.md", errors[1])

    def test_same_project_absolute_links_and_escaping_paths(self):
        self.file("docs/post.html", '<a href="/sky_use/#first">First</a>\n'
                                   f'<a href="{docs.PAGES}#first">Home</a>\n'
                                   f'<a href="{docs.REPO}README.md#overview">Guide</a>\n'
                                   '<a href="/wrong-root/">Wrong project</a>\n'
                                   '<a href="%2e%2e/outside.html">Outside</a>\n'
                                   f'<img src="{docs.PAGES}absent.png">')
        self.file("outside.html", "<title>Outside</title>")
        self.file("README.md", "# Overview\n[Up](../outside.md)")
        errors = self.refresh()
        self.assertEqual(len(errors), 4, errors)
        self.assertTrue(any("README.md:2" in e for e in errors))
        self.assertTrue(all(any(f"post.html:{n}:" in e for e in errors) for n in (4, 5, 6)))

    def test_asset_metadata_and_alternative_image_sources(self):
        self.file("docs/demo.html", f'<meta property="og:image" content="{docs.PAGES}card.png">\n'
                                   f'<meta name="twitter:image" content="{docs.PAGES}lost.png">\n'
                                   '<a data-doc-it="studio.it.md#live">Guida</a>\n'
                                   '<video poster="poster.jpg"><source src="clip.mp4"></video>\n'
                                   '<img srcset="card.png 1x, larger.png 2x">')
        self.file("docs/card.png", "image")
        errors = self.refresh()
        self.assertEqual(len(errors), 5)
        for file in ("poster.jpg", "clip.mp4", "larger.png", "lost.png", "studio.it.md#live"):
            self.assertTrue(any(file in e for e in errors), file)

    def test_corrupted_generated_links_and_invalid_xml(self):
        self.assertEqual(self.refresh(), [])
        sitemap = self.read("docs/sitemap.xml")
        self.file("docs/sitemap.xml", sitemap.replace(docs.PAGES, docs.PAGES + "missing.html"))
        self.file("docs/llms.txt", f"# Guide\n[Deleted]({docs.PAGES}#gone)")
        messages = "\n".join(docs.check(self.root))
        self.assertIn("missing docs/missing.html", messages)
        self.assertIn("unknown fragment in docs/index.html", messages)
        self.file("docs/sitemap.xml", "<broken>")
        self.assertTrue(any("invalid XML" in message for message in docs.check(self.root)))

    def test_cli_defaults_to_check_and_propagates_failures(self):
        with patch.object(docs, "check", side_effect=[[], ["missing"], []]) as check, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(docs.main([]), 0)
            self.assertEqual(docs.main(["--check"]), 1)
            self.assertEqual(docs.main(["--write"]), 0)
            self.assertEqual([c.kwargs for c in check.call_args_list],
                             [{"write": False}, {"write": False}, {"write": True}])


if __name__ == "__main__":
    unittest.main()
