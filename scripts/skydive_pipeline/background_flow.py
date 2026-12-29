"""Small, prevalidated local plans. One capture and no model, implicit send or replay."""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
from time import perf_counter

import risk
from . import draft, file_picker
from .embedded_labels import EmbeddedLabels
from .background_actions import (Refused, Request, UIA_ROLES, boundary, perform, projected_box,
                                 result_hits, select, snapshot)

# Never allow a caller to repurpose the Open button as Save, Replace or Submit.
OPEN = {"Open", "Öffnen", "Ouvrir", "Apri", "Abrir", "Openen", "Otwórz",
        "Öppna", "Åpne", "Åbn", "Avaa", "開く", "打开", "開啟", "열기"}
MAX_BYTES = 65536


class MultilineTarget(Request):
    # A UIA Document can also be a read-only page. Use this selection solely
    # for the native draft operation which rechecks a writable ValuePattern.
    @property
    def roles(self):
        return frozenset({"document"})


def require(ok, code="invalid_flow"):
    if not ok:
        raise Refused(code)


def fields(obj, required, optional=()):
    require(type(obj) is dict and set(required) <= obj.keys() <= set(required) | set(optional))


def label(value):
    require(isinstance(value, str) and value.isprintable() and 1 <= len(value) < 200
            and value == value.strip(), "invalid_label")
    return value


def box(value):
    require(type(value) is list and len(value) == 4 and all(type(n) is int and 0 <= n <= 32768 for n in value)
            and min(value[2:]) >= 4, "invalid_box")
    return tuple(value)


def unique(pairs):
    require(len(pairs) == len(dict(pairs)), "duplicate_key")
    return dict(pairs)


def parse(data):
    require(0 < len(data) <= MAX_BYTES, "invalid_size")
    try:
        plan = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    except (UnicodeError, RecursionError, json.JSONDecodeError):
        raise Refused("invalid_flow") from None
    fields(plan, ("steps",), ("recipient", "reader"))
    if "reader" in plan:
        require(type(plan["reader"]) is str and re.fullmatch("[0-9a-f]{24}", plan["reader"]),
                "invalid_reader")
    if "recipient" in plan:
        target = plan["recipient"]
        fields(target, ("label", "box", "role"))
        label(target["label"])
        box(target["box"])
        require(isinstance(target["role"], str) and
                target["role"] in {"button", "text", "link", "item", "row", "tab"})
    steps = plan["steps"]
    require(type(steps) is list and 1 <= len(steps) <= 8)
    for i, step in enumerate(steps):
        require(type(step) is dict)
        op = step.get("action")
        if op == "press":
            fields(step, ("action", "label", "expect"), ("role", "box"))
            request = Request(step["label"], label(step["expect"]), role=step.get("role"),
                              box=box(step["box"]) if "box" in step else None)
            require(request.label != request.expect)
        elif op == "draft":
            fields(step, ("action", "label", "box", "text"), ("role",))
            require(step.get("role", "input") in ("input", "field", "multiline"), "invalid_role")
            require(i == len(steps)-1, "draft_must_be_last")
            try:
                step["text"] = draft.validate(step["label"], box(step["box"]), step["text"])
            except ValueError:
                raise Refused("invalid_draft") from None
            from freefall.safety.gate import SafetyGate
            require(not risk.category(target=step["label"], text=step["text"])
                    and SafetyGate(platform="windows").text_rules(step["text"]) is None,
                    "confirmation_required")
            multi = step.get("role") == "multiline"
            request = (MultilineTarget if multi else Request)(
                step["label"], value="draft", role="document" if multi else "field", box=tuple(step["box"]))
        elif op == "attach":
            fields(step, ("action", "label", "path", "title", "open"), ("box",))
            require("recipient" in plan, "recipient_required")
            require(label(step["open"]) in OPEN and not risk.category(target=label(step["title"])),
                    "unsupported_dialog")
            path = file_picker.validate_path(step["path"])
            require(not any(prev["action"] == "attach" for prev in steps[:i]), "one_file_only")
            require(all(other.get("action") == "draft" for other in steps[i+1:] if type(other) is dict),
                    "attachment_must_precede_draft")
            request = Request(step["label"], expect=path.name, role="button",
                              box=box(step["box"]) if "box" in step else None)
        elif op == "verify_delivery":
            fields(step, ("action", "file", "link", "progress", "message", "region"))
            require("recipient" in plan and len(steps) == 1, "verification_only")
            box(step["region"])
            names = [label(step[k]) for k in ("file", "progress", "message", "link")]
            require(len(set(names[:3])) == 3 and names[3] not in names[1:3])
            require(not any(v in names[0] for v in "/\\:"))
            continue
        else:
            raise Refused("unsupported_step")
        step["request"] = request
    return plan


