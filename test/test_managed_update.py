"""Managed updater tests. Always use an isolated folder and synthetic release bytes."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import skyuse_managed_update as updates


class Updates(unittest.TestCase):
    def setUp(self):
        work=self.enterContext(tempfile.TemporaryDirectory())
        self.base=Path(work)
        self.home=self.base/"SkyUse"
        self.home.mkdir()
        self.init="scripts/skydive_pipeline/__init__.py"
        (self.home/self.init).parent.mkdir(parents=True)
        (self.home/self.init).write_text(f'__version__ = "{updates.__version__}"\n',"utf8")
        self.enterContext(patch.object(updates,"trusted_tool",side_effect=lambda n:n+".exe"))
        self.runner=self.enterContext(patch.object(updates,"run",side_effect=self.simulated_run))
        self.enterContext(patch.object(updates,"desktop_busy",return_value=False))
        self.idle=self.enterContext(patch.object(updates,"idle_desktop",side_effect=lambda home:contextlib.nullcontext(True)))
        self.package()

    def package(self,extra=(),marker=b"c"*40,inner="8.0.0"):
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as archive:
            archive.comment=marker
            archive.writestr("sky_use/Install.ps1",b"# inert fixture")
            archive.writestr("sky_use/"+self.init,'__version__ = "'+inner+'"\n')
            for name in ("package.json","catalog/plugins/skyuse/.codex-plugin/plugin.json"):
                archive.writestr("sky_use/"+name,json.dumps({"version":inner}))
            for name in extra:
                archive.writestr(name,b"test")
        self.data=out.getvalue()
        name="SkyUse-8.0.0.zip"
        self.asset={"name":name,"size":len(self.data),"digest":"sha256:"+hashlib.sha256(self.data).hexdigest(),
                    "url":updates.RELEASES+"/download/v8.0.0/"+name}
        self.info={"current":updates.__version__,"version":"8.0.0","tag":"v8.0.0",
                   "status":"available","update_available":True,"assets":[self.asset]}

    def simulated_run(self,argv,folder,code,seconds):
        if code=="download":
            (folder/self.asset["name"]).write_bytes(self.data)
        elif code=="install":
            (self.home/self.init).write_bytes((folder/"sky_use"/self.init).read_bytes())

    def test_attestation_must_bind_the_repository_ref_workflow_source_and_archive(self):
        self.assertEqual(updates.apply(self.info,self.home,automatic=False),"installed")
        steps=[a.args[2] for a in self.runner.call_args_list]
        self.assertEqual(steps,["download","provenance","install"])
        check=self.runner.call_args_list[1].args[0]
        self.assertEqual(check[:3],["gh.exe","attestation","verify"])
        for flag,expected in [("--repo",updates.REPOSITORY),("--source-digest","c"*40),
                              ("--source-ref","refs/heads/main"),("--signer-workflow",updates.WORKFLOW)]:
            self.assertEqual(check[check.index(flag)+1],expected)
        self.assertIn("--deny-self-hosted-runners",check)
        self.assertFalse(Path(check[3]).exists())

    def test_failed_attestation_never_unpacks_or_installs(self):
        def reject(cmd,folder,code,seconds):
            if code=="provenance":raise updates.UpdateError(code,"denied")
            self.simulated_run(cmd,folder,code,seconds)
        self.runner.side_effect=reject
        with patch.object(updates,"unpack") as unpack,self.assertRaises(updates.UpdateError):
            updates.apply(self.info,self.home,automatic=False)
        unpack.assert_not_called()
        self.assertEqual(self.runner.call_count,2)

    def test_incomplete_or_ambiguous_release_is_rejected(self):
        for changes in (dict(digest=None),dict(size=0),dict(size=updates.MAXIMUM+1),
                        dict(url="https://example.invalid/a.zip")):
            with self.subTest(changes=changes),self.assertRaises(updates.UpdateError):
                updates.choose(dict(self.info,assets=[dict(self.asset,**changes)]))
        with self.assertRaises(updates.UpdateError):
            updates.choose(dict(self.info,assets=[self.asset,self.asset]))
        with self.assertRaises(updates.UpdateError):
            updates.choose(dict(self.info,tag="v8.0.0-beta.1"))
        self.runner.assert_not_called()

    def test_corrupt_bytes_cannot_be_installed(self):
        self.asset["digest"]="sha256:"+"b"*64
        with self.assertRaisesRegex(updates.UpdateError,"digest"):
            updates.apply(self.info,self.home,automatic=False)
        self.assertEqual(self.runner.call_count,1)

    def test_no_restart_if_other_client_is_active(self):
        with patch.object(updates,"desktop_busy",return_value=True):
            self.assertEqual(updates.apply(self.info,self.home,automatic=False),"deferred")
            self.runner.assert_not_called()
        self.idle.side_effect=lambda home:contextlib.nullcontext(False)
        self.assertEqual(updates.apply(self.info,self.home,automatic=False),"deferred")
        self.assertEqual([x.args[2] for x in self.runner.call_args_list],["download","provenance"])

    def test_revocation_or_other_update_during_download(self):
        self.assertEqual(updates.apply(self.info,self.home,automatic=True),"disabled")
        (self.home/self.init).write_text('__version__ = "9.0.0"\n',"utf8")
        self.assertEqual(updates.apply(self.info,self.home,automatic=False),"restart")
        self.assertNotIn("install",[x.args[2] for x in self.runner.call_args_list])

    def test_current_or_ahead_never_downloads(self):
        for status in ("current","ahead"):
            info=dict(self.info,status=status,update_available=False)
            self.assertEqual(updates.apply(info,self.home,automatic=False),status)
        self.runner.assert_not_called()

    def test_scope_and_version_checked_before_execution(self):
        for kwargs in (dict(extra=["sky_use/../elsewhere"]),dict(extra=["sky_use/CONFIG","sky_use/config"]),
                       dict(extra=["other/Install.ps1"]),dict(extra=["sky_use/name:alt"]),
                       dict(marker=b"invalid"),dict(inner="7.0.0")):
            self.package(**kwargs)
            with self.subTest(kwargs=kwargs),self.assertRaises((ValueError,updates.UpdateError)):
                updates.apply(self.info,self.home,automatic=False)
        self.assertNotIn("install",[x.args[2] for x in self.runner.call_args_list])

    def test_per_user_opt_in_and_backoff(self):
        self.assertFalse(updates.enabled(self.home))
        updates.save(self.home,updates.POLICY,{"schema":1,"auto":True})
        self.assertTrue(updates.enabled(self.home))
        updates.save(self.home,updates.POLICY,{"schema":1,"auto":True,"url":"https://example.invalid/"})
        self.assertFalse(updates.enabled(self.home))
        previous=dict(current=updates.__version__,checked_at=4)
        self.assertFalse(updates.due(previous,5))
        self.assertTrue(updates.due(previous,5+updates.INTERVAL))
        self.assertTrue(updates.due(dict(previous,status="deferred"),35))
        self.assertTrue(updates.due(previous,2))

    def test_nonmanaged_hosts_never_start_a_worker(self):
        with patch.object(updates,"_kicked",0),patch.object(updates,"managed",return_value=False), \
             patch.object(updates.subprocess,"Popen") as start:
            updates.on_use()
            start.assert_not_called()

    @unittest.skipUnless(sys.platform=="win32","managed Windows file lock")
    def test_one_updater_at_a_time(self):
        with updates.lock(self.home) as one:
            self.assertTrue(one)
            with updates.lock(self.home) as two:
                self.assertFalse(two)
        with updates.lock(self.home) as three:
            self.assertTrue(three)


if __name__=="__main__":
    unittest.main()
