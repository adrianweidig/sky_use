"""No installation, external process or registry access in these tests."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"distribution"))
import setup_main as installer


class TestArchive(unittest.TestCase):
    def archive(self, extra=None, bad_hash=False):
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            items = ["__main__.py", "setup_studio.py", "bootstrap.py", "LICENSE", "COMMERCIAL.md", "LICENSES.md", "vendor/freefall/LICENSE",
                     "vendor/freefall/skyuse-runtime.json", "scripts/skyuse_companion.py"]
            for name in items:
                archive.writestr(name,b"data")
            if extra:
                archive.writestr(extra,b"extra")
            files = {name:sha256(b"data").hexdigest() for name in items}
            if bad_hash:
                files["bootstrap.py"] = "0"*64
            archive.writestr(installer.INDEX,json.dumps({"version":"4.0.0","files":files}))
        return ZipFile(data)

    def test_exact_files_and_version(self):
        with tempfile.TemporaryDirectory() as tmp, self.archive() as package:
            folder = Path(tmp)
            self.assertEqual(installer.unpack(package,folder),("4.0.0",9))
            self.assertEqual((folder/"bootstrap.py").read_bytes(),b"data")
            self.assertFalse((folder/"__main__.py").exists())
            with self.assertRaises(FileExistsError):
                installer.unpack(package,folder)

    def test_reject_undeclared_ambiguous_and_damaged_entries(self):
        for name in ("app.db","Bootstrap.py","../outside.py","dir/CON.txt",r"D:\files","dir/name."):
            with self.subTest(name=name), self.archive(name) as package, self.assertRaises(ValueError):
                installer.unpack(package)
        with self.archive(bad_hash=True) as package, self.assertRaisesRegex(ValueError,"modified"):
            installer.unpack(package)


if __name__=="__main__":
    unittest.main()
