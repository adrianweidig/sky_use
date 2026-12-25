"""Offline contract tests for the portable and ASUS release check."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import ssl
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import skyuse_update as update

RELEASES = "https://github.com/adrianweidig/sky_use/releases"
DIGEST = "sha256:" + "a" * 64


def release(tag="v4.10.0", name="SkyUse-4.10.0.pyz"):
    return {
        "draft": False, "prerelease": False, "tag_name": tag,
        "html_url": f"{RELEASES}/tag/{tag}", "body": "unused body",
        "assets": [{
            "name": name, "size": 1234, "state": "uploaded", "digest": DIGEST,
            "browser_download_url": f"{RELEASES}/download/{tag}/{name}",
            "url": "https://example.invalid/untrusted-api",
        }],
    }


def wire(doc):
    return json.dumps(doc).encode()


class Response(io.BytesIO):
    def __init__(self, body=b"", status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        # Even a regression in the CLI dispatch never makes a real GitHub request.
        self.https = self.enterContext(patch.object(update.http.client, "HTTPSConnection"))
        self.conn = self.https.return_value
        self.enterContext(patch("skydive_pipeline.__version__", "4.1.0"))
        self.conn.getresponse.return_value = Response(wire(release()))

    def error(self, code, function, *args):
        with self.assertRaises(update.UpdateError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn("sensitive-example", str(caught.exception))

    def invalid(self, code, doc):
        self.error(code, update.parse_release, wire(doc), "4.1.0")

    def cli(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = update.cli(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def test_anonymous_fixed_request_and_filtered_result(self):
        with patch.dict(os.environ, GITHUB_TOKEN="sensitive-example", GH_TOKEN="sensitive-example",
                        HTTPS_PROXY="https://example.invalid/"):
            result = update.check_update()
        self.https.assert_called_once_with("api.github.com", timeout=4)
        self.conn.request.assert_called_once_with(
            "GET", "/repos/adrianweidig/sky_use/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "SkyUse-Update-Check",
                     "Accept-Encoding": "identity", "Connection": "close"})
        self.conn.close.assert_called_once_with()
        self.assertEqual(result, {
            "ok": True, "current": "4.1.0", "version": "4.10.0", "tag": "v4.10.0",
            "status": "available", "update_available": True, "release_url": RELEASES + "/tag/v4.10.0",
            "assets": [{"name": "SkyUse-4.10.0.pyz", "size": 1234, "digest": DIGEST,
                        "url": RELEASES + "/download/v4.10.0/SkyUse-4.10.0.pyz"}],
        })

    def test_semver_and_no_downgrade(self):
        for current, expected in (("4.9.9", "available"), ("4.10.0-rc.2", "available"),
                                  ("v4.10.0+build.2", "current"), ("5.0.0-rc.1", "ahead"),
                                  ("4.10.1", "ahead")):
            with self.subTest(current=current):
                result = update.parse_release(wire(release("4.10.0")), current)
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["update_available"], expected == "available")

    def test_reject_invalid_installed_version_before_network(self):
        for current in ("4.01.0", " 4.1.0", "vv4.1.0", "4.1", "4.1.0-rc.01", "٤.1.0", "4.1.0+"):
            self.error("local_version", update.check_update, current)
        self.https.assert_not_called()

    def test_stable_releases_only(self):
        for value in (True, 0, None, "false"):
            for field in ("draft", "prerelease"):
                self.invalid("unstable", {**release(), field: value})
        self.invalid("unstable", release("v4.2.0-rc.1"))
        for bad in ("v04.1.0", "v4.1", None, 1, "v4.2.0\n"):
            self.invalid("release_version", release(bad))

    def test_plus_encoding_and_optional_digest(self):
        doc = release("v4.10.0+local", "agent+build.pyz")
        doc["html_url"] = doc["html_url"].replace("+", "%2B")
        asset = doc["assets"][0]
        asset["browser_download_url"] = asset["browser_download_url"].replace("+", "%2B")
        del asset["digest"]
        result = update.parse_release(wire(doc), "4.10.0")
        self.assertEqual(result["status"], "current")
        self.assertEqual(result["version"], "4.10.0+local")
        self.assertIsNone(result["assets"][0]["digest"])

    def test_reject_unbound_and_credentialed_urls(self):
        for rewrite in (lambda url: url.replace("https:", "http:"),
                        lambda url: url.replace("github.com", "github.com.example.invalid"),
                        lambda url: url.replace("github.com", "user@github.com"),
                        lambda url: url.replace("/sky_use/", "/other/"),
                        lambda url: url.replace("v4.10.0", "v4.10.1"),
                        lambda url: url + "?access=sensitive-example",
                        lambda url: url + "#fragment"):
            doc = release()
            self.invalid("release_url", {**doc, "html_url": rewrite(doc["html_url"])})
            asset = doc["assets"][0]
            asset["browser_download_url"] = rewrite(asset["browser_download_url"])
            self.invalid("release_url", doc)
        doc = release()
        doc["assets"][0]["browser_download_url"] += ".exe"
        self.invalid("release_url", doc)

    def test_assets_reject_ambiguous_names_and_duplicates(self):
        for name in ("", "a" * 191, "../file", "a/../b", "/tmp/file", r"C:\test", r"a\b",
                     "na me", "file:stream", "path.", "con.txt", "LPT1", "aux.dat", "a%2fb"):
            with self.subTest(name=name):
                self.invalid("asset_name", release(name=name))
        doc = release(name="app.zip")
        doc["assets"] += release(name="APP.ZIP")["assets"]
        self.invalid("asset_name", doc)

    def test_asset_metadata_requires_valid_uploads(self):
        for field, code, invalid in (
            ("digest", "asset_digest", (True, "", "sha1:" + "a" * 40, DIGEST[:-1], DIGEST[:-1] + "g")),
            ("size", "asset_size", (None, True, 0, -1, 0.1, "2", 2**31 + 1)),
            ("state", "assets", ("starter", None)),
        ):
            for value in invalid:
                doc = release()
                doc["assets"][0][field] = value
                self.invalid(code, doc)
        for assets in (None, {}, [None], [release()["assets"][0]] * 129):
            self.invalid("assets", {**release(), "assets": assets})

    def test_reject_ambiguous_or_unbounded_json(self):
        for body in (b"", b"\xff", b'{"a":1,"a":2}', b'{"n":NaN}', b"[" * 3000):
            self.error("json", update.parse_release, body, "4.1.0")
        self.error("size", update.parse_release, b" " * (update.MAX_BODY + 1), "4.1.0")

    def test_http_status_and_redirects_make_one_request(self):
        for status, expected in ((301, "redirect"), (302, "redirect"), (307, "redirect"),
                                 (308, "redirect"), (404, "not_found"), (429, "restricted"),
                                 (403, "restricted"), (500, "http")):
            self.conn.reset_mock()
            self.conn.getresponse.return_value = Response(status=status, headers={
                "Location": "https://example.invalid/sensitive-example"})
            self.error(expected, update.check_update)
            self.conn.request.assert_called_once()
            self.conn.getresponse.assert_called_once()
            self.conn.close.assert_called_once_with()

    def test_stream_limits_and_length_checks(self):
        for headers, body, expected in (
            ({"Content-Encoding": "gzip"}, b"", "encoding"),
            ({"Content-Length": "-1"}, b"", "size"),
            ({"Content-Length": str(update.MAX_BODY + 1)}, b"", "size"),
            ({"Content-Length": "10", "Transfer-Encoding": "chunked"}, b"", "size"),
            ({"Content-Length": "100"}, b"{}", "truncated"),
            ({}, b" " * (update.MAX_BODY + 1), "size"),
        ):
            self.conn.getresponse.return_value = Response(body, headers=headers)
            self.error(expected, update.check_update)
        body = wire(release()).ljust(update.MAX_BODY)
        self.conn.getresponse.return_value = Response(body, headers={"Content-Length": str(len(body))})
        self.assertTrue(update.check_update()["ok"])

    def test_network_errors_are_safe_to_display(self):
        for exc, code in ((TimeoutError, "timeout"), (ssl.SSLError, "tls"), (OSError, "network"),
                          (ValueError, "response"), (update.http.client.HTTPException, "network")):
            self.conn.request.side_effect = exc("sensitive-example")
            self.error(code, update.check_update)

    def test_total_deadline_with_only_one_outstanding_request(self):
        gate, slot = threading.Event(), threading.BoundedSemaphore(1)
        with patch.object(update, "TOTAL_SECONDS", 0.03), patch.object(update, "_REQUEST_SLOT", slot), \
                patch.object(update, "_request", side_effect=lambda _: gate.wait(2) and b"{}") as request:
            try:
                self.error("timeout", update.check_update)
                self.error("busy", update.check_update)
            finally:
                gate.set()
                self.assertTrue(slot.acquire(timeout=2))
                slot.release()
            request.assert_called_once()

    def test_json_and_display_errors(self):
        code, stdout, stderr = self.cli("--check", "--json")
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual(json.loads(stdout), update.parse_release(wire(release()), "4.1.0"))
        self.conn.request.side_effect = OSError("sensitive-example")
        code, stdout, stderr = self.cli("--check", "--json")
        self.assertEqual((code, stderr), (1, ""))
        result = json.loads(stdout)
        self.assertEqual((result["ok"], result["status"], result["error"]["code"]),
                         (False, "error", "network"))
        self.assertNotIn("sensitive-example", stdout)
        code, stdout, stderr = self.cli("--check")
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("network", stderr)
        self.assertNotIn("sensitive-example", stderr)

    def test_show_release_only_when_newer(self):
        for tag, text in (("v4.10.0", "update is available"), ("v4.1.0", "up to date"),
                          ("v4.0.0", "Keep the current installation")):
            self.conn.getresponse.return_value = Response(wire(release(tag)))
            code, stdout, stderr = self.cli("--check")
            self.assertEqual((code, stderr), (0, ""))
            self.assertIn(text, stdout)
            self.assertEqual(RELEASES in stdout, tag == "v4.10.0")

    def test_requires_explicit_check_and_offers_no_install_command(self):
        for args in ([], ["--json"], ["--check", "--install"], ["--ch"]):
            with self.assertRaises(SystemExit) as caught:
                self.cli(*args)
            self.assertEqual(caught.exception.code, 2)
        self.https.assert_not_called()


if __name__ == "__main__":
    unittest.main()
