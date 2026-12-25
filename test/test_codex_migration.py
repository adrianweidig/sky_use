"""Only the installer-managed switch may be removed from a Codex profile."""
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"distribution"))
import retire_codex as profile

OLD=b'[plugins."skydivelocal@asus-local"]\r\nenabled = true\r\n'
NEW=b'[plugins."skyuse@asus-local"]\r\nenabled = true\r\n'
OTHER=b'# test\r\n[ui]\r\nscale = 2\r\n'


class Migration(unittest.TestCase):
    def test_exact_switch_and_locked_working_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"config.toml"
            path.write_bytes(OTHER+OLD+NEW)
            profile.remove_switch(root)
            self.assertEqual(path.read_bytes(),OTHER+NEW)
            self.assertEqual(profile.migrate(path.read_bytes()),OTHER+NEW)
            self.assertEqual(list(root.iterdir()),[path])

    def test_preserve_nonstandard_old_settings_and_inactive_replacement(self):
        for raw in (OLD,OLD+NEW.replace(b"true",b"false"),OLD+b'option = "custom"\n'+NEW,
                    OLD.replace(b'enabled = true',b'enabled = true # manual')+NEW):
            with self.subTest(case=raw),self.assertRaises(ValueError):
                profile.migrate(raw)

    def test_multiline_content_is_untouched(self):
        fake=b"message = '''\r\n"+OLD+b"'''\r\n"
        self.assertEqual(profile.migrate(fake+OTHER+NEW),fake+OTHER+NEW)
        with self.assertRaises(ValueError):profile.migrate(fake+OTHER+NEW+OLD)

    def test_bom_and_adjacent_profiles_are_unchanged(self):
        raw=b"\xef\xbb\xbf"+NEW+OLD+OTHER
        self.assertEqual(profile.migrate(raw),b"\xef\xbb\xbf"+NEW+OTHER)
        self.assertEqual(tomllib.loads(profile.migrate(raw).decode("utf-8-sig"))["ui"]["scale"],2)


if __name__=="__main__":
    unittest.main()
