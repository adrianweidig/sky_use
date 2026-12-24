"""Opt-in local motion decisions for a trusted in-process text classifier.

No raw pixels, application identifiers, model text commands or OCR text enter
the callback. The closed-loop controller still requires a visual tracker and
independent stop and goal checks. Never install a callback from MCP arguments.
"""
from dataclasses import dataclass
import math
from typing import Callable

from .control_context import AXIS_WORDS


@dataclass(frozen=True)
class MotionAdvisor:
    model: str
    decide: Callable

    def choose(self, task, options, facts):
        axis = facts["axis"]
        if axis not in AXIS_WORDS:
            raise ValueError("Unbekannte Bewegungsachse.")
        visible = facts.get("marker_visible") is True
        target = visible and facts.get("motion_target") is True
        location = facts.get("relative_to_marker")
        if target and location not in (*AXIS_WORDS[axis],"ALIGNED"):
            raise ValueError("Unvollständige Zielbeobachtung.")
        state = ("The control marker is hidden." if not visible else
                 "The marker is visible but no moving target is detected." if not target else
                 "Marker and moving target are visible. Relative direction: "+location+".")
        if facts.get("overlap_risk") is True and visible:
            state += " Predicted overlap."
        context = f"Task: {task.goal}\nObserved motion ({axis}): {state}"
        question = ("Which option is permitted by the visible evidence? Choose a control only when "
                    "the marker and a target are both visible. Do not predict a future observation.")
        names = [*options,"WAIT","STOP"]
        labels = [*options.values(),"Wait for the marker or a target.",
                  "Stop for a confirmed end, dialog or unsafe view."]
        result = self.decide(context,question,labels)
        idx, weights = result.get("choice_index"),result.get("probabilities")
        if (result.get("model") != self.model or type(idx) is not int or not 0<=idx<len(names)
                or len(set(labels))!=len(names) or labels[idx]!=result.get("choice")
                or not isinstance(weights,list) or len(weights)!=len(names)
                or any(type(p) not in (int,float) or not 0<=p<=1 for p in weights)
                or not math.isclose(sum(weights),1.,abs_tol=.001) or weights[idx]!=max(weights)):
            raise ValueError("Ungültige lokale Auswahl.")
        return dict(choice=names[idx], probabilities=dict(zip(names,weights)), confidence=weights[idx],
                    _gate="OPEN" if target else "WAIT")
