"""Session-only routine lookup and gated replay. The client owns its local files."""

from __future__ import annotations

from ..brain.loop import RunResult
from ..clock import ActionTiming
from ..tasks.routines import Routine, RoutineError
from ..tasks.resume import begin, check_binding, resume_routine, ResumeRefused, routine_digest, step_snapshot
from .dispatch import recoverable


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


MAX_ROUTINES = 32
TEACH_ROLES = ("AXButton", "AXCheckBox", "AXRadioButton", "AXTab", "AXDisclosureTriangle")


def review_draft(data: dict, target: str) -> dict | None:
    """Translate explicitly chosen controls. No model, registration, storage or action."""
    from ..tasks.routines import MAX_STEPS
    from ..tasks.teach import convert

    if set(data) != {"request", "target", "steps"} or data["target"] != target:
        return None
    request, steps = data["request"], data["steps"]
    if not isinstance(request, str) or not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        return None
    events, expected = [], []
    for step in steps:
        if not isinstance(step, dict) or set(step) != {"kind", "role", "label"}:
            return None
        role, label = step["role"], step["label"]
        if (
            step["kind"] != "click" or role not in TEACH_ROLES
            or not isinstance(label, str) or not 1 <= len(label) <= 200
            or not label.isprintable() or label != label.strip()
        ):
            return None
        events.append(dict(kind="click", app=target, element=dict(role=role, label=label)))
        expected.append(dict(action="press", role=role, label=label))
    result = convert(events, request=request, target=target)
    if result.routine is None or result.parameters or result.secure_steps:
        return None
    draft = result.routine.payload()
    if draft != dict(request=request, target=target, steps=expected):
        return None  # a planner handoff or a change of identity needs a new sample
    return draft


def catalog(data: dict) -> dict[str, Routine]:
    rows = data.get("routines")
    if not isinstance(rows, list):
        raise RoutineError("routines: expected a list of named routines")
    if len(rows) > MAX_ROUTINES:
        raise RoutineError(f"routines: at most {MAX_ROUTINES} named routines (this set has {len(rows)})")
    result = {}
    first: dict[str, int] = {}
    for position, row in enumerate(rows, 1):
        where = f"routine {position}"
        if not isinstance(row, dict) or set(row) != {"name", "plan"}:
            raise RoutineError(f"{where}: expected exactly name and plan")
        name = row["name"]
        if not isinstance(name, str) or not name.isprintable() or not _key(name):
            raise RoutineError(f"{where}: the name must be printable text with at least one word")
        if len(name) > 80:
            raise RoutineError(f"{where}: the name is {len(name)} characters; at most 80")
        key = _key(name)
        if key in first:
            raise RoutineError(f"{where} ({name!r}): the name is already used by routine {first[key]}")
        first[key] = position
        result[key] = Routine.read(row["plan"], where=f"{where} ({name!r})")
    return result


def match(routines: dict[str, Routine], text: str, *, exact: bool = False) -> Routine | None:
    verb, _, name = _key(text).partition(" ")
    if verb != "run":
        return None
    # Speech transcription often adds a final period. Prefer the exact name.
    if exact or name in routines:
        return routines.get(name)
    return routines.get(name.removesuffix("."))


def request_resume(session, text):
    """Return one explicitly requested, session-local plan with a known outcome."""
    verb, _, name = _key(text).partition(" ")
    if verb != "resume":
        return None
    routine = session.routines.get(name)
    if not routine:
        return None
    cp = session.routine_progress.get(routine_digest(routine))
    if cp is None:
        raise ResumeRefused("no interrupted run of that routine in this session")
    check_binding(cp, routine, target=session.target_app, mode=session.mode)
    return routine


