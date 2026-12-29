"""Verify the stored observations and numeric cells of Appendix K offline."""
from decimal import Decimal, ROUND_HALF_UP
import json
from math import ceil
from pathlib import Path
import re
from statistics import median


ROOT = Path(__file__).resolve().parent
MODEL = "Cloudflare/clef-flash"
ORDER = [1, 0, 2, 1, 2, 0, 1, 2, 1, 0]
STAGES = ("vision_select_ms", "vision_to_input_ms", "vision_to_confirmation_ms")


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"), parse_float=Decimal)


def require(ok, label):
    if not ok:
        raise ValueError(f"Inconsistent evidence for {label}")


def rounded(x):
    return str(Decimal(x).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def main():
    data = read("painted.json")
    apps = read("applications.json")
    modes = read("inputs.json")
    steps = data["steps"]
    require(data["model"] == apps["model"] == MODEL, "model")
    require(data["version"] == apps["version"] == "4.7.3", "version")
    require(data["accessibility_targets"] == data["wrong"] == data["double"] == 0, "fixture")
    require(len(steps) == data["clicks"] == len(ORDER), "click count")
    for s, hit in zip(steps, ORDER, strict=True):
        require((s["via"], s["model_input"], s["model"], s["source"]) ==
                ("clef_pixels", "image", MODEL, "pixels"), "pixel route")
        require(s["applied"] and s["matched"] and s["hit"] == hit and s["candidates"] == 3
                and s["point"] == [132 + hit*168, 105], "recorded hit")
        require(s["vision_frame"] <= s["checked_frame"] <= s["input_frame"] < s["effect_frame"]
                and s["effect"] == "pixels_changed" and s["effect_fraction"] >= Decimal(".03"), "effect")
    for s in steps + apps["steps"]:
        selected, sent, confirmed = (s[k] for k in STAGES)
        require(0 < selected <= sent < confirmed and sent <= 450, "stage timing")
    expected = []
    for field in ("decision_ms", *STAGES, "request_ms"):
        a = sorted(s[field] for s in steps)
        values = [rounded(x) for x in (a[0], median(a), a[ceil(.95 * len(a)) - 1])]
        expected.append(values)
        print("K1", field, *values)
    require([(r["app"], r["window_state"]) for r in apps["steps"]] ==
            [(name, state) for name in ("Discord", "Outlook Classic")
             for state in ("restored", "maximized")], "window transitions")
    withheld = apps["withheld_before_click"]
    require([s["reason"] for s in withheld] == ["clipped_region", "stale_evidence"]
            and all(s["app"] == "Discord" for s in withheld), "withheld requests")
    for row in apps["steps"]:
        values = [rounded(row[k]) for k in STAGES]
        expected.append(values)
        print("K2", row["app"], row["window_state"], *values)
    require([s["mode"] for s in modes] ==
            ["fresh", "rolling", "changed", "pair", "ten", "overlap"], "strategies")
    for s in modes:
        require(s["correct"] + s["wrong"] + s["expired"] + s["abstained"] == s["frames"] == 10
                and s["wrong"] == s["abstained"] == 0
                and s["expired"] == (10 if s["mode"] == "ten" else 0), "strategy totals")
        values = [f'{s["correct"]}/10', rounded(s["decision"]["median_ms"]),
                  rounded(s["decision"]["p95_ms"]), str(s["python_peak_KiB"])]
        expected.append(values)
        print("K3", s["mode"], *values)
    flow = read("window-flow.json")
    clicks = flow["steps"]
    require(flow["model"] == MODEL and len(clicks) == flow["clicks"] == 3
            and flow["wrong"] == flow["double"] == flow["accessibility_targets"] == 0,
            "window trial")
    require([e["hit"] for e in flow["events"]] == ["Menü", "Ansicht", "Dunkel"]
            and all(e["matched"] for e in flow["events"]), "independent window receipts")
    require(flow["model_calls"] == clicks[0]["model_calls"]
            + sum(a["effect_model_calls"] for a in clicks) == 4, "shared choices")
    for i, s in enumerate(clicks):
        require(s["applied"] and s["via"] == "clef_window" and s["model"] == MODEL
                and s["source"] == "window_pixels" and s["vision_to_input_ms"] <= 450
                and s["vision_frame"] <= s["checked_frame"] <= s["input_frame"] < s["effect_frame"]
                and s["effect"] == ("next_target" if i < 2 else "expected_visual"), "K4 input")
        require(s["reused_confirmation"] == (i > 0), "K4 reuse flag")
        if i:
            require(clicks[i-1]["effect_frame"] == s["vision_frame"]
                    and clicks[i-1]["effect_decision_ms"] == s["decision_ms"], "K4 reuse")
        values = [str(s["window_items"]), str(s["candidates"]),
                  *[rounded(s[k]) for k in ("decision_ms", *STAGES[:2])]]
        expected.append(values)
        print("K4", flow["events"][i]["hit"], *values)
    dense = read("window-dense.json")
    require(len(dense) == 5 and dense[0]["ms"] > 450 and dense[0]["stopped"] == "expired"
            and dense[3]["stopped"] == "Widersprüchliche Bildziele im Fenster."
            and all(r["hit"] == r["index"] and r["ms"] <= 450 and r["sheets"] == 2
                    for r in dense if not r["stopped"])
            and sum(r["hit"] is not None for r in dense) == 3, "dense pilot")
    duration = (flow["request_ms"]/1000).quantize(Decimal(".001"), rounding=ROUND_HALF_UP)
    print("Three clicks and end check in", duration, "seconds")
    tex = (ROOT.parent / "pixels.tex").read_text(encoding="utf-8")
    require(f"{duration} seconds" in tex and
            f'{rounded(clicks[-1]["effect_decision_ms"])}~ms' in tex, "window timing")
    rows = []
    for line in tex.splitlines():
        if "&" in line:
            cells = re.findall(r"(?<=&)\s*(?:\\textbf\{)?(\d+(?:[./]\d+)?)", line)
            if cells:
                rows.append(cells)
    require(rows == expected, "tables K1 to K4")
    print("Verified K1 to K4 and the five dense selections.")


if __name__ == "__main__":
    main()
