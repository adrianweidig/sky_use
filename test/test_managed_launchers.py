"""Regression checks for cmd.exe returning to a launcher after an update."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "distribution" / "managed_files.ps1"
LAUNCHER = ROOT / "skyuse.cmd"
LF = LAUNCHER.read_bytes().replace(b"\r\n", b"\n")
CRLF = LF.replace(b"\n", b"\r\n")
PWSH = shutil.which("pwsh")
# Exercise the exact planner loaded by Install.ps1. The files are disposable.
DRIVER = r"""
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$managed=@{}
$files=@{}
foreach($item in Get-Content -LiteralPath (Join-Path $root 'cases.json') -Raw | ConvertFrom-Json){
    $dest=Join-Path $root $item.name
    $files[$dest]=$item.name
    if($item.previous){$managed[$dest]=$item.previous}
}
$plan=& $env:SKYUSE_TEST_PLAN -SourceRoot (Join-Path $root 'new') -Files $files -Previous $managed
foreach($file in $plan.Updates){
    [IO.File]::Move((Join-Path "$root\new" $files[$file]),$file,$true)
}
foreach($file in $files.Keys){
    if((Get-FileHash -LiteralPath $file).Hash -cne $plan.Hashes[$file]){throw 'Wrong receipt'}
}
$names=@($plan.Updates | ForEach-Object {$files[$_]})
[IO.File]::WriteAllText((Join-Path $root 'changed.json'),(ConvertTo-Json -InputObject $names -Compress))
"""
CHILD = r"""
import os
from pathlib import Path
import subprocess
import sys
assert sys.argv[1:] == ["update", "--apply", "--json"]
base = Path(__file__).resolve().parents[1]
subprocess.run([os.environ["SKYUSE_TEST_PWSH"], "-NoLogo", "-NoProfile", "-NonInteractive",
                "-File", str(base / "fixture.ps1")], check=True, timeout=30)
print("installed", flush=True)
sys.exit(int(os.environ["SKYUSE_TEST_EXIT"]))
"""


@unittest.skipUnless(os.name == "nt", "Windows batch and managed installer")
class ManagedLaunchers(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(PWSH)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="SkyUse launch ")))
        self.env = dict(os.environ, SKYUSE_TEST_PWSH=PWSH, SKYUSE_TEST_PLAN=str(PLAN))
        (self.root / "fixture.ps1").write_text(DRIVER, encoding="utf-8")
        (self.root / "new").mkdir()
        self.cases = []

    def fixture(self, name, current, target, *, previous=True):
        if current is not None:
            (self.root / name).write_bytes(current)
        (self.root / "new" / name).write_bytes(target)
        digest = sha256(current).hexdigest().upper() if previous is True and current is not None else previous
        self.cases.append(dict(name=name, previous=digest))
        (self.root / "cases.json").write_text(json.dumps(self.cases), encoding="utf-8")

    def apply_plan(self):
        return subprocess.run([PWSH, "-NoLogo", "-NoProfile", "-NonInteractive",
                               "-File", str(self.root / "fixture.ps1")],
                              env=self.env, cwd=self.root, capture_output=True, timeout=30)

    def test_running_batch_keeps_offset_and_child_exit_code_in_both_directions(self):
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "skyuse_companion.py").write_text(CHILD, encoding="utf-8")
        subprocess.run([sys.executable, "-I", "-B", "-m", "venv", "--without-pip",
                        str(self.root / "pipeline-venv")], check=True, timeout=30)
        for old, new, code in ((LF, CRLF, 0), (CRLF, LF, 17)):
            with self.subTest(first_line=old.splitlines(True)[0]):
                self.cases.clear()
                self.fixture("skyuse.cmd", old, new)
                launcher = self.root / "skyuse.cmd"
                proc = subprocess.run([str(launcher), "update", "--apply", "--json"], cwd=self.root,
                                      env=dict(self.env, SKYUSE_TEST_EXIT=str(code)),
                                      capture_output=True, timeout=40)
                self.assertEqual(proc.returncode, code, proc.stderr)
                self.assertEqual(proc.stdout.splitlines(), [b"installed"])
                self.assertEqual(proc.stderr, b"")
                self.assertEqual(launcher.read_bytes(), old)
                self.assertEqual(json.loads((self.root / "changed.json").read_bytes()), [])

    def test_only_exact_launcher_line_ending_changes_can_be_kept(self):
        self.fixture("kept.cmd", LF, CRLF)
        self.fixture("case.cmd", LF, CRLF.replace(b"echo", b"ECHO"))
        self.fixture("mixed.cmd", LF, LF.replace(b"\n", b"\r\n", 1))
        self.fixture("bytes.cmd", b"\xff\n", b"\xfe\r\n")
        self.fixture("binary.cmd", b"\0\n", b"\0\r\n")
        self.fixture("other.py", LF, CRLF)
        self.fixture("fresh.cmd", None, CRLF, previous=None)
        result = self.apply_plan()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual(json.loads((self.root / "changed.json").read_bytes()),
                              ["case.cmd", "mixed.cmd", "bytes.cmd", "binary.cmd", "other.py", "fresh.cmd"])

    def test_edited_registered_skill_survives_without_becoming_installer_owned(self):
        skill = self.root / "skills" / "skyuse" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_bytes(b"local preferences")
        (self.root / "new" / "SKILL.md").write_bytes(b"updated guidance")
        (self.root / "script.py").write_bytes(b"old")
        (self.root / "new" / "script.py").write_bytes(b"updated")
        script = r"""
$ErrorActionPreference='Stop'
$skill=Join-Path $PSScriptRoot 'skills/skyuse/SKILL.md'
$code=Join-Path $PSScriptRoot 'script.py'
$src=Join-Path $PSScriptRoot 'new'
$files=@{$skill='SKILL.md';$code='script.py'}
$prior=@{$code=(Get-FileHash -LiteralPath $code).Hash}
function Get-TestPlan {
    & $env:SKYUSE_TEST_PLAN -SourceRoot $src -Files $files -Previous $prior
}
function Test-PlanRefusal {
    try { Get-TestPlan | Out-Null }
    catch {
        if($_.Exception.Message -like 'Abweichende vorhandene Datei*'){return}
        throw
    }
    throw 'Expected a conflict'
}
Test-PlanRefusal
$prior[$skill]='A'*64
$plan=Get-TestPlan
if($plan.Updates.Count -ne 1 -or $plan.Updates[0] -ne $code -or
   $plan.PreservedSkills.Count -ne 1 -or $plan.PreservedSkills[0] -ne $skill -or
   $plan.Hashes[$skill] -cne $prior[$skill]){throw 'Wrong ownership or update plan'}
$prior=$plan.Hashes
$prior[$code]='B'*64
Test-PlanRefusal
"""
        (self.root / "fixture.ps1").write_text(script, encoding="utf-8")
        result = self.apply_plan()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(skill.read_bytes(), b"local preferences")

    def test_unowned_or_modified_launcher_is_preserved_and_update_fails(self):
        for previous in (None, "0" * 64):
            with self.subTest(previous=previous):
                self.cases.clear()
                self.fixture("skyuse.cmd", LF, CRLF, previous=previous)
                result = self.apply_plan()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"Abweichende vorhandene Datei", result.stderr)
                self.assertEqual((self.root / "skyuse.cmd").read_bytes(), LF)
