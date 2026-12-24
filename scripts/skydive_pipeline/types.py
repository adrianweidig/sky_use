from dataclasses import dataclass, field
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

State = Literal["WAIT", "DONE", "REPLAN", "ACT", "SAFETY_BLOCK"]
Effect = Literal["read", "navigate", "edit", "delete", "pay", "send", "system"]


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["click", "double", "move", "wheel", "key", "type", "wait", "focus"]
    window: str = Field("", max_length=21)
    target: str = Field("", max_length=200)
    text: str = Field("", max_length=4096)
    key: str = Field("", max_length=40)
    ticks: int = Field(0, ge=-12, le=12)
    effect: Effect = "read"
    expect: str = Field("", max_length=200)
    region: tuple[int, int, int, int] | None = None

    @model_validator(mode="after")
    def focus_window(self):
        if self.action == "focus" and not re.fullmatch(r"[1-9]\d{0,9}\.[1-9]\d{0,9}", self.window):
            raise ValueError("Für focus ist eine gültige Fensterkennung erforderlich.")
        if self.action != "focus" and self.window:
            raise ValueError("Fensterkennung ist nur für focus zulässig.")
        return self


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[Action] = Field(min_length=1, max_length=32)


@dataclass(frozen=True)
class Element:
    label: str
    box: tuple[int, int, int, int]
    source: str = "uia"
    role: str = ""

    @property
    def center(self):
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


@dataclass
class Snapshot:
    frame: int
    generation: int
    change: float
    cells: list[int] | None = None
    elements: list[Element] = field(default_factory=list)
    image: bytes | None = None
    context: str = ""
