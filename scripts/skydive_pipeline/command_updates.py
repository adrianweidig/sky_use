"""A small, strictly local assembly profile for Skydive-style update records."""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from .annotations import ANNOTATIONS, identifier, require
from .task_workspace import TASKS

POINTER = frozenset(("move","click","drag","scroll"))
KEYBOARD = frozenset(("press","hold","hotkey","text"))
PASSIVE = frozenset(("sleep","wait","inspect","release","stop","hangup","confirm","cancelConfirmation"))
KINDS = POINTER | KEYBOARD | TASKS | PASSIVE | ANNOTATIONS
_BASE = {"op","command_id","input_video_capture_ntp_ms"}


def copy_value(value):
    """Bound data before processing. Reject objects with user-defined methods."""
    budget = 65536

    def plain(v, depth):
        nonlocal budget
        budget -= 1
        require(depth <= 8 and budget >= 0,"oversize_update")
        if type(v) is str:
            require(len(v) <= 8192,"oversize_string")
            budget -= len(v.encode("utf-8"))
            require(budget >= 0,"oversize_update")
            return v
        if type(v) is int:
            require(-(2**63) <= v < 2**63)
            return v
        if type(v) is float:
            require(math.isfinite(v))
            return v
        if type(v) is dict:
            require(len(v)<=40 and all(type(k) is str and len(k)<=64 for k in v))
            return {k:plain(item,depth+1) for k,item in v.items()}
        if type(v) is list:
            require(len(v)<=2048,"oversize_list")
            return [plain(item,depth+1) for item in v]
        raise ValueError("unexpected_value")
    return plain(value,0)


@dataclass(frozen=True)
class Completed:
    uid: str
    stamp: int
    command: dict = field(repr=False)


class Updates:
    """One bounded sequence at a time. Never execute a partial update."""

    def __init__(self):
        self.used=set()
        self.reset()

    def reset(self):
        self.uid=None
        self.stamp=None
        self.count=0
        self.partial=None

    def push(self, record, expected):
        try:
            item=copy_value(record)
            require(type(item) is dict and _BASE<=item.keys(),"missing_update_header")
            uid=identifier(item["command_id"])
            stamp=item["input_video_capture_ntp_ms"]
            require(type(stamp) is int and stamp>0 and stamp==expected,"stale_capture")
            op=item["op"]
            require(type(op) is str and op in ("begin","delta","ready","cancelled"),"unknown_operation")
            if self.uid is None:
                require(op in ("ready","begin","cancelled") and uid not in self.used,"replayed_or_incomplete")
                require(len(self.used)<4096,"command_capacity")
                self.used.add(uid)
                self.uid,self.stamp=uid,stamp
            else:
                require(uid==self.uid and stamp==self.stamp and op!="begin","interleaved_update")
            self.count+=1
            require(self.count<=64,"too_many_updates")
            if op=="cancelled":
                require(item.keys()==_BASE)
                self.reset()
                return None
            if op=="delta":
                require(self.partial is not None and item.keys() in (_BASE|{"append"},_BASE|{"points"}),
                        "invalid_delta")
                if "append" in item:
                    addition=item["append"]
                    require(self.partial["type"] in ("text","label","platter") and
                            type(addition) is str and addition and type(self.partial.get("text")) is str
                            and len(self.partial["text"])+len(addition)<=4096,"invalid_append")
                    self.partial["text"]+=addition
                else:
                    added=item["points"]
                    require(self.partial["type"] in ("ink","polyline","drag") and type(added) is list
                            and added and type(self.partial.get("points")) is list
                            and len(self.partial["points"])+len(added)<=2048,"invalid_points")
                    self.partial["points"].extend(added)
                return None
            require(item.keys() in (_BASE,_BASE|{"command"}),"unexpected_fields")
            if "command" in item:
                require(self.partial is None,"conflicting_snapshot")
                cmd=item["command"]
                require(type(cmd) is dict and type(cmd.get("type")) is str and cmd["type"] in KINDS,
                        "unknown_command")
                self.partial=cmd
            if op=="begin":
                return None
            require(self.partial is not None,"missing_command")
            result=Completed(uid,stamp,copy_value(self.partial))
            self.reset()
            return result
        except BaseException:
            self.reset()
            raise
