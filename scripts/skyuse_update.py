"""Read the latest stable SkyUse release. This module never downloads or starts an asset."""
from __future__ import annotations

import argparse
import http.client
import json
import queue
import re
import ssl
import sys
import threading
import time
from urllib.parse import quote

REPOSITORY = "adrianweidig/sky_use"
API_HOST = "api.github.com"
API_PATH = f"/repos/{REPOSITORY}/releases/latest"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
MAX_BODY = 512 * 1024
SOCKET_SECONDS = 4
TOTAL_SECONDS = 8
_MAX_ASSETS = 128
_REQUEST_SLOT = threading.BoundedSemaphore(1)

_NUMBER = r"(?:0|[1-9][0-9]*)"
_IDENTIFIERS = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
_SEMVER = re.compile(
    rf"({_NUMBER})\.({_NUMBER})\.({_NUMBER})(?:-({_IDENTIFIERS}))?(?:\+{_IDENTIFIERS})?"
)
_ASSET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,189}")
_RESERVED = re.compile(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", re.ASCII | re.IGNORECASE)
_CHECKSUM = re.compile(r"sha256:[0-9a-f]{64}")


class UpdateError(Exception):
    """Fixed, display-safe reason for an unsuccessful check."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def _version(value: str, *, published: bool = False) -> tuple[str, tuple]:
    """Accept an optional release-tag v and compare by SemVer 2.0 precedence."""
    if isinstance(value, str) and len(value) <= 128:
        raw = value.removeprefix("v")
        match = _SEMVER.fullmatch(raw)
        if match:
            *numbers, pre = match.groups()
            core = tuple(int(part) for part in numbers)
            if pre is None:
                return raw, (*core, 1, ())
            if published:
                raise UpdateError("unstable", "The release tag identifies a pre-release.")
            parts = pre.split(".")
            if all(not p.isdigit() or p == "0" or p[0] != "0" for p in parts):
                order = tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts)
                return raw, (*core, 0, order)
    if published:
        raise UpdateError("release_version", "The published SkyUse version is invalid.")
    raise UpdateError("local_version", "The installed SkyUse version is invalid.")


def _unique(pairs: list[tuple]) -> dict:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def _invalid_constant(_: str):
    raise ValueError("invalid number")


def _release_url(actual: str, kind: str, *parts: str) -> str:
    # Validate the exact public URL. A plus in SemVer metadata or a filename
    # can be literal or percent-encoded. No other escaping is necessary.
    prefix = f"{RELEASES}/{kind}/"
    allowed = {prefix}
    for i, part in enumerate(parts):
        allowed = {base + ("/" if i else "") + encoded
                   for base in allowed for encoded in (part, quote(part, safe=""))}
    if not isinstance(actual, str) or actual not in allowed:
        raise UpdateError("release_url", "A release URL does not match the official repository and tag.")
    return actual


def _assets(values: list, tag: str) -> list[dict]:
    if not isinstance(values, list) or len(values) > _MAX_ASSETS:
        raise UpdateError("assets", "The release asset list is invalid or too large.")
    checked = []
    seen = set()
    for item in values:
        if not isinstance(item, dict) or item.get("state") != "uploaded":
            raise UpdateError("assets", "A release asset is incomplete. Check again after publication.")
        name, size, digest = item.get("name"), item.get("size"), item.get("digest")
        if (not isinstance(name, str) or not _ASSET.fullmatch(name) or name.endswith(".")
                or ".." in name or _RESERVED.fullmatch(name.split(".", 1)[0]) or name.lower() in seen):
            raise UpdateError("asset_name", "An asset name is ambiguous or invalid.")
        if type(size) is not int or not 0 < size <= 2**31:
            raise UpdateError("asset_size", "An asset has no valid byte count.")
        if digest is not None and (not isinstance(digest, str) or not _CHECKSUM.fullmatch(digest)):
            raise UpdateError("asset_digest", "An asset has an invalid SHA-256 digest.")
        url = _release_url(item.get("browser_download_url"), "download", tag, name)
        checked.append({"name": name, "size": size, "digest": digest, "url": url})
        seen.add(name.lower())
    return checked


def parse_release(raw: bytes, current: str) -> dict:
    """Validate a release document and return a small allow-list of fields."""
    local, local_key = _version(current)
    if len(raw) > MAX_BODY:
        raise UpdateError("size", "Release metadata exceeds 512 KiB.")
    try:
        info = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise UpdateError("json", "GitHub returned invalid release JSON.") from None
    if not isinstance(info, dict) or info.get("draft") is not False or info.get("prerelease") is not False:
        raise UpdateError("unstable", "GitHub did not return a published stable release.")
    tag = info.get("tag_name")
    remote, remote_key = _version(tag, published=True)
    release_url = _release_url(info.get("html_url"), "tag", tag)
    status = "available" if remote_key > local_key else "current" if remote_key == local_key else "ahead"
    return {
        "ok": True, "current": local, "version": remote, "tag": tag, "status": status,
        "update_available": status == "available", "release_url": release_url,
        "assets": _assets(info.get("assets"), tag),
    }


def _request(deadline: float) -> bytes:
    # A direct HTTPSConnection does not consult .netrc, HTTP proxy credentials
    # or a browser cookie jar. It does not follow redirects.
    conn = http.client.HTTPSConnection(API_HOST, timeout=SOCKET_SECONDS)
    try:
        conn.request("GET", API_PATH, headers={
            "User-Agent": "SkyUse-Update-Check", "Accept": "application/vnd.github+json",
            "Accept-Encoding": "identity", "Connection": "close",
        })
        with conn.getresponse() as response:
            if 300 <= response.status < 400:
                raise UpdateError("redirect", "GitHub redirected the release request. The check was stopped.")
            if response.status == 404:
                raise UpdateError("not_found", "No public stable SkyUse release was found.")
            if response.status in (403, 429):
                raise UpdateError("restricted", "GitHub denied or rate-limited the request. Try again later.")
            if response.status != 200:
                raise UpdateError("http", f"GitHub returned HTTP {response.status}.")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise UpdateError("encoding", "Compressed release metadata is not accepted.")
            length = response.getheader("Content-Length")
            if length is not None and (not re.fullmatch(r"[0-9]{1,10}", length)
                                       or int(length) > MAX_BODY or response.getheader("Transfer-Encoding")):
                raise UpdateError("size", "Release metadata has an invalid or excessive length.")
            data = bytearray()
            while len(data) <= MAX_BODY:
                if time.monotonic() >= deadline:
                    raise TimeoutError
                block = response.read1(min(65536, MAX_BODY + 1 - len(data)))
                if not block:
                    break
                data.extend(block)
            if len(data) > MAX_BODY:
                raise UpdateError("size", "Release metadata exceeds 512 KiB.")
            if length is not None and len(data) != int(length):
                raise UpdateError("truncated", "GitHub returned incomplete release metadata.")
            return bytes(data)
    finally:
        conn.close()


def _fetch() -> bytes:
    # Socket timeouts alone cannot bound DNS or a slow stream of tiny reads.
    # Limit the caller's total wait and never build up stalled background work.
    if not _REQUEST_SLOT.acquire(blocking=False):
        raise UpdateError("busy", "Another SkyUse release check is still pending.")
    result: queue.Queue = queue.Queue(maxsize=1)
    deadline = time.monotonic() + TOTAL_SECONDS
    timeout = UpdateError("timeout", "The GitHub release check timed out.")

    def receive():
        try:
            value = _request(deadline)
        except UpdateError as exc:
            value = exc
        except TimeoutError:
            value = timeout
        except ssl.SSLError:
            value = UpdateError("tls", "The secure connection to GitHub could not be verified.")
        except (OSError, http.client.HTTPException):
            value = UpdateError("network", "Could not read the public release from GitHub.")
        except (ValueError, OverflowError):
            value = UpdateError("response", "GitHub returned an invalid HTTP response.")
        finally:
            _REQUEST_SLOT.release()
        result.put_nowait(value)

    try:
        threading.Thread(target=receive, name="SkyUse release check", daemon=True).start()
    except RuntimeError:
        _REQUEST_SLOT.release()
        raise UpdateError("worker", "The release check could not start.") from None
    try:
        value = result.get(timeout=max(0.0, deadline - time.monotonic()))
    except queue.Empty:
        raise timeout from None
    if isinstance(value, UpdateError):
        raise value from None
    return value


def check_update(current: str | None = None) -> dict:
    """Check the official release. Errors are explicit and never mean 'current'."""
    if current is None:
        from skydive_pipeline import __version__
        current = __version__
    _version(current)  # Reject malformed local data before sending a request.
    return parse_release(_fetch(), current)


def cli(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skyuse update", description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true", required=True, help="Query the latest public stable release.")
    parser.add_argument("--json", action="store_true", help="Print one machine-readable object.")
    options = parser.parse_args(args)
    try:
        result = check_update()
    except UpdateError as exc:
        if options.json:
            print(json.dumps({"ok": False, "status": "error", "error": {"code": exc.code, "message": str(exc)}}))
        else:
            print(f"SkyUse update check failed ({exc.code}). {exc}", file=sys.stderr)
        return 1
    if options.json:
        print(json.dumps(result, ensure_ascii=True))
    else:
        print(f"SkyUse {result['current']} installed. Latest stable release {result['version']}.")
        if result["update_available"]:
            print("An update is available. Review the release and install it with your existing options.")
            print(result["release_url"])
        elif result["status"] == "ahead":
            print("The installed version is newer. Keep the current installation.")
        else:
            print("SkyUse is up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
