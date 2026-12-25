"""Live phone control tests. No host apps or network interfaces outside the isolated container."""
import http.client
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).absolute().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"test")]
ISOLATED=(sys.platform=="linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY")=="1"
          and shutil.which("openssl") is not None)


@unittest.skipUnless(ISOLATED,"Requires a synthetic Xvfb display in the private Linux container")
class PhoneDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_phone_link import certificate
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.cert,cls.key=certificate(tmp.name)
        cls.trust=ssl.create_default_context(cafile=cls.cert)

    def setUp(self):
        import skyuse_studio as studio
        from skydive_pipeline import studio_i18n as i18n
        self.addCleanup(i18n.set_language,i18n.language())
        i18n.set_language("en")
        self.root=studio.tk.Tk()
        self.errors=[]
        self.root.report_callback_exception=lambda *exc:self.errors.append(exc[0].__name__)
        self.job=Mock(terminal=False,stopping=False,tty=None,events=queue.SimpleQueue())
        self.job.stop.side_effect=lambda:setattr(self.job,"stopping",True)
        self.runner=Mock(return_value=self.job)
        self.s=studio.Studio(self.root,platform="win32",runner=self.runner,auto_status=False)
        self.s.companion={"enabled":True}
        self.s.provider.set("vllm:example")
        self.s.ask=Mock(return_value=True)
        self.s.go("live")
        self.live=self.s.live
        self.live.bind(dict(window="123.456",app="Example.exe",bounds=[10,10,960,600]),
                       (960,600),(120,100,520,400))
        self.root.update()

    def tearDown(self):
        if self.s.job:
            self.finish()
        self.root.destroy()
        self.assertFalse(self.errors,self.errors)

    def finish(self):
        self.job.events.put(("done",0))
        end=time.monotonic()+2
        while self.s.job and time.monotonic()<end:
            self.root.update()
            time.sleep(.005)
        self.assertIsNone(self.s.job)
        self.assertIsNone(self.live.phone)

    def event(self,status="ready",requests=0):
        self.live.receive(json.dumps(dict(event="live", status=status, requests=requests,
                         mode="guide", text="Not on the phone", frames=258))+"\n")
        self.root.update()

    def open(self):
        self.live.submit()
        self.assertFalse(self.live.phone_button.enabled)
        self.assertFalse(self.live.phone_button.winfo_manager())
        self.event()
        self.assertTrue(self.live.phone_button.winfo_ismapped())
        self.live.phone_button.invoke()
        self.dialog=self.live.phone
        self.root.update()
        self.assertIsNotNone(self.dialog)
        return self.dialog

    def request(self,path,key,body=b"{}"):
        client=http.client.HTTPSConnection("127.0.0.1",self.port,context=self.trust,timeout=2)
        try:
            client.request("POST",path,headers={"Origin":self.link.origin,"Content-type":"application/json",
                                               "Authorization":"Bearer "+key},body=body)
            response=client.getresponse()
            self.assertEqual(response.status,200)
            result=response.read()
            self.assertNotIn(b"Not on the phone",result)
            self.assertNotIn(b"Example.exe",result)
            return json.loads(result)
        finally:
            client.close()

    def paired(self,templates=True):
        from skydive_pipeline import studio_phone as ui
        dialog=self.open()
        if templates:
            dialog.allow.invoke()
        with patch.object(ui.filedialog,"askopenfilename",side_effect=[self.cert,self.key]):
            dialog.pickers["cert"].invoke()
            dialog.pickers["key"].invoke()
        with patch.object(ui,"_qr",wraps=ui._qr) as qr:
            dialog.enable.invoke()
            self.root.update()
            self.assertIsNotNone(dialog.image,dialog.note["text"])
            self.assertGreaterEqual(dialog.image.width(),170)
            self.assertEqual(dialog.image.width(),dialog.image.height())
            ticket=qr.call_args.args[1].split("#")[1]
        self.link=dialog.link
        self.port=int(self.link.origin.rsplit(":",1)[1])
        self.assertFalse(dialog.files)
        self.assertNotIn(ticket,str(self.s.log))
        self.assertNotIn(ticket,str(self.live.counters["text"]))
        self.secret=self.request("/pair",ticket)["key"]
        dialog.refresh()
        self.root.update()
        self.assertIsNone(dialog.image)
        self.assertNotIn(self.secret,str(self.s.log))
        return dialog

    def suggest(self):
        self.assertTrue(self.request("/suggest",self.secret,b'"summary"')["pending"])
        self.dialog.refresh()
        self.root.update()

    def test_requires_an_active_session_and_explicit_start(self):
        with patch.object(socket.socket,"bind",side_effect=AssertionError):
            self.live.open_phone()
            self.assertIsNone(self.live.phone)
            dialog=self.open()
            self.assertEqual(dialog.ip.get(),"127.0.0.1")
            self.assertFalse(dialog.templates.get())
            self.assertFalse(dialog.enable.enabled)
            self.assertIsNone(dialog.link)
            self.live.phone_button.invoke()
            self.assertIs(self.live.phone,dialog)
            dialog.files={"cert":self.cert,"key":self.key}
            dialog.ip.set("example.invalid")
            dialog.start()
            self.assertIsNone(dialog.link)
            self.assertNotIn(self.cert,dialog.note["text"])
            dialog.cancel.invoke()
            self.assertIsNone(self.live.phone)
            self.job.stop.assert_not_called()

    def test_one_way_template_requires_review_and_never_submits(self):
        dialog=self.paired()
        self.s.live.text.set("My existing draft")
        self.suggest()
        self.assertFalse(dialog.insert.enabled)
        dialog.review(True)
        self.assertEqual(self.live.text.get(),"My existing draft")
        self.live.text.set("")
        dialog.refresh()
        self.assertTrue(dialog.insert.enabled)
        dialog.insert.invoke()
        self.assertEqual(self.live.text.get(),"Briefly describe the visible region.")
        self.job.followup.assert_not_called()
        self.assertFalse(self.request("/state",self.secret)["pending"])
        self.event("working",1)
        self.assertEqual(self.live.text.get(),"")
        self.job.followup.assert_not_called()
        self.runner.assert_called_once()

    def test_pending_discarded_on_new_status_and_window_change(self):
        dialog=self.paired()
        self.suggest()
        self.event("paused")
        self.assertFalse(dialog.insert.enabled)
        self.assertFalse(self.request("/state",self.secret)["pending"])
        self.live.region=(1,1,300,200)
        dialog.refresh()
        self.assertIsNone(self.live.phone)
        self.assertIsNone(self.link._device)
        self.job.followup.assert_not_called()

    def test_input_mode_is_status_only_and_live_stop_revokes_immediately(self):
        self.live.apply.set(True)
        dialog=self.paired()
        self.assertFalse(dialog.allow.enabled)
        self.assertFalse(self.request("/state",self.secret)["templates"])
        self.s.stop()
        self.assertIsNone(self.link._device)
        self.assertIsNone(self.live.phone)
        self.assertFalse(self.live.phone_button.enabled)
        self.job.stop.assert_called_once()
        self.job.followup.assert_not_called()

    def test_close_only_disconnects_and_escape_stops_live(self):
        dialog=self.paired()
        dialog.cancel.invoke()
        self.assertIsNone(self.link._device)
        self.assertIsNone(self.live.phone)
        self.job.stop.assert_not_called()
        self.live.phone_button.invoke()
        self.root.update()
        self.live.phone.address.focus_force()
        self.root.update()
        self.live.phone.address.event_generate("<Escape>")
        self.root.update()
        self.job.stop.assert_called_once()
        self.assertIsNone(self.live.phone)

    def test_job_completion_closes_link_without_a_terminal_event(self):
        self.paired(templates=False)
        self.finish()
        self.assertIsNone(self.link._device)
        self.assertFalse(self.live.phone_button.enabled)

    def test_compact_mode_cannot_hide_a_listener_and_preserves_a_local_draft(self):
        dialog=self.paired()
        self.suggest()
        dialog.insert.invoke()
        self.assertLessEqual(dialog.insert.winfo_rooty()+dialog.insert.winfo_height(),
                             dialog.panel.winfo_rooty()+dialog.panel.winfo_height()-self.s.d(21))
        self.live.text.set("Keep my existing local draft")
        self.live.bar_toggle.invoke()
        self.root.update()
        self.assertIsNone(self.live.phone)
        self.assertIsNone(self.link._device)
        self.assertEqual(self.live.text.get(),"Keep my existing local draft")
        self.job.followup.assert_not_called()
        self.job.stop.assert_not_called()