def recipient(table, binding, frame, bounds):
    if not binding:
        return
    require(not table.truncated, "incomplete_controls")
    hits = result_hits(table, binding["label"])
    require(len(hits) == 1, "recipient_unverified")
    row = hits[0][1]
    require(row["role"] == UIA_ROLES.get(binding["role"], binding["role"])
            and row.get("enabled") is not False, "recipient_changed")
    rect = projected_box(binding["box"], bounds, frame, table)
    require(all(type(row.get(k)) is int and abs(row[k]-v) <= 1 for k, v in zip("xywh", rect)),
            "recipient_changed")


def inside(row, rect):
    if not all(type(row.get(k)) is int for k in "xywh") or min(row["w"], row["h"]) <= 0:
        return False
    return all(rect[i] <= row[a]+1 and row[a]+row[s] <= rect[i]+rect[i+2]+1
               for i, (a, s) in enumerate((("x", "w"), ("y", "h"))))


def delivery_state(table, step, rect):
    require(not table.truncated, "incomplete_controls")
    rows = {}
    for key in ("file", "link", "message", "progress"):
        match = [row for _, row in result_hits(table, step[key]) if inside(row, rect)]
        require(len(match) <= 1, "ambiguous_result")
        rows[key] = match[0] if match else None
    available = rows["link"] and rows["link"]["role"] == "link" and rows["link"].get("enabled") is not False
    if rows["progress"]:
        return "progress" if rows["file"] and not available else "pending"
    if (available and rows["file"] and rows["message"]
            and rows["message"]["role"] in {"text", "row", "cell", "link"}
            and rows["file"]["role"] in {"text", "row", "cell", "link", "button"}):
        return "complete"
    return "pending"


async def watch(client, step, check, context, bounds, timeout, embedded):
    result = dict(attempted=False, effect_verified=False, read_only=True, progress_seen=False)
    seq, stamp = 0, None
    try:
        async with asyncio.timeout(timeout):
            while True:
                seq, table = await snapshot(client, check, after=seq, captured_after=stamp)
                table = embedded.project(table, step)
                context(table)
                rect = projected_box(step["region"], bounds, client.session.ring.newest(), table)
                require(rect[2]*rect[3] < .6*table.width*table.height, "region_too_large")
                state = delivery_state(table, step, rect)
                if state == "progress":
                    result["progress_seen"] = True
                    _, stamp = boundary(client)
                elif state == "complete":
                    if not result["progress_seen"]:
                        return dict(result, state="preexisting_result")
                    result.update(effect_verified=True, link_visible=True, progress_visible=False,
                                  message_verified=True, attachment_verified=True)
                    return dict(result, state="delivery_visible")
    except TimeoutError:
        return dict(result, state="delivery_unconfirmed")


