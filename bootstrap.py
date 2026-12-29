"""Install the user-scoped runtime and client adapters for this desktop."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import sysconfig
import tempfile

SOURCE=Path(__file__).resolve().parent
WIN=os.name=="nt"
if WIN:
    BASE=Path(os.environ.get("LOCALAPPDATA",Path.home()/"AppData"/"Local"))
elif sys.platform=="darwin":
    BASE=Path.home()/"Library"/"Application Support"
else:
    BASE=Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local"/"share").expanduser()
if not BASE.is_absolute():
    raise RuntimeError("Das Datenverzeichnis muss absolut angegeben werden.")
ROOT=BASE/"SkyUse"
VENV=ROOT/"pipeline-venv"
PYTHON=VENV/("Scripts/python.exe" if WIN else "bin/python")
SCRIPT=ROOT/"scripts"/"skytools.py"
MARKER=ROOT/"install.json"
VERSION="4.7.3"
FLAGS=["-I","-B","-X","utf8"]
CLIENTS=("codex","claude","hermes","hermes-mcp","hermes-plugin","cline-cli")
sys.path.insert(0,str(SOURCE/"scripts"))
import skyuse_companion as companion
from skyuse_profiles import CORE_MODULES, core_file, core_only


def run(argv,**opts):
    result=subprocess.run([str(s) for s in argv],**opts)
    if result.returncode:
        raise RuntimeError(f"{Path(argv[0]).name} meldet Fehler {result.returncode}. Hinweise oben prüfen.")
    return result


def dump(data):
    return (json.dumps(data,ensure_ascii=False,indent=2)+"\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path,data,managed=None):
    if path.is_symlink():raise RuntimeError("Verknüpfung am Ziel bleibt unverändert.")
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temp.write(data)
    staging=Path(temp.name)
    try:
        try:staging.replace(path)
        except PermissionError:
            # Keep an already running plugin host alive when Windows has
            # mapped its native image. Only rotate the verified previous DLL.
            if (not managed or path.suffix.lower()!=".dll" or path.is_symlink()
                    or not path.is_file() or digest(path.read_bytes())!=managed):raise
            held=path.with_name(f"{path.name}.{managed}.in-use.disabled")
            if held.exists():raise
            path.rename(held)
            try:staging.rename(path)
            except BaseException:
                held.rename(path)
                raise
    finally:staging.unlink(missing_ok=True)


def server():
    from skydive_pipeline.mcp_profiles import launcher
    return launcher(PYTHON,SCRIPT)


def native_build():
    """Build the dependency-free kernel for the host, never in the checkout."""
    import ctypes
    suffix=".dylib" if sys.platform=="darwin" else ".so"
    name="libskyuse_vision"+suffix
    if not shutil.which("cargo"):
        raise RuntimeError("Rust mit Cargo fehlt. https://rustup.rs/ und die Plattformhinweise in docs/platforms.md beachten.")
    with tempfile.TemporaryDirectory(prefix="skyuse-rust-") as directory:
        run(["cargo","build","--offline","--locked","--release","--target-dir",directory,
             "--manifest-path",SOURCE/"native"/"Cargo.toml"],cwd=SOURCE,stdout=sys.stderr)
        path=Path(directory)/"release"/name
        if not path.is_file() or ctypes.CDLL(str(path)).skyuse_vision_abi()!=1:
            raise RuntimeError("Bildkern und Python-Architektur stimmen nicht überein.")
        return "scripts/"+name,path.read_bytes()


def payload(*, core=False):
    if WIN and sysconfig.get_platform().casefold() not in ("win-amd64","win-arm64","win32"):
        raise RuntimeError("Windows benötigt Python für x86, x64 oder ARM64.")
    if not WIN and sys.platform not in ("linux","darwin"):
        raise RuntimeError("Ein Windows-, macOS- oder Linux-Desktop ist erforderlich.")
    if sys.platform=="darwin" and int(platform.mac_ver()[0].split(".")[0])<14:
        raise RuntimeError("macOS 14 oder neuer erforderlich.")
    if sys.version_info<(3,11):
        raise RuntimeError("Bitte Python ab 3.11 installieren, empfohlen wird Python 3.13.")
    files={}
    for pattern in ("scripts/*.py","scripts/skydive_pipeline/*.py","scripts/x64/*.dll","scripts/x86/*.dll",
                    "plugins/skyuse/**/*",".agents/plugins/marketplace.json",
                    ".claude-plugin/marketplace.json","scripts/stream-31.dll","scripts/features.dll",
                    "requirements-core.txt","requirements-studio.txt","LICENSE","COMMERCIAL.md","LICENSES.md","docs/*.md","docs/media/skyuse-poster.jpg","docs/media/skyuse-*.png",
                    "README.md","README.de.md","bootstrap.py","setup.cmd","setup.sh"):
        for path in SOURCE.glob(pattern):
            if (not path.is_file() or "__pycache__" in path.parts or path.suffix==".pyc"):continue
            if not path.resolve().is_relative_to(SOURCE):raise RuntimeError("Datei außerhalb des Pakets.")
            relative=path.relative_to(SOURCE).as_posix()
            if core and not core_file(relative):continue
            if not WIN and path.suffix in (".cmd",".dll"):continue
            files[relative]=path.read_bytes()
    # Portable installs never start containers or require the original machine's model cache.
    files["scripts/config.yaml"]=b"decision_mode: model\n"
    if core:
        if not CORE_MODULES <= files.keys():
            raise RuntimeError("The SkyUse Core archive is incomplete.")
    else:
        files.update(companion.files(SOURCE))
    if not WIN:
        name,library=native_build()
        files[name]=library
    for folder,machine in ((("scripts/",0xAA64),("scripts/x64/",0x8664),("scripts/x86/",0x14c)) if WIN else ()):
        for name in ("stream-31.dll","features.dll"):
            image=files[folder+name]
            if struct.unpack_from("<H",image,struct.unpack_from("<I",image,60)[0]+4)[0]!=machine:
                raise RuntimeError("Falsche Architektur im Paket.")
    if not all(name in files for name in ("scripts/skytools.py","scripts/skydive_pipeline/goal_route.py",
            "scripts/skydive_pipeline/simulation.py","plugins/skyuse/plugin.json",
            "plugins/skyuse/.codex-plugin/plugin.json","plugins/skyuse/.claude-plugin/plugin.json",
            ".agents/plugins/marketplace.json",".claude-plugin/marketplace.json")):
        raise RuntimeError("Unvollständiges SkyUse-Paket.")
    cfg={"mcpServers":{"skyuse":server()}}
    files["mcp.json"]=dump(cfg)
    # Native paths avoid shell quoting and PATH dependencies in client subprocesses.
    for name in ("codex","claude"):
        files[f"plugins/skyuse/{name}.mcp.json"]=dump(cfg)
    if not WIN:
        files["plugins/skyuse/mcp.json"]=dump({"mcpServers":{"skyuse":{"type":"stdio",**server()}}})
        if not core:files["freefall"]=b'#!/bin/sh\nbase=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec "$base/pipeline-venv/bin/python" -I -B "$base/scripts/skyuse_companion.py" freefall "$@"\n'
        files["skyuse"]=b'#!/bin/sh\nbase=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec "$base/pipeline-venv/bin/python" -I -B "$base/bootstrap.py" "$@"\n'
        return files
    if not core:files["freefall.cmd"]=(b'@echo off\r\n"%~dp0pipeline-venv\\Scripts\\python.exe" -I -B -X utf8 '
                             b'"%~dp0scripts\\skyuse_companion.py" freefall %*\r\nexit /b %errorlevel%\r\n')
    files["skyuse.cmd"]=(b'@echo off\r\n"%~dp0pipeline-venv\\Scripts\\python.exe" -I -B -X utf8 '
                           b'"%~dp0bootstrap.py" %*\r\nexit /b %errorlevel%\r\n')
    return files


def deploy(folder,files,marker, *, interface=None):
    receipt=json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
    old=receipt["files"] if receipt else {}
    new={name:digest(data) for name,data in files.items()}
    todo=[]
    for name,data in files.items():
        dest=folder/name
        if not dest.resolve().is_relative_to(folder.resolve()):
            raise RuntimeError("Ziel liegt außerhalb des SkyUse-Verzeichnisses.")
        if dest.exists():
            current=digest(dest.read_bytes())
            if current==new[name]:continue
            if old.get(name)!=current:
                raise RuntimeError(f"Lokale Änderung geschützt. Datei prüfen: {dest}")
        todo.append((dest,data,old.get(name)))
    retired="scripts/skydive_pipeline/service.py"
    previous=folder/retired
    remove=retired in old and retired not in new and previous.exists()
    if remove and (previous.is_symlink() or not previous.is_file()
                   or not previous.resolve().is_relative_to(folder.resolve())
                   or digest(previous.read_bytes())!=old[retired]):
        raise RuntimeError("Lokale Änderung am alten Modellstarter geschützt.")
    for dest,data,managed in sorted(todo,key=lambda item:item[0].suffix.lower() not in (".dll",".dylib",".so")):
        write(dest,data,managed)
        if not WIN and (dest.name in ("setup.sh","skyuse","freefall","AppRun") or dest.suffix==".sh"):dest.chmod(0o700)
    if remove:
        if previous.is_symlink() or digest(previous.read_bytes())!=old[retired]:
            raise RuntimeError("Alter Modellstarter wurde während der Installation geändert.")
        previous.unlink()
    updated={"version":VERSION,"files":new}
    if interface:
        updated["interface"]=interface
    if todo or receipt!=updated:
        write(marker,dump(updated))
    return len(todo)


def install(*, core=False, voice_only=False):
    if WIN and (ROOT/"managed-install.json").exists():
        raise RuntimeError("Die lokale SkyUse-Laufzeit wird bereits verwaltet. Bitte SkyUse update oder Install.ps1 verwenden.")
    if core and ((ROOT/"scripts/skyuse_studio.py").exists() or companion.manifest(ROOT).exists()):
        raise RuntimeError("This profile already has Studio or a companion. Use the full SkyUse installer to update it.")
    if voice_only and (ROOT/"scripts/skyuse_studio.py").exists():
        from skyuse_profiles import voice_interface
        voice_only=voice_interface(ROOT)  # updates never hide an existing Studio
    files=payload(core=core)
    if not PYTHON.is_file():
        extra=["--system-site-packages"] if sys.platform=="linux" else []
        run([sys.executable,*FLAGS,"-m","venv",*extra,VENV])
    deps=["requirements-core.txt"] + ([] if core else ["requirements-studio.txt"])
    imports="import pydantic_settings,PIL,yaml,pydantic" + ("" if core else ",h11,segno")
    if (not MARKER.is_file() or any(not (ROOT/name).is_file() or (ROOT/name).read_bytes()!=files[name] for name in deps)
            or subprocess.call([str(PYTHON),*FLAGS,"-c",imports])!=0):
        run([PYTHON,*FLAGS,"-m","pip","install","--disable-pip-version-check","--no-input",
             "--prefer-binary" if sys.platform=="linux" else "--only-binary=:all:",
             *(value for name in deps for value in ("-r",SOURCE/name))])
    updated=deploy(ROOT,files,MARKER,interface="voice" if voice_only else None)
    print(f"SkyUse {VERSION} hat {updated} Dateien aktualisiert.\n{ROOT}",flush=True)
    print("MCP für weitere Clients",ROOT/"mcp.json",flush=True)


def client_path(client):
    if client=="cline-cli":
        client="cline"
    if client not in ("codex","hermes","claude","cline"):
        return None
    names=(client+".exe",client+".cmd") if WIN else (client,)
    for name in names:
        path=shutil.which(name)
        if path and Path(path).is_absolute() and Path(path).parent.resolve()!=Path.cwd().resolve():
            return path
    # App-menu launches may have a shorter PATH than the user's shell.
    folders=[Path.home()/".local/bin"]
    if WIN:
        folders += [Path(os.environ.get("APPDATA",Path.home()/"AppData/Roaming"))/"npm",
                    BASE/"Microsoft/WindowsApps"]
    else:
        folders += [Path("/usr/local/bin"),Path("/opt/homebrew/bin")]
    for folder in folders:
        if not folder.is_absolute() or folder.resolve()==Path.cwd().resolve():
            continue
        for name in names:
            binary=folder/name
            if binary.is_file() and os.access(binary,os.X_OK):
                return str(binary)
    return None


def hermes_state(home):
    """Check only the local binding. Never return other servers, secrets or YAML."""
    config=home/"config.yaml"
    if not config.exists():return "new"
    probe="""
