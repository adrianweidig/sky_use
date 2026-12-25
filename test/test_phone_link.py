"""Synthetic phone link checks. Socket and UI tests require the isolated Linux test display."""
from __future__ import annotations

import hashlib
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0,str(ROOT / "scripts"))
try:
    from skydive_pipeline import phone_link as phone
except ModuleNotFoundError as e:
    if e.name == "h11":
        raise unittest.SkipTest("Requires h11") from None
    raise

ISOLATED = (sys.platform == "linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY") == "1"
            and shutil.which("openssl") is not None)


def certificate(folder):
    cert,key = [str(Path(folder)/file) for file in ("sample.crt","sample.pem")]
    subprocess.run(["openssl","req","-x509","-days","1","-newkey","ec","-pkeyopt",
                    "ec_paramgen_curve:prime256v1","-nodes","-subj","/CN=SkyUse synthetic",
                    "-addext","subjectAltName=IP:127.0.0.1","-keyout",key,"-out",cert],
                   capture_output=True,check=True,timeout=10)
    return cert,key


class Restrictions(unittest.TestCase):
    def test_numeric_scope_only_without_dns_discovery(self):
        with patch.object(socket,"getaddrinfo",side_effect=AssertionError):
            for host in ("127.0.0.1","::1","fc01::1","10.0.12.1","172.16.0.1","192.168.3.2"):
                self.assertEqual(phone.private_ip(host),host)
            for host in ("","localhost","example.net","0.0.0.0","::","224.0.0.1","8.8.8.8","169.254.1.3",
                         "192.0.2.1","198.51.100.1","::ffff:127.0.0.1","fe80::1%12","fd01::1%12",
                         "192.168.0.1:8000","https://127.0.0.1","127.1",None,0):
                with self.subTest(host=host),self.assertRaises(ValueError):
                    phone.private_ip(host)

    def test_static_page_has_no_device_storage_external_resources_or_input_forms(self):
        page=phone.PAGE.decode("utf-8")
        for forbidden in ("localStorage","sessionStorage","cookie","<input","<form","<textarea","innerHTML",
                          "https://","http://","console.","window.open","eval(","<img","sendBeacon"):
            self.assertNotIn(forbidden,page)
        self.assertIn("history.replaceState",page)
        self.assertIn("credentials:'omit'",page)
        self.assertIn("redirect:'error'",page)
        self.assertIn("window.addEventListener('pagehide',leave)",page)
        self.assertNotIn(b"unsafe-inline",phone.CSP)
        self.assertIn(b"frame-ancestors 'none'",phone.CSP)
        import base64
        for tag in ("script","style"):
            text=page.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
            self.assertIn(base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()),phone.CSP)


