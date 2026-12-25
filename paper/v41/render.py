"""Lay out the research note. Requires reportlab. See README for the offline checks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import textwrap

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reproduce import results  # noqa: E402

data = results()
if data != json.loads((HERE / "summary.json").read_bytes()):
    raise SystemExit("Check the measured data before generating the paper.")
os.environ.setdefault("SOURCE_DATE_EPOCH", "1798200000")
for name, path in [("Vera", "Vera.ttf"), ("VeraBold", "VeraBd.ttf")]:
    pdfmetrics.registerFont(TTFont(name, str(Path(reportlab.__file__).parent / "fonts" / path)))
pdfmetrics.registerFontFamily("Vera", normal="Vera", bold="VeraBold")

W, H, L = 612, 792, 49
BODY = W - 2*L
INK, GREY = "#12273F", "#465F76"
BLUE, PINK, TEAL = "#105D9D", "#A3195D", "#056F68"
LIGHT, PALE = "#CEDCE7", "#EDF4F8"
REPO = "https://github.com/adrianweidig/sky_use"
ART = REPO + "/tree/v4.1.0/paper/v41"
URL = "https://adrianweidig.github.io/sky_use/"
c = Canvas(str(HERE / "concurrency.pdf"), pagesize=(W, H), pageCompression=1)
c.setTitle("When parallel requests help - SkyUse systems study 4.1")
c.setSubject("A balanced local choice experiment and a separate Live trace")
c.setAuthor("SkyUse project")
c.setCreator("SkyUse study tools")
hexcol = colors.HexColor
r = data["trials"]
ratio = data["throughput_ratio"]
live = data["live"]


def text(x, y, value, size=9, color=INK, bold=False, align="L", maxw=None, href=None):
    face = "VeraBold" if bold else "Vera"
    value = str(value)
    width = pdfmetrics.stringWidth(value, face, size)
    if maxw is not None and width > maxw + 0.1:
        raise ValueError(f"Too long {width:.1f} > {maxw:.1f}: {value}")
    x -= width if align == "R" else width/2 if align == "C" else 0
    if not (0 <= x and x+width <= W+0.01 and 12 <= y <= H-12):
        raise ValueError(f"Out of page {value}")
    c.setFillColor(hexcol(color))
    c.setFont(face, size)
    c.drawString(x, H-y, value)
    if href:
        c.linkURL(href, (x, H-y-2, x+width, H-y+size+1), relative=0, thickness=0)


def para(y, content, bottom, size=10.05, leading=14.9, color=INK, x=L, width=BODY):
    p = Paragraph(textwrap.dedent(content).replace("\n", " ").strip(), ParagraphStyle(
        "text", fontName="Vera", fontSize=size, leading=leading, textColor=hexcol(color),
        alignment=TA_LEFT, splitLongWords=False))
    _, height = p.wrap(width, 1200)
    if y+height > bottom + 0.01:
        raise ValueError(f"Text ending at {y+height:.1f} below {bottom}: {content.strip()[:55]}")
    p.drawOn(c, x, H-y-height)


def line(x1, y1, x2, y2, color=LIGHT, weight=0.65):
    c.setLineWidth(weight)
    c.setStrokeColor(hexcol(color))
    c.line(x1, H-y1, x2, H-y2)


def dot(x, y, color, size=2.7):
    c.setFillColor(hexcol(color))
    c.circle(x, H-y, size, fill=1, stroke=0)


def page(number, section, label):
    c.bookmarkPage(str(number))
    c.addOutlineEntry(label, str(number), level=0, closed=False)
    text(L, 34, "SKYUSE", 11.5, PINK, True, href=URL)
    text(L+64, 34, "SYSTEMS STUDY    /    4.1", 8.6, INK, True)
    text(W-L, 34, "25 DECEMBER 2026     /     RESEARCH NOTE", 8.1, GREY, True, "R")
    line(L, 45, W-L, 45, INK, 0.85)
    text(L, 73, f"{number:02d}    /    {section}", 8.9, PINK, True)
    text(L, 107, label, 19.7, INK, True, maxw=BODY)
    line(L, 743, W-L, 743)
    text(L, 761, "SkyUse   /   Methods and data", 8.3, BLUE, True, href=ART)
    text(W-L, 761, f"Technical preprint      /      {number} of 4", 8.3, GREY, False, "R")


def sub(y, value):
    text(L, y, value, 12.3, BLUE, True, maxw=BODY)


def table(y, headings, widths, values, height=21.5, fs=9.0, highlight=None):
    assert abs(sum(widths) - BODY) < 0.01
    line(L, y, W-L, y, INK, 0.85)
    for i, row in enumerate([headings] + values):
        if i and i == highlight:
            c.setFillColor(hexcol(PALE))
            c.rect(L, H-y-height, BODY, height, fill=1, stroke=0)
        x = L
        for j, (item, width) in enumerate(zip(row, widths)):
            text(x+6 if not j else x+width-6, y+height/2+fs*0.35, item, fs if i else fs-0.65,
                 (INK if i != highlight else BLUE) if i else GREY, not i or (i == highlight and j == 0),
                 "L" if j == 0 else "R", width-10)
            x += width
        y += height
        line(L, y, W-L, y, INK if i in (0, len(values)) else LIGHT)


def panel(x, w, top, bottom, title, labels, ymax, points, comparison=False):
    """Horizontal coordinates are categorical. Mark individual block rates or p50/p95."""
    text(x, top, title, 9.5, INK, True, maxw=w)
    left = x + 34
    step = (w-49) / 4
    top += 17
    def vert(v):
        return bottom - v/ymax*(bottom-top)
    for v in labels:
        y = vert(v)
        text(left-7, y+2.6, str(v), 7.3, GREY, False, "R")
        line(left-2, y, x+w, y, LIGHT, 0.6)
    for i, trial in enumerate(r):
        center = left+step*i
        items, central = points(trial)
        if not comparison:
            offsets = [-5, 0, 5, -2.5, 2.5, -5, 5, -2.5, 2.5, 0]
            for a, v in enumerate(items):
                dot(center+offsets[a], vert(v), "#88B3D8", 1.8)
        else:
            line(center, vert(central), center, vert(items[0]), PINK, 1)
            dot(center, vert(items[0]), PINK, 2.65)
        dot(center, vert(central), BLUE, 3.5)
        text(center, bottom+15, trial["width"], 8.5, GREY, True, "C")
    text(x+w/2, bottom+32, "Simultaneous requests", 8, GREY, False, "C")


def front():
    page(1, "FINDING", "When parallel requests help")
    para(123, """
        <b>One local model answered more requests per second when given independent work in parallel.</b>
        Median request duration also rose. We measured both effects on synthetic choices
        for SkyUse, a desktop agent. The distinction matters when a controller must decide between waiting
        for one answer and preparing several alternatives for the same screen.
    """, 203, size=10.65, leading=15.45)
    sub(222, "The cost of more answers per second")
    panel(L, 245, 249, 399, "A     Throughput, answers / s", [0, 5, 10, 15, 20], 20,
          lambda t: (data["block_rates"][str(t["width"])], t["answered_per_s"]))
    panel(L+267, 247, 249, 399, "B     Request duration, ms", [0, 325, 650, 975, 1300], 1300,
          lambda t: ([t["p95_ms"]], t["p50_ms"]), True)
    para(446, """
        <b>Figure 1.</b> A shows ten block rates in light blue and the pooled rate in dark blue.
        B shows the median in blue and the 95th percentile in pink. Each column includes 160 requests.
        The panels use independent scales. Request counts are ordered categories.
    """, 504, size=8.65, leading=12.1, color=GREY)
    sub(524, "Two objectives for the controller")
    para(537, f"""
        <b>One pending choice.</b> At width one, the median request took {r[0]['p50_ms']:.0f} ms.
        Width eight raised that time to {r[3]['p50_ms']:.0f} ms. A UI action that depends on a single decision
        would have waited longer in this experiment. Even the median time to the first result of eight was
        {r[3]['first_ms']:.0f} ms.
    """, 606)
    para(614, f"""
        <b>Independent choices.</b> Width eight delivered {r[3]['answered_per_s']:.2f} answers per second,
        {ratio['8/1']['ratio']:.2f} times the sequential rate. Width sixteen had more variable results. These
        observations support batching independent work on this host. They give no evidence that precomputing
        several actions on one screen improves the time to finish a task.
    """, 693)
    para(700, """
        <b>Scope.</b> One warm text-choice service on one Windows ARM64 host, with concurrent inference load.
        The input experiment on page 3 uses a separate Linux test fixture.
    """, 736, size=8.8, leading=12.8, color=GREY)
    c.showPage()


def design():
    page(2, "METHOD", "A balanced test of one choice service")
    para(124, """
        The service identified itself as NVIDIA Nemotron 3.5 Decision 8B NVFP4. The client verified its
        model and checkpoint. The host used an NVIDIA RTX Spark N1X, a 20-core ARM64 CPU and a 6,144-core GPU,
        Windows build 28000 and driver 32.0.16.2147. A concurrent Mistral 5 Nano workload shared the host.
        There was no quieter baseline in this run.
    """, 203, leading=14.45)
    sub(222, "Protocol")
    para(234, """
        We excluded three warm-up calls. Each of ten blocks used the same 16 text situations with five
        alternatives each, in a newly shuffled order shared by all five conditions. A Williams design [1]
        placed each width twice in each position and each ordered transition twice within blocks. A thread
        barrier released groups of 1, 2, 4, 8 or 16 requests. The client waited for every answer in a group
        before sending the next. Internal server batch sizes were unobserved.
    """, 323, leading=14.15)
    table(332, ["Width", "Replies / s", "Median ms", "P95 ms", "First ms", "Last ms"],
          [66, 94, 92, 83, 87, 92],
          [[str(q["width"]), f"{q['answered_per_s']:.3f}"] +
           [f"{q[k]:,.1f}" for k in ("p50_ms", "p95_ms", "first_ms", "drain_ms")] for q in r],
          height=19, highlight=4)
    para(454, """
        <b>Table 1.</b> Client monotonic clock. Request times start immediately after each barrier.
        P95 is the nearest-rank 95th percentile. First and Last are medians across groups from the first
        request start to the first and last response. Throughput divides 160 replies by the sum of ten
        elapsed times for that width. The pooled rate weights slower blocks by their duration.
    """, 511, size=8.65, leading=11.85, color=GREY)
    sub(531, "Sensitivity to slow blocks")
    eight, sixteen = ratio["8/1"], ratio["16/8"]
    para(544, f"""
        For each ratio, we jointly resampled the ten complete blocks 20,000 times with replacement
        (seed 410). The central 95% of bootstrap rate ratios [2] for eight versus one ranged from
        {eight['interval'][0]:.2f} to {eight['interval'][1]:.2f}. Omitting each block in turn gave
        {eight['omit_one'][0]:.2f} to {eight['omit_one'][1]:.2f}. These are descriptive checks. Repeated tasks,
        shared caches, the small sample and time-varying load limit generalization.
    """, 626, leading=14.25)
    para(634, f"""
        Sixteen beat eight in {sixteen['wins']} of ten blocks. Two slow blocks outweighed those small wins.
        The pooled 16-to-8 ratio was {sixteen['ratio']:.3f} and its bootstrap range included one
        ({sixteen['interval'][0]:.2f} to {sixteen['interval'][1]:.2f}). The 800 responses matched all expected
        choices. There were only 16 distinct situations and no inference about unseen-task accuracy is justified.
    """, 729, leading=14.25)
    c.showPage()


def layers():
    page(3, "MEASUREMENT BOUNDARIES", "From a request to a visible change")
    para(124, """
        A model produces a candidate. Application focus, input delivery and observation of the effect are
        separate events. The following trace and the historical comparison time different parts of that
        chain. Adding their medians to Table 1 would mix independent experiments.
    """, 189)
    sub(207, "Live on an isolated Linux ARM64 display")
    para(219, """
        One continuous session used a GTK note editor, X11, a 540 x 332 pixel region, direct commands
        and local OCR. No model or microphone was involved. The worker sampled 63 frames in 19.96 seconds.
        The fixture observed ten characters and exactly one save. A later request located the word
        <b>Saved</b>. The video runs at normal speed and includes the operator's reading time.
    """, 293, leading=14.15)
    table(304, ["Origin", "Observed end", "ms"], [176, 274, 64],
          [["Worker start", "First label match", live["initial_ms"]],
           ["Send title", "All ten characters in the field", live["typed_ms"]],
           ["Send click", "Save event received by the editor", live["saved_ms"]],
           ["Send readback", "OCR locates the saved label", live["readback_ms"]],
           ["Escape key down", "Overlay disappears", live["hide_ms"]],
           ["Escape key down", "Studio is idle and consent cleared", live["idle_ms"]]], height=19.25, highlight=3)
    para(448, """
        <b>Table 2.</b> One observation per endpoint. The button press contributes 64 ms and polling can add
        delay. The two Escape values share an origin. The operator explicitly queried the result. The session
        had no automatic success condition. A UI disappearance time cannot establish an input-stop deadline.
    """, 500, size=8.65, leading=12.0, color=GREY)
    sub(519, "Historical Windows control experiment")
    para(532, """
        The 24 December study [4] used one native panel. Both clients completed both sequences of seven
        button presses and one text entry with matching receipts. Order was CU, SK, SK, CU. CU used the
        accessibility index. SK selected by a unique UI Automation name. Each action had an explicit readback.
    """, 600, leading=14.0)
    old = data["historical"]
    table(605, ["Windows client", "Pairs", "Action ms", "Read ms", "Pair ms"],
          [206, 56, 84, 83, 85],
          [[name, old[k]["pairs"]] + [f"{old[k][field]:.2f}" for field in ("dispatch", "read", "combined")]
           for k, name in (("cu", "Computer Use 26.1218.51550"), ("sk", "SkyUse MCP 3.2.0"))], height=20)
    para(676, """
        <b>Table 3.</b> Medians. Pair times are medians of the per-event sums. Setup, planning and model
        calls are excluded. Load overlapped the first block. The experiment predates SkyUse 4.1.
        An updated comparison needs fresh measurements on both clients under matched conditions.
    """, 728, size=8.65, leading=12.1, color=GREY)
    c.showPage()


def implications():
    page(4, "INTERPRETATION", "Choosing a safe amount of parallel work")
    sub(137, "Keep dependent actions in sequence")
    para(150, """
        For an immediate action, ask the smallest question that can resolve it. A desktop controller can
        overlap independent checks, for example which window matches a request and whether a second
        candidate is blocked. Inference engines such as vLLM can use concurrent work to improve serving
        throughput [3]. The timing data do not identify a particular scheduler or memory mechanism.
    """, 228, leading=14.45)
    para(232, """
        Treat a prediction about the next screen as a draft. At dispatch, check the window identity and
        focus, action scope, current frame and revocation state again. Discard a proposal after a screen
        transition or manual stop. A successful input acknowledgement tells the controller to look for an
        effect. Repeating a click simply because an acknowledgement was lost can duplicate the action.
    """, 312, leading=14.45)
    sub(331, "What a stronger evaluation would require")
    para(344, """
        Pre-register a primary outcome such as time to a verified result under a ceiling on false actions.
        Use held-out tasks, multiple hosts and independent load periods. Include blocked targets, display
        changes, stalls and user takeovers. Separate queue delay, first visible answer, dispatch, frame age
        and UI acknowledgement. Report failed and cancelled trials beside successful ones. For a direct
        comparison, keep the same target, permissions, stop rules and success oracle for both clients.
    """, 437, leading=14.2)
    sub(457, "Artifacts and limits")
    para(470, """
        The linked artifact contains the prompts, answer keys, group order, client timestamps, analysis
        code, event offsets and source hashes. The local service adapter can differ between machines.
        The public runner accepts a configured local text-choice endpoint or an injected chooser. No
        proprietary model weights, user content or credential files are required to check the arithmetic.
    """, 547, leading=14.0)
    text(L, 562, "Data and code", 9.25, BLUE, True, href=ART)
    text(L+118, 562, "Live recording", 9.25, BLUE, True, href=URL+"?video=live")
    text(L+238, 562, "Compatibility register", 9.25, BLUE, True, href=URL+"freefall.html")
    sub(594, "References")
    refs = [
        ("[1]  E. J. Williams (1949). Experimental designs balanced for the estimation of residual",
         "effects of treatments. Australian Journal of Scientific Research, 2, 149-168.",
         "https://doi.org/10.1071/CH9490149"),
        ("[2]  B. Efron (1979). Bootstrap methods. Another look at the jackknife.",
         "The Annals of Statistics, 7(1), 1-26. DOI 10.1214/aos/1176344552.",
         "https://doi.org/10.1214/aos/1176344552"),
        ("[3]  W. Kwon et al. (2023). Efficient memory management for large language model serving",
         "with PagedAttention. Proceedings of SOSP. arXiv 2309.06180.",
         "https://arxiv.org/abs/2309.06180"),
        ("[4]  SkyUse project (2026). Freshness and control in a Windows desktop agent.",
         "Section 2, paired desktop experiment. Technical report and data, version 3.2.",
         REPO+"/blob/v4.1.0/paper/main.pdf"),
    ]
    for i, (a, b, address) in enumerate(refs):
        text(L, 616+31*i, a, 8.6, INK, maxw=BODY)
        text(L+19, 627.5+31*i, b, 8.55, BLUE, href=address, maxw=BODY-19)
    c.showPage()


if __name__ == "__main__":
    front()
    design()
    layers()
    implications()
    c.save()
