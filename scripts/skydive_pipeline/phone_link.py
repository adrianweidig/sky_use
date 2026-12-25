"""Temporary, text-only status for a single Studio Live job.

The private address policy, fragment ticket and hashed device key are adapted
from Freefall PRs 666/670 (Copyright (c) 2026 Freefall contributors, MIT,
vendor/freefall/LICENSE). No Freefall session or desktop reference is accepted.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import stat
import threading
from time import monotonic

import h11

from .studio_phone_page import PAGE, CSP

_ALLOWED = tuple(map(ipaddress.ip_network, (
    "127.0.0.0/8", "10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12", "::1/128", "fc00::/7",
)))
_TEMPLATES = {b'"summary"': "summary", b'"next"': "next"}
_TOKEN = re.compile(rb"Bearer ([a-zA-Z0-9_-]{43})")
_PHASES = ("ready", "busy", "paused", "review")
_PAIR_SECONDS, _IDLE_SECONDS, _MAX_SECONDS = 90, 30, 600


def private_ip(value: str) -> str:
    """Numeric, unscoped private or loopback address. Never do interface or DNS discovery."""
    if not isinstance(value, str) or "%" in value:
        raise ValueError("private_ip")
    address = ipaddress.ip_address(value)
    if not any(address in net for net in _ALLOWED):
        raise ValueError("private_ip")
    return str(address)


def _file(value) -> str:
    path = Path(value)
    if not path.is_absolute() or str(value).startswith(("\\\\", "//")):
        raise ValueError("local_file")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) != 3:  # fixed local volume
            raise ValueError("local_file")
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= 256 * 1024
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("local_file")
    return str(path)


def _context(host, certificate, key) -> ssl.SSLContext:
    """Verify certificate dates and the exact IP SAN via an in-memory handshake before binding."""
    cert = _file(certificate)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = ssl.TLSVersion.TLSv1_2
    server.options |= ssl.OP_NO_COMPRESSION | ssl.OP_NO_TICKET
    if ssl.HAS_TLSv1_3:
        server.num_tickets = 0
    server.load_cert_chain(cert, _file(key), password=lambda: b"")
    check = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    check.minimum_version = ssl.TLSVersion.TLSv1_2
    check.hostname_checks_common_name = False
    check.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    check.load_verify_locations(cafile=cert)
    left, right = ssl.MemoryBIO(), ssl.MemoryBIO()
    client = check.wrap_bio(left, right, server_hostname=host)
    peer = server.wrap_bio(right, left, server_side=True)
    for _ in range(12):
        try:
            client.do_handshake()
            peer.do_handshake()
            return server
        except ssl.SSLWantReadError:
            try:
                peer.do_handshake()
            except ssl.SSLWantReadError:
                pass
    raise ValueError("certificate")


@dataclass(frozen=True)
class View:
    connected: bool
    seconds: int
    # The serial prevents an old dialog from accepting another suggestion.
    pending: tuple[int, str] | None = None


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


class PhoneLink:
    """A single non-reusable HTTPS listener. The GUI owns its lifetime and all local choices."""

    def __init__(self, host, certificate, key, *, templates=False):
        self.host = private_ip(host)
        self._tls = _context(self.host, certificate, key)
        self._templates = templates is True
        self._lock = threading.RLock()
        self._server = self._socket = self._thread = None
        self._ticket = self._device = self._peer = None
        self._phase, self._revision = "paused", 0
        self._pending, self._serial, self._mistakes = None, 0, 0
        self._offer, self._next, self._ends, self._heartbeat = 0., 0., 0., 0.
        self._closed = False
        self.origin = ""

    def start(self) -> str:
        """Return the invitation once. Callers must never persist or log it."""
        with self._lock:
            if self._closed or self._server:
                raise RuntimeError("link_closed")
            family = socket.AF_INET6 if ":" in self.host else socket.AF_INET
            self._server = sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                if os.name == "nt":
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                if family == socket.AF_INET6:
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                sock.bind((self.host, 0))
                sock.settimeout(.2)
                sock.listen(3)
                host = f"[{self.host}]" if family == socket.AF_INET6 else self.host
                self.origin = f"https://{host}:{sock.getsockname()[1]}"
                raw = secrets.token_urlsafe(32)
                self._ticket = _digest(raw)
                now = monotonic()
                self._heartbeat, self._ends = now, now + _MAX_SECONDS
                self._expiry = now + _PAIR_SECONDS
                self._thread = threading.Thread(target=self._serve, name="SkyUse phone link", daemon=True)
                self._thread.start()
                return self.origin + "/pair#" + raw
            except Exception:
                self.close()
                raise

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._ticket = self._device = self._peer = self._pending = self._tls = None
            for sock in (self._server, self._socket):
                if sock:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    sock.close()
            self._server = self._socket = None

    def _active(self, now):
        if self._closed or not self._server:
            return False
        if now >= min(self._expiry, self._ends, self._heartbeat + 6):
            self.close()
            return False
        if now >= self._offer:
            self._pending = None
        return True

    def update(self, phase: str, revision: int) -> View | None:
        """One heartbeat from the live GUI. Accept only coarse status, never a request or image."""
        with self._lock:
            now = monotonic()
            if not self._active(now):
                return None
            if phase not in _PHASES or type(revision) is not int:
                self.close()
                return None
            if (self._phase, self._revision) != (phase, revision):
                self._pending = None
            self._phase, self._revision, self._heartbeat = phase, revision, now
            return View(bool(self._device), max(1, int(min(self._expiry, self._ends) - now + .99)), self._pending)

    def consume(self, suggestion: tuple[int, str]) -> bool:
        with self._lock:
            if not self._active(monotonic()) or not self._pending or suggestion != self._pending:
                return False
            self._pending = None
            return True

    def _api(self, peer, path, auth, body):
        with self._lock:
            now = monotonic()
            if not self._active(now):
                return 403, {}
            token = _TOKEN.fullmatch(auth)
            key = hashlib.sha256(token[1]).digest() if token else b""
            if path == b"/pair" and self._ticket and body == b"{}":
                if not hmac.compare_digest(self._ticket, key):
                    self._mistakes += 1
                    if self._mistakes >= 5:
                        self.close()
                    return 403, {}
                self._ticket = None
                raw = secrets.token_urlsafe(32)
                self._device, self._peer = _digest(raw), peer
                self._expiry = now + _IDLE_SECONDS
                return 200, {"key": raw}
            if not self._device or self._peer != peer or not hmac.compare_digest(self._device, key):
                return 403, {}
            if path == b"/leave" and body == b"{}":
                self.close()
                return 204, {}
            if path == b"/suggest" and body in _TEMPLATES:
                if not self._templates or self._phase != "ready" or self._pending or now < self._next:
                    return 409, {}
                self._serial += 1
                self._pending = self._serial, _TEMPLATES[body]
                self._offer, self._next = now + 30, now + 4
            elif path != b"/state" or body != b"{}":
                return 400, {}
            self._expiry = now + _IDLE_SECONDS
            return 200, {"phase": self._phase, "templates": self._templates,
                         "pending": bool(self._pending), "available": now >= self._next}

    def _route(self, peer, request, body):
        if request.http_version != b"1.1" or len(request.headers) > 48:
            return 400, {}
        headers = dict(request.headers)
        expected = self.origin.encode("ascii")
        if (len(headers) != len(request.headers) or headers.get(b"host") != expected[8:]
                or b"transfer-encoding" in headers or b"expect" in headers or b"upgrade" in headers):
            return 400, {}
        if request.method == b"GET" and request.target == b"/pair" and not body:
            return 200, PAGE
        if (request.method != b"POST" or headers.get(b"origin") != expected
                or headers.get(b"content-type") != b"application/json"
                or headers.get(b"sec-fetch-site", b"same-origin") != b"same-origin"
                or headers.get(b"content-length") != str(len(body)).encode("ascii")):
            return 403, {}
        return self._api(peer, request.target, headers.get(b"authorization", b""), body)

    def _respond(self, peer, tls):
        # One bounded HTTP/1.1 request per connection. Never log the wire data or errors.
        conn = h11.Connection(h11.SERVER, max_incomplete_event_size=4096)
        body, request = bytearray(), None
        deadline, remaining = monotonic() + 2, 4096
        while remaining and (left := deadline - monotonic()) > 0:
            tls.settimeout(left)
            event = conn.next_event()
            if event is h11.NEED_DATA:
                part = tls.recv(min(remaining, 2048))
                if not part:
                    return
                remaining -= len(part)
                conn.receive_data(part)
            elif isinstance(event, h11.Request):
                request = event
                headers = dict(event.headers)
                if (b"transfer-encoding" in headers or b"expect" in headers
                        or int(headers.get(b"content-length", b"0")) > 48):
                    return
            elif isinstance(event, h11.Data):
                if len(body) + len(event.data) > 48:
                    return
                body.extend(event.data)
            elif isinstance(event, h11.EndOfMessage) and request and not event.headers:
                if conn.trailing_data[0]:
                    return
                status, result = self._route(peer, request, bytes(body))
                if self._closed:
                    return
                is_page = isinstance(result, bytes)
                data = result if is_page else json.dumps(result, separators=(",", ":")).encode("ascii")
                headers = [
                    (b"Content-Length", str(len(data)).encode("ascii")),
                    (b"Content-Type", b"text/html; charset=utf-8" if is_page else b"application/json"),
                    (b"Cache-Control", b"no-store, private"), (b"Referrer-Policy", b"no-referrer"),
                    (b"X-Content-Type-Options", b"nosniff"), (b"X-Frame-Options", b"DENY"),
                    (b"Content-Security-Policy", CSP), (b"Cross-Origin-Resource-Policy", b"same-origin"),
                    (b"Permissions-Policy", b"camera=(), microphone=(), geolocation=(), display-capture=()"),
                    (b"Connection", b"close"),
                ]
                tls.sendall(conn.send(h11.Response(status_code=status, headers=headers))
                            + conn.send(h11.Data(data=data)) + conn.send(h11.EndOfMessage()))
                return
            else:
                return

    def _serve(self):
        try:
            while True:
                with self._lock:
                    if not self._active(monotonic()):
                        return
                    listener = self._server
                try:
                    sock, address = listener.accept()
                except TimeoutError:
                    continue
                try:
                    with sock, self._lock:
                        if not self._active(monotonic()):
                            return
                        peer = private_ip(address[0])
                        if self._peer and peer != self._peer:
                            continue
                        sock.settimeout(2.)
                        self._socket = tls = self._tls.wrap_socket(sock, server_side=True,
                                                                   do_handshake_on_connect=False)
                    with tls:
                        tls.do_handshake()
                        self._respond(peer, tls)
                except (OSError, ValueError, h11.ProtocolError):
                    pass
                finally:
                    with self._lock:
                        self._socket = None
        except (OSError, ValueError):
            pass
        finally:
            self.close()
