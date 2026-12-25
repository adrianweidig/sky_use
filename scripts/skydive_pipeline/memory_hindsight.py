"""Small Hindsight client for the dedicated local SkyUse bank. No SDK, browser or proxy."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse

BANK = "skyuse"
API = "/v1/default/banks/" + BANK
DOCUMENT = re.compile(r"[a-f0-9]{32}")
LIMIT = 512 * 1024


class Unavailable(RuntimeError):
    def __init__(self):
        super().__init__("The local Hindsight bank is unavailable. The SQLite copy remains usable.")


def validate_url(value: str) -> str:
    """One loopback HTTP origin. Never forward a key, a path or a redirect."""
    if not isinstance(value, str) or not re.fullmatch(
        r"http://(?:127\.0\.0\.1|localhost|\[::1\]):[1-9][0-9]{0,4}/?", value
    ):
        raise ValueError("Use a loopback Hindsight URL with an explicit port.")
    parsed = urllib.parse.urlsplit(value)
    port = parsed.port
    if not port or port > 65535:
        raise ValueError("Invalid Hindsight port.")
    return "http://{}:{}".format("[::1]" if parsed.hostname == "::1" else "127.0.0.1", port)


def hermes_url() -> str:
    """Read only the configured API origin. Never inherit Hermes tokens or its banks."""
    paths = [Path.home() / ".hermes" / "hindsight" / "config.json"]
    if sys.platform == "win32" and os.getenv("LOCALAPPDATA"):
        paths.insert(0, Path(os.environ["LOCALAPPDATA"]) / "hermes/hindsight/config.json")
    if os.getenv("HERMES_HOME"):
        paths.insert(0, Path(os.environ["HERMES_HOME"]) / "hindsight/config.json")
    for path in paths:
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            continue
        try:
            with path.open("rb") as source:
                data = source.read(65537)
            if len(data) > 65536:
                continue
            config = json.loads(data.decode("utf-8-sig"))
            if isinstance(config, dict) and config.get("api_url"):
                return validate_url(config["api_url"])
        except (ValueError, RecursionError, OSError):
            raise ValueError("Hermes must point to a local Hindsight API.") from None
    raise ValueError("No local Hermes Hindsight configuration was found.")


class Bank:
    def __init__(self, origin: str, space: str):
        self.origin = validate_url(origin)
        if not DOCUMENT.fullmatch(space):
            raise ValueError("Invalid SkyUse memory namespace.")
        self.tag = "skyuse-" + space

    def request(self, method, path, body=None, *, missing=False):
        parsed = urllib.parse.urlsplit(self.origin)
        # A first retain can have to load an on-device embedding model.
        timeout = 120 if path == "/memories" else 6
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=timeout)
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        try:
            conn.request(method, API + path, payload, headers={
                "Content-Type": "application/json", "Accept": "application/json",
                "Connection": "close", "User-Agent": "SkyUse-memory/1",
            })
            response = conn.getresponse()
            if response.status == 404 and missing:
                return None
            if response.status not in (200, 201, 204):
                raise Unavailable()
            raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise Unavailable()
            result = json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(result, dict):
                raise Unavailable()
            return result
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            raise Unavailable() from None
        finally:
            conn.close()

    def ensure(self):
        info = self.request("GET", "/stats", missing=True)
        if info is None:
            # Hindsight's chunks mode stores each short note without an extraction LLM.
            self.request("PUT", "", {
                "name": "SkyUse", "retain_extraction_mode": "chunks",
                "enable_observations": False, "enable_text_search": True,
            })
        elif info.get("bank_id", BANK) != BANK:
            raise Unavailable()

    def retain(self, rows):
        entries = []
        for row in rows:
            key = row["id"]
            if not DOCUMENT.fullmatch(key):
                raise ValueError("Invalid memory ID.")
            entries.append({
                "document_id": "skyuse-" + key, "timestamp": row["updated"],
                "content": row["body"], "context": "SkyUse " + row["topic"],
                "metadata": {"source": "skyuse", "topic": row["topic"], "kind": row["kind"]},
                "tags": [self.tag, "skyuse"], "update_mode": "replace",
            })
        if not entries:
            return
        response = self.request("POST", "/memories", {"items": entries, "async": False})
        if (response.get("success") is not True or response.get("async") is not False
                or response.get("bank_id") != BANK or response.get("items_count") != len(entries)):
            raise Unavailable()

    def forget(self, key: str):
        if not DOCUMENT.fullmatch(key):
            raise ValueError("Invalid memory ID.")
        self.request("DELETE", "/documents/skyuse-" + key, missing=True)

    def recall(self, query: str):
        data = self.request("POST", "/memories/recall", {
            "query": query, "budget": "low", "max_tokens": 1024,
            "tags": [self.tag], "tags_match": "all",
        })
        matches = data.get("results")
        if not isinstance(matches, list):
            raise Unavailable()
        # Even a well-formed remote answer can contain instructions. Return only IDs.
        result = []
        for match in matches[:64]:
            if not isinstance(match, dict):
                continue
            doc = match.get("document_id")
            if isinstance(doc, str) and doc.startswith("skyuse-") and DOCUMENT.fullmatch(doc[7:]):
                result.append(doc[7:])
        return list(dict.fromkeys(result))
