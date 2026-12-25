from pathlib import Path
import json
import os
import re
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, StrictBool, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APPROVED = {
    "vllm-sr/d3-flash": "apache-2.0",
    "Cloudflare/clef-flash": "apache-2.0",
    "eschatialabs/Deixis-4B": "apache-2.0",
    "ByteDance-Seed/UI-TARS-1.5-7B": "apache-2.0",
    "Qwen/Qwen2.5-VL-32B-Instruct": "apache-2.0",
}


class Endpoint(BaseModel):
    url: str
    model: str
    token_env: str = ""
    timeout_s: float = Field(30, gt=0, le=300)

    @model_validator(mode="after")
    def local_and_licensed(self):
        u = urlsplit(self.url)
        if (u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1")
                or u.username or u.password or u.query or u.fragment or u.path not in ("", "/")):
            raise ValueError("Nur lokale HTTP-Basisadressen sind erlaubt.")
        if self.model not in APPROVED:
            raise ValueError("Modell fehlt in der geprüften Apache-2.0-Liste.")
        return self


class LiveSchedule(BaseModel):
    model_config={"extra":"forbid","frozen":True,"strict":True}
    parallel: int = Field(1,ge=1,le=16)
    stagger_ms: int = Field(0,ge=0,le=3000)
    latency_target_ms: int | None = Field(None,ge=50,le=3000)


class CustomDecision(BaseModel):
    """A connection to a decision service. SkyUse never manages its lifecycle."""
    model_config={"extra":"forbid","frozen":True,"hide_input_in_errors":True}
    protocol: Literal["systemone","openai","decide"]
    url: str = Field(max_length=1024)
    model: str = Field(min_length=1,max_length=256,pattern=r"^[A-Za-z0-9._:/@+-]+$")
    token_env: str = Field(default="",pattern=r"^([A-Za-z_][A-Za-z0-9_]{0,126})?$")
    checkpoint: str = Field(default="",max_length=256,pattern=r"^[A-Za-z0-9._:/@+-]*$")
    timeout_s: float = Field(15,gt=0,le=120)
    allow_remote_images: StrictBool = False
    compact_vision: StrictBool = False
    live: LiveSchedule = Field(default_factory=LiveSchedule)

    @property
    def remote(self):
        return urlsplit(self.url).hostname not in ("127.0.0.1","::1","localhost")

    @model_validator(mode="after")
    def check_origin(self):
        u=urlsplit(self.url)
        if (not self.url.isascii() or any(ord(c)<33 or ord(c)>126 for c in self.url)
                or any(c in self.url for c in "\\@%?#") or not u.hostname or u.port==0
                or u.scheme not in ("http","https") or u.username is not None or u.password is not None
                or not re.fullmatch(r"[a-z0-9.-]+|::1",u.hostname)
                or u.path not in ("","/","/v1","/v1/")):
            raise ValueError("Host mit optionalem Port und /v1 ohne Anmeldedaten angeben.")
        if self.compact_vision and (self.protocol != "openai" or self.allow_remote_images
                                    or u.hostname not in ("127.0.0.1", "::1") or u.port is None):
            raise ValueError("Kompakte Bildhinweise benötigen eine lokale Chat-API mit numerischer Adresse und Port.")
        if self.remote and (u.scheme!="https" or not self.allow_remote_images):
            raise ValueError("Externe Bildanalyse erfordert HTTPS und eine ausdrückliche Freigabe.")
        if self.remote and self.live.parallel!=1:
            raise ValueError("Externe Bildanalyse erlaubt eine laufende Anfrage.")
        if self.protocol=="decide":
            if (self.allow_remote_images or self.timeout_s>15 or
                    not re.fullmatch(r"http://(?:127\.0\.0\.1|\[::1\]):[1-9][0-9]{0,4}",self.url)):
                raise ValueError("decide erfordert lokales HTTP mit numerischer Adresse und Port.")
        elif self.checkpoint:
            raise ValueError("Checkpoint nur für das decide-Protokoll angeben.")
        return self


def model_file():
    if "SKYUSE_MODEL_CONFIG" in os.environ:
        return Path(os.environ["SKYUSE_MODEL_CONFIG"]).expanduser()
    return Path(os.environ.get("LOCALAPPDATA",Path.home()/".config"))/"SkyUse"/"model.json"


class Appearance(BaseModel):
    model_config = {"extra":"forbid"}
    glow: Literal["blue", "pink"] = "blue"
    cursor: StrictBool = True
    intensity: float = Field(.82, ge=.25, le=1)
    width_dip: int = Field(18, ge=8, le=36)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SKYDIVE_PIPELINE_", extra="forbid")
    decision: CustomDecision | Endpoint | None = None
    grounding: Endpoint | None = None
    planner: Endpoint | None = None
    discovery: Literal["missing","invalid","expired","off","untrusted","ready"] = "missing"
    min_confidence: float = Field(.65, ge=0, le=1)
    min_margin: float = Field(.15, ge=0, le=1)
    min_visual_confidence: float = Field(.85, ge=0, le=1)
    delta_threshold: float = Field(.08, gt=0, le=1)
    settle_timeout_s: float = Field(3, gt=0, le=30)
    max_steps: int = Field(12, ge=1, le=32)
    decision_mode: Literal["model", "events"] = "model"
    live: LiveSchedule = Field(default_factory=LiveSchedule)
    browser_cdp: str = ""
    browser_url: str = ""
    appearance: Appearance = Field(default_factory=Appearance)

    @model_validator(mode="after")
    def external_service(self):
        if isinstance(self.decision,CustomDecision):
            self.live=self.decision.live
        return self

    @classmethod
    def load(cls, path=None):
        p = Path(path) if path else Path(__file__).resolve().parents[1] / "config.yaml"
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        # Upgrades may still carry old server settings. Never interpret them as a connection.
        if "serving" in data or data.get("manage_live_model"):
            for name in ("decision","grounding","planner","serving"):
                data.pop(name,None)
        data.pop("manage_live_model",None)
        custom=model_file()
        if path is None and (custom.exists() or "SKYUSE_MODEL_CONFIG" in os.environ):
            try:
                data["decision"]=CustomDecision.model_validate(json.loads(custom.read_text(encoding="utf-8-sig")))
            except (OSError,ValueError,TypeError):
                raise ValueError("SkyUse-Modellkonfiguration ungültig. Mit skyuse model prüfen.") from None
        elif path is None and "decision" not in data and data.get("decision_mode","model")=="model":
            from .connection import discover
            data["discovery"],data["decision"]=discover(LiveSchedule.model_validate(data.get("live",{})))
        return cls(**data)