import sys,json,yaml
from pathlib import Path
try:
    cfg=yaml.safe_load(Path(sys.argv[1]).read_text(encoding="utf-8-sig")) or {}
    active=(cfg.get("plugins") or {}).get("enabled") or []
    servers=cfg.get("mcp_servers") or {}
    if "skyuse" not in servers:
        print("plugin" if "skyuse" in active else "absent")
    else:
        entry=servers["skyuse"]
        expected=json.loads(sys.argv[2])
        same=all(entry.get(k)==v for k,v in expected.items()) and not entry.get("url")
        print("linked" if same and entry.get("enabled",True) is True and "skyuse" not in active else "conflict")
except Exception:
    print("error")
"""
    output=run([PYTHON,*FLAGS,"-c",probe,config,json.dumps(server())],
               capture_output=True,encoding="utf-8")
    status=output.stdout.strip()
    if status not in ("new","absent","plugin","linked","conflict"):
        raise RuntimeError("Hermes-Konfiguration nicht eindeutig lesbar. Keine Änderung.")
    return status


def connect_hermes(binary,client):
    default=BASE/"hermes" if (BASE/"hermes"/"config.yaml").is_file() else Path.home()/".hermes"
    home=Path(os.environ.get("HERMES_HOME",default)).expanduser().resolve()
    dest=home/"plugins"/"skyuse"
    if any((home/"plugins"/name/"plugin.yaml").exists() for name in ("skyuse","skydivelocal")):
        print("Hermes nutzt bereits die verwaltete Integration SkyUse. Keine zweite Registrierung.")
        return
    state=hermes_state(home)
    if state=="conflict":
        raise RuntimeError("Ein abweichender oder deaktivierter MCP-Eintrag skyuse bleibt unverändert.")
    # Activating a native plugin can trigger a full Hermes environment rebuild.
    # New profiles and Windows on ARM can use the built-in stdio registration.
    arm=WIN and ("arm64" in {platform.machine().lower(),os.getenv("PROCESSOR_ARCHITEW6432","").lower()}
                 or sysconfig.get_platform()=="win-arm64")
    use_mcp=(client=="hermes-mcp" or
             client=="hermes" and (state=="linked" or
             (state!="plugin" and not dest.exists() and (state=="new" or arm))))
    env=dict(os.environ,HERMES_HOME=str(home))
    folder=ROOT/"plugins"/"skyuse"
    if use_mcp:
        if state=="plugin" or dest.exists() and not (dest/".skyuse-install.json").is_file():
            raise RuntimeError("Vorhandenes Hermes-Plugin prüfen. Keine doppelte Registrierung.")
        skills=home/"skills"/"skyuse"
        marker=skills/".skyuse-install.json"
        if skills.exists() and not marker.exists():
            raise RuntimeError("Vorhandener Hermes-Skill skyuse bleibt unverändert.")
        if state!="linked":
            spec=server()
            run([binary,"mcp","add","skyuse","--command",spec["command"],"--args",*spec["args"]],env=env)
            # Some CLI versions return zero even when the operator cancels.
            if hermes_state(home)!="linked":
                raise RuntimeError("Hermes hat die MCP-Verbindung nicht aktiviert. Auswahl oder Profil prüfen.")
        deploy(skills,{"SKILL.md":(folder/"skills"/"skyuse"/"SKILL.md").read_bytes()},marker)
        print("MCP und SkyUse-Skill in Hermes registriert. Neue Sitzung öffnen.")
        return
    if state=="linked":
        raise RuntimeError("Hermes nutzt bereits SkyUse per MCP. Keine zweite Registrierung.")
    marker=dest/".skyuse-install.json"
    if dest.exists() and not marker.exists():raise RuntimeError("Vorhandenes Hermes-Plugin bleibt unverändert.")
    files={p.relative_to(folder).as_posix():p.read_bytes() for p in folder.rglob("*")
           if p.is_file() and (p.name in ("launch.cmd","mcp.json","SKILL.md") or p==folder/"plugin.json")}
    deploy(dest,files,marker)
    try:
        run([binary,"plugins","enable","skyuse"],env=env)
    except RuntimeError as exc:
        raise RuntimeError("Hermes konnte das Plugin nicht aktivieren. Bei einem fehlgeschlagenen "
                           "Umgebungsaufbau den Hermes-Status prüfen und connect --client hermes-mcp verwenden.") from exc
    print("Portables SkyUse-Plugin in Hermes registriert. Neue Sitzung öffnen.")


def connect(client):
    if client=="cline-cli":
        from skydive_pipeline.mcp_profiles import connect_cline
        base=Path(os.environ.get("CLINE_DIR") or Path.home()/".cline")
        data=Path(os.environ.get("CLINE_DATA_DIR") or base/"data")
        target=Path(os.environ.get("CLINE_MCP_SETTINGS_PATH") or data/"settings"/"cline_mcp_settings.json")
        created=connect_cline(server(),target)
        print("SkyUse added to Cline CLI." if created else "SkyUse is already configured for Cline CLI.")
        return
    hermes=client in ("hermes","hermes-mcp","hermes-plugin")
    binary=client_path("hermes" if hermes else client)
    if not binary:
        raise RuntimeError(f"{client} ist im Suchpfad nicht verfügbar. Client installieren oder mcp.json verwenden.")
    if hermes:
        return connect_hermes(binary,client)
    if client=="codex":
        result=run([binary,"plugin","marketplace","list","--json"],capture_output=True,encoding="utf-8")
        markets=json.loads(result.stdout)["marketplaces"]
        existing=next((m for m in markets if m["name"]=="skyuse-local"),None)
        if existing and Path(existing["root"]).resolve()!=ROOT.resolve():
            raise RuntimeError("Gleichnamiger Codex-Katalog ist bereits anderweitig registriert.")
        if any(m["name"]=="asus-local" for m in markets) and ((ROOT/"managed-install.json").exists() or (BASE/"SkydiveLocal"/"install.json").exists()):
            print("Codex nutzt bereits die verwaltete Integration SkyUse. Keine zweite Registrierung.")
            return
        if not existing:run([binary,"plugin","marketplace","add",ROOT])
        run([binary,"plugin","add","skyuse@skyuse-local"])
    else:
        result=run([binary,"plugin","marketplace","list","--json"],capture_output=True,encoding="utf-8")
        markets=json.loads(result.stdout)
        existing=next((m for m in markets if m["name"]=="skyuse-local"),None)
        if existing and Path(existing.get("path") or existing.get("installLocation") or "").resolve()!=ROOT.resolve():
            raise RuntimeError("Gleichnamiger Claude-Katalog ist bereits anderweitig registriert.")
        if not existing:run([binary,"plugin","marketplace","add",ROOT])
        run([binary,"plugin","install","skyuse@skyuse-local"])
    print(f"Registriert für {client}. Neue Sitzung öffnen.")


def main():
    if sys.argv[1:2] and sys.argv[1] in companion.ACTIONS:
        target=ROOT
        if WIN and not PYTHON.is_file() and (BASE/"SkydiveLocal"/"scripts"/"skyuse_companion.py").is_file():
            target=BASE/"SkydiveLocal"
        script=target/"scripts"/"skyuse_companion.py"
        if not script.is_file():
            raise RuntimeError("Run setup install first. Add --with-freefall for the optional companion.")
        interpreter=target/"pipeline-venv"/companion.PY
        raise SystemExit(subprocess.call([interpreter,*FLAGS,script,*sys.argv[1:]]))
    if sys.argv[1:2]==["config"]:
        from skydive_pipeline.mcp_profiles import cli
        return cli(server(),sys.argv[2:])
    parser=argparse.ArgumentParser(prog="setup.cmd" if WIN else "./setup.sh",description="SkyUse desktop tools.",
        epilog="After installation: status, capabilities, config --client vscode, benchmark, studio, shortcut, learn, memory, windows, pilot, live, listen, dictate, voice, freefall <command>, references, native, local-mcp, background, app, companion status. Run freefall --help for the compatible CLI.")
    parser.add_argument("--version",action="version",version="SkyUse "+VERSION)
    parser.add_argument("action",nargs="?",choices=("install","setup","model","check","mcp","config","connect"))
    parser.add_argument("--client",choices=CLIENTS,action="append",default=[])
    parser.add_argument("--profile",choices=("core","studio","voice","voice-only"),
                        help="Core installs only MCP and its local tools. Studio adds the GUI. Voice adds local speech. Voice-only opens just the voice workspace.")
    parser.add_argument("--with-freefall",action="store_true",help="Include the isolated Freefall CLI and nine extra MCP tools.")
    parser.add_argument("--shortcut",action="store_true",help="Add a per-user SkyUse Studio launcher.")
    parser.add_argument("--register-launcher", action="store_true",
                        help="Also list the Start menu launcher in Windows Installed apps. Requires --shortcut.")
    parser.add_argument("--local-stt",action="store_true",help="Also install on-device speech libraries on Python 3.12/3.13.")
    if sys.argv[1:2] in (["model"],["check"]):
        extras=sys.argv[2:]
        args=parser.parse_args(sys.argv[1:2])
    else:
        args=parser.parse_args()
        extras=[]
    action=args.action
    if args.profile and action!="install":
        parser.error("--profile requires install")
    core=args.profile=="core" or (not args.profile and core_only(SOURCE))
    if core and (args.with_freefall or args.local_stt or args.shortcut):
        parser.error("Use a full Studio or Voice installer for these options.")
    if action=="install" and not core and core_only(SOURCE):
        parser.error("Download the full SkyUse installer to add Studio or Voice.")
    if args.profile in ("voice","voice-only"):
        if sys.version_info[:2] not in ((3,12),(3,13)) or (WIN and sys.maxsize<2**32):
            parser.error("The Voice profile needs 64-bit Python 3.12 or 3.13.")
        args.local_stt=True
    if args.register_launcher and (not WIN or not args.shortcut or args.profile=="voice-only"):
        parser.error("--register-launcher requires Windows and --shortcut")
    if (args.with_freefall or args.local_stt or args.shortcut) and action not in (None,"setup","install"):
        parser.error("--with-freefall, --local-stt and --shortcut are install options")
    if action in (None,"setup","install"):
        if SOURCE==ROOT and action is not None:
            raise RuntimeError("Für Updates das Setup im entpackten Paket verwenden.")
        if SOURCE!=ROOT:
            if args.profile=="voice-only":install(voice_only=True)
            elif core:install(core=True)
            else:install()
        current={} if core else companion.recorded(ROOT)
        if args.with_freefall or args.local_stt or current.get("enabled"):
            companion.install(ROOT,local_stt=args.local_stt or current.get("local_stt",False))
        if args.shortcut:
            shortcut=[PYTHON,*FLAGS,ROOT/"scripts"/"skyuse_companion.py","shortcut","install"]
            if args.profile!="voice-only":
                run(shortcut)
            if args.profile in ("voice","voice-only"):
                run([*shortcut,"--voice"])
            if args.register_launcher:
                run([PYTHON,*FLAGS,ROOT/"scripts"/"skyuse_companion.py","launcher","register"])
        if action in (None,"setup") and not args.client:
            clients=input("Gewünschte Clients eingeben (codex claude hermes, leer für MCP) ").lower().replace(","," ").split()
            if any(c not in CLIENTS for c in clients):raise ValueError("Unbekannter Client.")
            args.client=clients
            if input("Eigenen Entscheidungsdienst statt automatischer Erkennung verbinden? [j/N] ").strip().lower() in ("j","ja","y","yes"):
                run([PYTHON,*FLAGS,ROOT/"scripts"/"setup_model.py","model"])
    elif WIN and action in ("model","check") and not PYTHON.is_file() and (BASE/"SkydiveLocal"/"scripts"/"setup_model.py").is_file():
        legacy=BASE/"SkydiveLocal"
        run([legacy/"pipeline-venv"/"Scripts"/"python.exe",*FLAGS,legacy/"scripts"/"setup_model.py",action,*extras])
        return
    elif not PYTHON.is_file() or not SCRIPT.is_file():
        raise RuntimeError("Zuerst install im entpackten SkyUse-Paket ausführen.")
    if action=="connect" and not args.client:parser.error("--client fehlt")
    if action in (None,"install","setup","connect"):
        failures=[]
        for client in dict.fromkeys(args.client):
            try:connect(client)
            except (OSError,ValueError,RuntimeError,KeyError) as exc:failures.append(str(exc))
        if failures:raise RuntimeError("\n".join(failures))
    elif action=="config":
        from skydive_pipeline.mcp_profiles import cli
        cli(server(),["--client",*args.client] if args.client else [])
    elif action=="mcp":
        run([PYTHON,*FLAGS,SCRIPT])
    elif action in ("model","check"):
        run([PYTHON,*FLAGS,ROOT/"scripts"/"setup_model.py",action,*extras])


if __name__=="__main__":
    try:main()
    except (OSError,ValueError,RuntimeError,KeyError,EOFError,subprocess.SubprocessError) as exc:
        print("SkyUse",exc,file=sys.stderr)
        raise SystemExit(1)
