"""Read the current decision service without controlling the provider or scanning ports."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from typing import Literal

from .config import CustomDecision, LiveSchedule

ASUS_BINDING = ("http://127.0.0.1:8002", "nemotron-decision", "decide")
ASUS_CHECKPOINT = "nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4"
ENV_KEY = "ECLIPSE_DECISION_API_KEY"
FIELDS = {"schema","state","url","model","protocol","capabilities","auth_ref","expires_at"}
ALLOWED = {"choice","text","image","motion_facts"}


class PublishedDecision(CustomDecision):
    """Client-side binding. Expiry is revalidated, never extended by the client."""
    capabilities: tuple[str,...]
    auth_ref: Literal["none","asus-engine","env:ECLIPSE_DECISION_API_KEY"]

    def identity(self):
        return self.url,self.model,self.protocol,self.capabilities,self.auth_ref


def service_file():
    if "SKYUSE_DECISION_FILE" in os.environ:
        return Path(os.environ["SKYUSE_DECISION_FILE"])
    root = os.getenv("LOCALAPPDATA")
    if not root:
        return None
    return Path(root)/"io.github.adrianweidig.eclipse-vllm"/"decision.json"


def _read(path,limit):
    if (not path.is_absolute() or str(path).startswith(("\\\\","//")) or path.is_symlink()
            or getattr(path.parent,"is_junction",lambda:False)() or path.parent.is_symlink()):
        raise ValueError()
    info=path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size>limit:raise ValueError()
    with path.open("rb") as src:
        body=src.read(limit+1)
    if len(body)>limit:raise ValueError()
    return body


def _unique(items):
    data=dict(items)
    if len(data)!=len(items):raise ValueError()
    return data


def discover(schedule=None):
    """Accept only a short-lived schema-1 loopback announcement. No HTTP, no secret reads."""
    try:
        path=service_file()
        if path is None:return "missing",None
        data=json.loads(_read(path,8192).decode("utf-8-sig"),object_pairs_hook=_unique)
        if type(data) is not dict or type(data.get("schema")) is not int or data["schema"]!=1:
            return "invalid",None
        if data=={"schema":1,"state":"off"}:return "off",None
        if set(data)!=FIELDS or data["state"]!="ready":return "invalid",None
        now=time.time()
        expiry=data["expires_at"]
        if type(expiry) is not int or expiry>now+60:return "invalid",None
        if expiry<=now:return "expired",None
        url,model,protocol=data["url"],data["model"],data["protocol"]
        if (not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}",url)
                or protocol not in ("systemone","decide")):
            return "invalid",None
        caps=data["capabilities"]
        if (type(caps) is not list or any(type(c) is not str for c in caps)
                or len(caps)!=len(set(caps)) or not {"choice","text"}<=set(caps)<=ALLOWED
                or protocol=="decide" and "image" in caps):
            return "invalid",None
        auth=data["auth_ref"]
        token_env=checkpoint=""
        if auth=="asus-engine":
            if sys.platform!="win32" or (url,model,protocol)!=ASUS_BINDING:return "untrusted",None
            checkpoint=ASUS_CHECKPOINT
        elif auth=="env:"+ENV_KEY:
            # An announcement alone cannot choose where a user's secret is sent.
            if os.getenv("SKYUSE_TRUSTED_DECISION")!=f"{url}|{model}|{protocol}":
                return "untrusted",None
            token_env=ENV_KEY
        elif auth!="none":return "untrusted",None
        return "ready",PublishedDecision(url=url,model=model,protocol=protocol,
                 capabilities=tuple(sorted(caps)),auth_ref=auth,token_env=token_env,
                 checkpoint=checkpoint,timeout_s=3 if protocol=="decide" else 15,
                 live=schedule or LiveSchedule())
    except FileNotFoundError:
        return "missing",None
    except (OSError,ValueError,TypeError,KeyError,RecursionError,OverflowError):
        return "invalid",None


class BindingChanged(RuntimeError):
    """A session cannot follow a provider change while it holds window permissions."""


def assert_current(endpoint):
    if isinstance(endpoint,PublishedDecision):
        state,now=discover(endpoint.live)
        if state!="ready" or now.identity()!=endpoint.identity():
            raise BindingChanged("Entscheidungsdienst gestoppt oder gewechselt. Status prüfen und Sitzung neu beginnen.")


def engine_key(endpoint):
    if (not isinstance(endpoint,PublishedDecision) or endpoint.auth_ref!="asus-engine"
            or (endpoint.url,endpoint.model,endpoint.protocol)!=ASUS_BINDING
            or endpoint.checkpoint!=ASUS_CHECKPOINT or sys.platform!="win32"):
        raise RuntimeError("Lokale Dienstbindung stimmt nicht.")
    assert_current(endpoint)
    try:
        path=Path(os.environ["LOCALAPPDATA"])/"ASUS-Qwen4"/"secrets"/"engine.key"
        return _read(path,8192).decode("ascii").strip()
    except (OSError,ValueError,KeyError):
        raise RuntimeError("Anmeldung am lokalen Entscheidungsdienst fehlt.") from None


def local_decider(endpoint):
    """The Freefall adapter only accepts local, non-cloud model bindings."""
    return not getattr(endpoint, "remote", False) and not endpoint.model.lower().endswith((":cloud", "-cloud"))


def capabilities(endpoint):
    if endpoint is None:return ()
    if isinstance(endpoint,PublishedDecision):return endpoint.capabilities
    protocol=getattr(endpoint,"protocol","systemone")
    if protocol=="decide":return ("choice","text","motion_facts")
    if protocol=="systemone" and not getattr(endpoint,"remote",False):
        return ("choice","text","image","motion_facts")
    return ("choice","text","image")


def require_input(settings,mode):
    ep=settings.decision
    if settings.decision_mode!="model" or ep is None:
        raise ValueError("Kein aktiver Entscheidungsdienst. Dienst im Modellmanager bereitstellen oder vorhandenen Endpunkt verbinden. Native Bedienung ist verfügbar.")
    assert_current(ep)
    if mode not in capabilities(ep):
        if mode=="image":
            raise ValueError("Der aktive Dienst nimmt keine Bilder an. Textmerkmale sind möglich, wenn die nötigen Beobachtungen vorliegen.")
        raise ValueError("Der aktive Dienst unterstützt diese Eingabe nicht. Fähigkeiten in skydive_status prüfen.")
    return ep
