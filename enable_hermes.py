"""Use Hermes' per-profile writer with optimistic locking. Preserve unrelated plugin and tool lists."""
import copy
from pathlib import Path
import sys
sys.path.insert(0,sys.argv[1])
from hermes_cli.config_store import ConfigStore,without_config_backups

name="skyuse"
legacy="skydivelocal"
jobs=[]
with without_config_backups():
    for path in map(Path,sys.argv[2:]):
        store=ConfigStore.for_home(path)
        v=store.cas_version()
        cfg=store.read_unbuffered()
        if {name,legacy}.intersection(cfg.get("plugins",{}).get("disabled") or []):
            raise RuntimeError(f"{path.name} hat SkyUse ausdrücklich deaktiviert.")
        expected=copy.deepcopy(cfg)
        changes={}
        for section,key in (("plugins","enabled"),("platform_toolsets","cli")):
            items=expected.get(section,{}).get(key)
            if not isinstance(items,list):
                raise ValueError(f"{path.name} hat keine explizite Liste für {section}.{key}.")
            migrated=[]
            for entry in items:
                if entry in (legacy,name):
                    if name in migrated:continue
                    entry=name
                migrated.append(entry)
            if name not in migrated:migrated.append(name)
            if items!=migrated:
                items[:]=migrated
                changes[section+"."+key]=items
        jobs.append((store,v,path,changes,expected))
    for store,v,path,changes,expected in jobs:
        if changes:
            store.patch_keys(set_keys=changes,expected_version=v)
        if store.read_unbuffered()!=expected:
            raise RuntimeError(f"Unerwartete Konfigurationsänderung in {path.name}.")
        print("Hermes",path.name,"aktiv",len(changes),"Listen aktualisiert",flush=True)
