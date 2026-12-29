"""Download plan for the GUI. Building it never starts a downloader, pip or a model."""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import urllib.request
from urllib.parse import urlsplit


MODELS = {
    "parakeet:v3": "Parakeet V3 (671 MB)",
    "canary:180m-flash": "Canary 180M Flash (583 MB)",
    "whisper:small": "Whisper Small (251 MB)",
    "whisper:turbo": "Whisper Turbo (1.09 GB)",
}


@dataclass(frozen=True)
class Plan:
    selection: tuple
    packages: str
    model: str
    redist: str


def vc_missing():
    if sys.platform != "win32":
        return ""
    import ctypes
    # Search only the Python application directory and Windows system libraries.
    # ARM64 ONNX uses MSVCP140_1, not the x64-only VCRUNTIME140_1.
    names = ["msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll"]
    if sysconfig.get_platform()=="win-amd64":
        names.append("vcruntime140_1.dll")
    for name in names:
        try:
            ctypes.WinDLL(name, winmode=0x200 | 0x800)
        except OSError:
            return {"win-arm64": "arm64", "win-amd64": "x64"}[sysconfig.get_platform()]
    return ""


def plan(selected, managed=False):
    from skydive_pipeline import studio_recognizer
    voice = selected.get("speech", False)
    packages = ["Pillow", "Pydantic", "PyYAML"]
    if selected.get("studio") or voice:
        packages += ["h11", "segno"]
    if managed:
        packages.append("Playwright")
    if voice or selected.get("freefall"):
        packages += ["MCP", "sounddevice"]
    if voice:
        packages += ["NumPy", "ONNX Runtime", "ONNX ASR"]
    model = (studio_recognizer.load() or "parakeet:v3") if voice else ""
    return Plan(tuple(sorted(selected.items())), ", ".join(packages), model, vc_missing() if voice else "")


def environment():
    # Keep the package source consistent with the review screen. Never forward
    # alternate package indexes, credentials or user-controlled target paths.
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("PIP_")}
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_INDEX_URL="https://pypi.org/simple",
               PIP_DISABLE_PIP_VERSION_CHECK="1")
    # Keep an explicit cache opt-out without forwarding index or target overrides.
    if os.environ.get("PIP_NO_CACHE_DIR", "").strip().lower() in {"1","true","yes","on"}:
        env["PIP_NO_CACHE_DIR"]="1"
    return env


class _MicrosoftOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        address = urlsplit(newurl)
        # The stable vc14 link redirects through a versioned aka.ms permalink
        # before Microsoft sends the client to its signed download.
        alias = (address.hostname == "aka.ms" and
                 re.fullmatch(r"/vs/[0-9]+/release/vc_redist\.(?:x64|arm64)\.exe", address.path, re.I))
        if (address.scheme != "https" or not address.hostname or address.username is not None
                or address.port not in (443, None)
                or not (alias or address.hostname.endswith((".microsoft.com", ".visualstudio.com")))):
            raise OSError("Unexpected Microsoft download location")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def install_vc(arch):
    """Run the signed Microsoft installer only after explicit Voice consent."""
    if arch not in {"x64","arm64"} or sys.platform != "win32":
        raise ValueError("Invalid architecture")
    url = f"https://aka.ms/vc14/vc_redist.{arch}.exe"
    with tempfile.TemporaryDirectory(prefix="skyuse-vc-") as work:
        file = Path(work) / "vc_redist.exe"
        with urllib.request.build_opener(_MicrosoftOnly()).open(url, timeout=60) as src, file.open("xb") as target:
            while chunk := src.read(65536):
                if target.tell()+len(chunk) > 64*1024**2:
                    raise ValueError("Invalid runtime size")
                target.write(chunk)
        # Keep the exact verified file read-locked through launch and UAC.
        command = r"""
$ErrorActionPreference='Stop'
$path=Join-Path (Get-Location).Path 'vc_redist.exe'
$lock=[IO.File]::Open($path,'Open','Read','Read')
try {
    $s=Get-AuthenticodeSignature -LiteralPath $path
    if($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName',$false) -ne 'Microsoft Corporation'){exit 3}
    $p=Start-Process -FilePath $path -ArgumentList '/install','/quiet','/norestart' -Verb RunAs -WindowStyle Hidden -PassThru -Wait
    if($p.ExitCode -notin 0,3010,1638){exit 4}
} finally {$lock.Dispose()}
"""
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.run([ps,"-NoLogo","-NoProfile","-NonInteractive","-Command",command],
                       cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if vc_missing():
            raise OSError("Runtime not available yet")


def ensure_speech(home, cfg, model, events):
    import skyuse_companion as companion
    if model not in MODELS:
        raise ValueError("Unknown speech model")
    args = [companion.python_path(home,cfg), *companion.FLAGS, "-m", "freefall", "speech-model"]
    env = {k:os.environ[k] for k in ("SystemRoot","SystemDrive","WINDIR","HOME","USERPROFILE",
                                     "APPDATA","LOCALAPPDATA","TEMP","TMP","PATH") if k in os.environ}
    opts = dict(cwd=home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    def ready():
        result = subprocess.run([*args,"status"], **opts, check=True, timeout=30)
        return model+" ready" in result.stdout.splitlines()
    if ready():
        return
    events.put(("stage","model"))
    with subprocess.Popen([*args,"install",model], **opts) as child:
        for line in child.stdout:
            if line.startswith("progress "):
                try:
                    value = int(float(line[9:])*100)
                except (ValueError, OverflowError):
                    continue
                if 0 <= value <= 100:
                    events.put(("percent",value))
        if child.wait() or not ready():
            raise OSError("Speech model unavailable")