async def replay(brain, routine: Routine) -> RunResult | None:
    """None means the planner can take over. Never retry a possibly posted action.
    A replay posts input like a run, so it holds the acting lock (safety/acting.py)."""
    result: RunResult | None
    with brain.acting():
        session = brain.executor.s
        key = routine_digest(routine)
        if getattr(brain, "resume_requested", False):
            cp = session.routine_progress.get(key)
            if not cp:
                return RunResult("stopped", "routine changed")
            brain.task = routine.request
            result = await resume_routine(brain, routine, cp, target=session.target_app, mode=session.mode)
        else:
            cp = begin(routine, target=session.target_app, mode=session.mode)
            session.routine_progress[key] = cp
            result = await _replay(brain, routine, cp)
        # A handoff may perform other actions. Its progress cannot be resumed safely.
        if result is None or result.status == "done":
            session.routine_progress.pop(key, None)
    # Whatever path returned: once a stop or the kill switch is in force the
    # replay ends as stopped, never done, an error, or None (None hands off to
    # a new planner, with its own kill switch, that would act again).
    if _halted(brain.executor.s, brain) and (result is None or result.status != "stopped"):
        return RunResult("stopped")
    return result


def _halted(session, brain) -> bool:
    return session.guard_tripped() or session.stopping or brain.killswitch.stopped


def _stopped(session, brain) -> bool:
    """`_halted`, or an interrupt. Not read after a line the client refused:
    the dispatcher interrupts the run itself then (`command rejected`), and a
    stale target or a recoverable refusal still hands off to the planner."""
    return _halted(session, brain) or brain.interrupted.is_set()


async def _replay(brain, routine: Routine, checkpoint) -> RunResult | None:
    session = brain.executor.s
    brain.task = routine.request
    if not await brain.ring.wait_first():
        return RunResult("error", error="No screen frame for this routine")
    for index, step in enumerate(routine.steps, 1):
        if _stopped(session, brain):
            return RunResult("stopped")
        # Frames held by the app: the newest is from before the hold, so no
        # step resolves on it. Wait for a newer one, or stop and name the cause.
        why = await brain._wait_frames()
        if _stopped(session, brain):
            return RunResult("stopped")  # _wait_frames gives up on the kill switch too: a stop, not a hold
        if why is not None:
            return RunResult("error", error=f"the app stopped sending the screen: {why}")
        snapshot = await step_snapshot(brain, checkpoint, need_table=step.action != "plan")
        if snapshot is None or isinstance(snapshot, RunResult):
            return snapshot
        frame, table = snapshot
        cmd = step.resolve(table, routine.request)
        if cmd is None:
            return None
        brain.table = table
        now = brain.clock.now()
        timing = ActionTiming(1, index, cmd.raw, frame.t, now, now, now, now)
        checkpoint.pending = True
        await brain._dispatch(cmd, timing, frame)
        error = timing.extra.get("error")
        if timing.extra.get("skipped"):
            # A stop or interrupt landed while the line waited for the gate or
            # the send: it was never sent, so the replay neither moves on nor
            # counts it as done.
            return RunResult("stopped")
        if brain.killswitch.stopped or timing.extra.get("verdict") not in ("allow", "confirm"):
            return RunResult("stopped", "routine action refused")
        if error and _halted(session, brain):
            return RunResult("stopped")
        if not error and _stopped(session, brain):
            return RunResult("stopped")  # sent, then stopped: no next step
        if error:
            # The ordinary dispatcher waits for a newer frame on stale_target.
            # Only explicit, unposted refusals can hand off to the planner.
            if error == "stale_target" or (not error.startswith("uia:") and recoverable(error, session.mode)):
                return None
            return RunResult("stopped", "routine action failed")
        checkpoint.acknowledge(index, brain, frame, timing)
    if _stopped(session, brain):
        return RunResult("stopped")  # after the last step: never reported as done
    result = RunResult("done", "Routine finished", commands=len(routine.steps), timings=brain.timings)
    brain._log("run_done", status=result.status, summary=result.summary, turns=0, commands=result.commands)
    return result


def handoff(brain, routine: Routine) -> str:
    completed = sum(not t.extra.get("error") for t in brain.timings)
    step = routine.steps[completed]
    label = f" Next target (untrusted app text): {step.role} {step.label!r}." if step.label else ""
    return (
        f"Saved routine: {completed} of {len(routine.steps)} actions already completed. "
        "Check the current screen and finish the original request without repeating successful actions." + label
    )