@unittest.skipUnless(ISOLATED,"Private loopback only in the isolated Linux image")
class PhoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.cert,cls.key=certificate(tmp.name)
        cls.trust=ssl.create_default_context(cafile=cls.cert)

    def open(self,templates=False):
        self.link=phone.PhoneLink("127.0.0.1",self.cert,self.key,templates=templates)
        self.addCleanup(self.link.close)
        url=self.link.start()
        self.address, self.code = url.split("#")
        self.assertEqual(self.address,self.link.origin+"/pair")
        self.port=int(self.link.origin.rsplit(":",1)[1])
        self.assertEqual(self.link._server.getsockname(),("127.0.0.1",self.port))
        self.link.update("ready",1)

    def request(self,path="/pair",secret=None,body=b"{}",method="POST",extra=None):
        headers={"Origin":self.link.origin,"Content-Type":"application/json"}
        if secret is not None:
            headers["Authorization"]="Bearer "+secret
        headers.update(extra or {})
        with closing(http.client.HTTPSConnection("127.0.0.1",self.port,context=self.trust,timeout=3)) as client:
            client.request(method,path,headers=headers,body=body)
            response=client.getresponse()
            self.assertIn("no-store",response.getheader("Cache-Control"))
            self.assertEqual(response.getheader("Referrer-Policy"),"no-referrer")
            self.assertIsNone(response.getheader("Set-Cookie"))
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            return response.status,response.read()

    def pair(self):
        status,body=self.request(secret=self.code)
        self.assertEqual(status,200)
        reply=json.loads(body)
        self.assertEqual(set(reply),{"key"})
        self.assertNotEqual(reply["key"],self.code)
        return reply["key"]

    def test_certificate_identity_and_key_validated_before_opening_a_listener(self):
        with patch.object(socket.socket,"bind",side_effect=AssertionError):
            with self.assertRaises(ssl.SSLCertVerificationError):
                phone.PhoneLink("127.0.0.2",self.cert,self.key)
            with self.assertRaises(ssl.SSLError):
                phone.PhoneLink("127.0.0.1",self.cert,self.cert)
            with self.assertRaises(ValueError):
                phone.PhoneLink("127.0.0.1","relative.crt","relative.key")
            symlink=Path(self.cert).with_suffix(".symlink")
            symlink.symlink_to(self.cert)
            with self.assertRaises(ValueError):
                phone.PhoneLink("127.0.0.1",symlink,self.key)

    def test_https_one_ticket_one_device_no_control_paths(self):
        self.open()
        self.assertGreaterEqual(self.link._tls.minimum_version,ssl.TLSVersion.TLSv1_2)
        status,page=self.request(method="GET",body=b"")
        self.assertEqual((status,page),(200,phone.PAGE))
        self.assertNotIn(self.code.encode("ascii"),page)
        self.assertEqual(self.request("/state",self.code)[0],403)
        key=self.pair()
        self.assertNotIn(key,str(vars(self.link)))
        self.assertNotIn(self.code,str(vars(self.link)))
        self.assertEqual(self.request(secret=self.code)[0],403)
        self.assertEqual(self.request("/state","A"*43)[0],403)
        self.assertEqual(self.link._api("127.0.0.2",b"/state",b"Bearer "+key.encode(),b"{}")[0],403)
        state=json.loads(self.request("/state",key)[1])
        self.assertEqual(state,dict(phase="ready",templates=False,pending=False,available=True))
        for path,body in (("/suggest",b'"next"'),("/confirm",b"{}"),("/ask",b"{}"),("/run",b"{}"),
                          ("/state",b'{"text":"anything"}'),("/suggest",b'{"text":"run"}'),("/state?k",b"{}")):
            with self.subTest(path=path):
                self.assertGreaterEqual(self.request(path,key,body)[0],400)
        self.assertIsNone(self.link.update("ready",1).pending)
        self.link.close()
        self.assertIsNone(self.link._device)
        self.assertIsNone(self.link.update("ready",1))
        with self.assertRaises(RuntimeError):
            self.link.start()

    def test_origin_host_headers_required_and_large_or_pipelined_requests_do_not_pair(self):
        self.open()
        for header in ({"Origin":"https://example.invalid"},{"Origin":"null"},{"Host":"192.168.1.5"},
                       {"Content-Type":"text/plain"},{"Sec-Fetch-Site":"cross-site"}):
            self.assertGreaterEqual(self.request(secret=self.code,extra=header)[0],400)
        authority=self.link.origin[8:].encode()
        begin=(b"POST /pair HTTP/1.1\r\nHost: "+authority+b"\r\nOrigin: https://"+authority+
               b"\r\nContent-Type: application/json\r\nAuthorization: Bearer "+self.code.encode())
        for data in (b"\r\nContent-Length: 90000\r\n\r\n",b"\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n",
                     b"\r\nContent-Length: 2\r\n\r\n{}GET /pair HTTP/1.1\r\n\r\n",
                     b"\r\nHost: "+authority+b"\r\nContent-Length: 2\r\n\r\n{}",
                     b"\r\nX-Test: "+b"1"*4900+b"\r\nContent-Length: 2\r\n\r\n{}"):
            with socket.create_connection(("127.0.0.1",self.port),timeout=2) as raw:
                with self.trust.wrap_socket(raw,server_hostname="127.0.0.1") as tls:
                    tls.sendall(begin+data)
                    self.assertNotIn(b"200",tls.recv(512))
        self.assertTrue(self.pair())

    def test_pending_template_requires_local_review_and_is_dropped_on_change(self):
        self.open(templates=True)
        key=self.pair()
        self.assertEqual(self.request("/suggest",key,b'"run"')[0],400)
        self.assertEqual(self.request("/suggest",key,b'"summary"')[0],200)
        offer=self.link.update("ready",1).pending
        self.assertEqual(offer,(1,"summary"))
        self.assertEqual(self.request("/suggest",key,b'"next"')[0],409)
        self.assertIsNone(self.link.update("ready",2).pending)
        self.assertFalse(self.link.consume(offer))
        self.link._next=0
        self.link.update("paused",2)
        self.assertEqual(self.request("/suggest",key,b'"next"')[0],409)
        self.link.update("ready",3)
        self.assertEqual(self.request("/suggest",key,b'"next"')[0],200)
        current=self.link.update("ready",3).pending
        self.assertFalse(self.link.consume(offer))
        self.assertTrue(self.link.consume(current))
        self.assertFalse(self.link.consume(current))

    def test_expiry_idle_and_lost_gui_revoke_link(self):
        for kind in ("pair","paired","heartbeat"):
            with self.subTest(kind=kind):
                self.open()
                if kind=="paired":
                    self.pair()
                with self.link._lock:
                    if kind=="heartbeat":
                        self.link._heartbeat=time.monotonic()-7
                    else:
                        self.assertLessEqual(self.link._expiry-time.monotonic(),90 if kind=="pair" else 30)
                        self.link._expiry=time.monotonic()-1
                    self.assertIsNone(self.link.update("ready",0))
                    self.assertIsNone(self.link._ticket)
                    self.assertIsNone(self.link._device)
                self.link._thread.join(.8)
                self.assertFalse(self.link._thread.is_alive())

    def test_five_missed_tickets_discard_the_code(self):
        self.open()
        for _ in range(4):
            self.assertEqual(self.request(secret="x"*43)[0],403)
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request(secret="x"*43)
        self.assertIsNone(self.link.update("ready",1))
        self.assertIsNone(self.link._ticket)
        self.assertIsNone(self.link._device)

    def test_disconnect_and_cancel_interrupt_a_half_open_connection(self):
        self.open()
        key=self.pair()
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request("/leave",key)
        self.link._thread.join(.8)
        self.assertFalse(self.link._thread.is_alive())
        self.open()
        with socket.create_connection(("127.0.0.1",self.port),timeout=2):
            end=time.monotonic()+1
            while self.link._socket is None and time.monotonic()<end:
                time.sleep(.005)
            self.assertIsNotNone(self.link._socket)
            self.link.close()
            self.link._thread.join(.8)
            self.assertFalse(self.link._thread.is_alive())