async def fill(client, step, check, context, window, bounds, apply, timeout, embedded):
    from freefall.safety.acting import acting
    import engine

    request = step["request"]
    seq, before = await snapshot(client, check)
    multiline = step.get("role") == "multiline"

    def bind(table):
        table = embedded.project(table, step)
        context(table)
        frame = client.session.ring.newest()
        select(table, request, bounds=bounds, frame=frame)

    bind(before)

    def guard():
        check()
        client._active()
        require(client.session.elements.latest is before, "target_changed")

    result = dict(attempted=False, effect_verified=False)
    args = (engine.dll, window, bounds, request.label, request.box, step["text"])
    def transact(mode):
        return draft.transact(*args, guard, mode=mode, focused=False, multiline=multiline,
                              provider=embedded.provider)

    if not apply:
        transact("preview")
        return dict(result, state="ready")
    require(client.mode == "background" and client.observed, "mode_changed")
    try:
        with acting():
            seq, stamp = boundary(client)
            result.update(transact("write"))
        result.update(attempted=True, input_acknowledged=True, effect_verified=False)
        # Include repaints during the write. A cached heartbeat is insufficient.
        async with asyncio.timeout(timeout):
            seq, after = await snapshot(client, check, after=seq, captured_after=stamp)
            bind(after)
            before = after
            transact("verify")
        return dict(result, state="draft_verified", effect_verified=True, new_frame=True)
    except draft.DraftError as exc:
        result.update(attempted=result["attempted"] or exc.attempted, state=str(exc))
    except TimeoutError:
        result["state"] = "draft_frame_timeout"
    except Refused as exc:
        result["state"] = str(exc)
    except (OSError, RuntimeError, ValueError, AttributeError):
        result["state"] = "draft_unconfirmed"
    return result


async def run_flow(client, plan, check, *, window, bounds, apply, timeout, timings=False):
    """Stop a partial plan at its first uncertain effect. Do not retain labels, paths or drafts."""
    binding = plan.get("recipient")
    embedded = EmbeddedLabels(client, window, bounds, binding)
    steps = plan["steps"]
    result = dict(attempted=False, effect_verified=False, steps=[], mode=client.mode)
    attachment = None

    def context(table):
        if binding:
            recipient(table, binding, client.session.ring.newest(), bounds)
        if attachment:
            require(len(result_hits(table, attachment)) == 1, "attachment_changed")

    try:
        check()
        with contextlib.ExitStack() as stack:
            for step in steps:
                if step["action"] == "attach":
                    stack.enter_context(file_picker.local_file(step["path"]))
            for index, step in enumerate(steps, 1):
                started = perf_counter()
                op = step["action"]
                receipt = dict(step=index, action=op, attempted=False)
                result["steps"].append(receipt)
                check()
                if op == "verify_delivery":
                    item = await watch(client, step, check, context, bounds, timeout, embedded)
                elif op == "draft":
                    item = await fill(client, step, check, context, window, bounds, apply, timeout, embedded)
                else:
                    async def picker():
                        return await file_picker.choose(window, step, check, timeout, receipt,
                                                        lambda: boundary(client))

                    phases = {} if timings else None
                    if op == "attach":
                        require(not file_picker.modal(window), "preexisting_dialog")
                        check.expect_picker = True
                    try:
                        item = await perform(client, step["request"], check, apply=apply, result_timeout=timeout,
                                             bounds=bounds, context=context, timings=phases,
                                             after_ack=picker if op == "attach" else None)
                    finally:
                        if op == "attach":
                            check.expect_picker = False
                    if timings:
                        receipt["timing_ms"] = phases
                    if op == "attach" and item["effect_verified"]:
                        attachment = step["request"].expect
                        receipt["attachment_verified"] = True
                receipt.update(item, elapsed_ms=round((perf_counter()-started)*1000))
                if embedded.provider:
                    receipt["embedded_view"] = True
                result["attempted"] |= item["attempted"]
                if not item["effect_verified"]:
                    result["state"] = item["state"]
                    if result["state"] == "ready":
                        result["previewed_steps"] = 1
                        result["remaining_steps"] = len(steps)-1
                    break
            else:
                result.update(state="verified", effect_verified=True, recipient_verified=bool(binding),
                              attachment_verified=bool(attachment) or bool(receipt.get("attachment_verified")))
    except Refused as exc:
        result["state"] = str(exc)
    except draft.DraftError as exc:
        result["state"] = str(exc)
        result["attempted"] |= exc.attempted
    except (RuntimeError, ValueError, OSError, AttributeError, TimeoutError):
        result["state"] = "flow_interrupted"
    if result["attempted"] and not result["effect_verified"]:
        result["check_effect_before_retry"] = True
    return result
