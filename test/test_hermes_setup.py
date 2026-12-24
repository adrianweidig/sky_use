"""Test registration in an isolated profile. No client, model or input is started."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap as setup


class Registration(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "With ünicode spaces"
        self.home.mkdir()
        self.config = self.home/"config.yaml"
        self.skill = self.home/"skills/skyuse/SKILL.md"
        self.enterContext(patch.dict(os.environ,HERMES_HOME=str(self.home)))
        self.enterContext(patch.multiple(setup,PYTHON=Path(sys.executable),ROOT=setup.SOURCE))
        self.enterContext(patch.object(setup,"client_path",return_value="hermes"))
        self.calls=[]
        self.accept=True
        actual=setup.run
        def fake(args,**kwargs):
            if args[0]!="hermes":return actual(args,**kwargs)
            self.calls.append(args)
            self.assertEqual(kwargs["env"]["HERMES_HOME"],str(self.home.resolve()))
            if args[1]=="mcp" and self.accept:
                self.assertEqual(args[2:4],["add","skyuse"])
                self.save(dict(command=args[5],args=args[7:],enabled=True))
            return subprocess.CompletedProcess(args,0)
        self.enterContext(patch.object(setup,"run",side_effect=fake))

    def save(self,binding,active=False):
        self.config.write_text(json.dumps(dict(mcp_servers=dict(skyuse=binding,other={"enabled":False}),
                    plugins=dict(enabled=["skyuse"] if active else []))),encoding="utf-8")

    def test_new_profile_and_reconnect(self):
        setup.connect("hermes")
        old=self.config.read_bytes()
        self.assertIn("route_by_label",self.skill.read_text(encoding="utf-8"))
        self.assertFalse((self.home/"plugins/skyuse").exists())
        setup.connect("hermes")
        self.assertEqual(old,self.config.read_bytes())
        self.assertEqual(len(self.calls),1)
        with self.assertRaises(RuntimeError):setup.connect("hermes-plugin")

    def test_cancel_is_not_success_even_if_cli_exits_zero(self):
        self.accept=False
        with self.assertRaises(RuntimeError):setup.connect("hermes-mcp")
        self.assertFalse(self.skill.exists())

    def test_other_or_disabled_server_and_ambiguous_routes_are_protected(self):
        for item,active in [(dict(setup.server(),enabled=False),False),
                            (dict(command="other",args=[]),False),(setup.server(),True)]:
            self.save(item,active)
            old=self.config.read_bytes()
            with self.assertRaises(RuntimeError):setup.connect("hermes")
            self.assertEqual(old,self.config.read_bytes())
        self.assertFalse(self.calls)

    def test_existing_unmanaged_skill_and_legacy_plugin_are_preserved(self):
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text("custom",encoding="utf-8")
        with self.assertRaises(RuntimeError):setup.connect("hermes")
        self.assertEqual(self.skill.read_text(encoding="utf-8"),"custom")
        plugin=self.home/"plugins/skydivelocal/plugin.yaml"
        plugin.parent.mkdir(parents=True)
        plugin.write_text("managed",encoding="utf-8")
        setup.connect("hermes")
        self.assertFalse(self.calls)

    def test_explicit_native_plugin_registration(self):
        setup.connect("hermes-plugin")
        self.assertTrue((self.home/"plugins/skyuse/plugin.json").is_file())
        self.assertEqual(self.calls,[["hermes","plugins","enable","skyuse"]])
        self.assertFalse(self.skill.exists())


if __name__=="__main__":
    unittest.main()
