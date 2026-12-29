"""Build the Windows launcher around a verified SkyUse .pyz. No installer is run."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "distribution"))
from setup_main import unpack

sys.path.insert(0, str(ROOT / "scripts"))


def build(archive, output):
    from skydive_pipeline.studio_launcher import _image
    if output.exists():
        raise FileExistsError(output)
    with zipfile.ZipFile(archive) as package:
        unpack(package)
        if "setup_studio.py" not in package.namelist():
            raise ValueError("The Windows setup needs the full installer.")
    dotnet = Path(os.environ["SystemRoot"]) / "Microsoft.NET"
    compiler = next((p for p in (dotnet / name / "v4.0.30319/csc.exe"
                                 for name in ("FrameworkArm64", "Framework64", "Framework")) if p.is_file()), None)
    if compiler is None:
        raise RuntimeError("The .NET Framework C# compiler is required.")
    with tempfile.TemporaryDirectory(prefix="skyuse-win-", dir=output.parent) as temp:
        icon = Path(temp) / "setup.ico"
        icon.write_bytes(_image("ICO"))
        target = Path(temp) / "SkyUse-Setup.exe"
        subprocess.run([compiler, "/nologo", "/target:winexe", "/platform:anycpu", "/optimize+",
                        "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                        "/reference:System.IO.Compression.dll", "/codepage:65001", f"/win32icon:{icon}",
                        f"/resource:{archive.resolve()},setup.pyz", f"/out:{target}",
                        ROOT / "distribution/setup_runtime.cs", ROOT / "distribution/setup_windows.cs"], check=True)
        target.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.archive, args.output)
