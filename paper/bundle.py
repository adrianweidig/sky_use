"""Bundle the self-contained manuscript for review. Offline and TeX sources only."""
import argparse
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT=Path(__file__).resolve().parent


def sources():
    inputs=["main.tex"]
    files={}
    while inputs:
        name=inputs.pop(0)
        if name in files:continue
        if not re.fullmatch(r"[a-z0-9_-]+\.tex",name):
            raise ValueError(f"Unexpected source name {name}")
        p=ROOT/name
        if p.is_symlink() or p.resolve().parent!=ROOT:
            raise ValueError(f"Source outside manuscript directory {name}")
        raw=p.read_text(encoding="utf-8")
        files[name]=raw.encode("utf-8")
        for stem in re.findall(r"\\input\{([^}]+)\}",raw):
            inputs.append(stem if stem.endswith(".tex") else stem+".tex")
    return files


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("--check",action="store_true",help="Validate an existing source archive.")
    args=parser.parse_args()
    if args.archive.suffix.casefold()!=".zip":
        parser.error("Use a .zip file")
    files=sources()
    if not args.check:
        with ZipFile(args.archive,"x") as z:
            for name,data in files.items():
                entry=ZipInfo(name,date_time=(2026,12,24,0,0,0))
                entry.create_system=3
                entry.external_attr=0o100644<<16
                z.writestr(entry,data,compress_type=ZIP_DEFLATED)
    with ZipFile(args.archive) as z:
        if (z.testzip() or z.namelist()!=list(files) or
                any(z.read(name)!=data for name,data in files.items())):
            raise ValueError("Archive differs from the manuscript sources")
    print(f"Verified {len(files)} TeX files. Main source is main.tex.")


if __name__=="__main__":main()
