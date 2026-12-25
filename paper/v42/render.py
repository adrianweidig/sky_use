"""Build the English speech supplement offline from the published JSON files."""
from __future__ import annotations

import json
from math import ceil
import os
from pathlib import Path
from statistics import median

import reportlab
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

HERE = Path(__file__).resolve().parent
REPO = "https://github.com/adrianweidig/sky_use"
ART = REPO + "/blob/9c8496d90b292d5d3c60a2d87beedef73372b112/paper/v42/"
W, H, L = 612, 792, 48
R = W - L
INK, DIM, RULE = "#13253E", "#465F76", "#CEDCE7"
BLUE, PINK, GREEN = "#125F9B", "#A3195D", "#006C66"


def load(name):
    return json.loads((HERE / (name + ".json")).read_bytes())


def metrics():
    # Keep intervals separate. Each synthetic estimate is computed per trial.
    rows = [(r["word"], t) for r in load("keyword-results")["runs"] for t in r["trials"]]
    hits = [t for _, t in rows if t["kind"] == "positive" and t["hit"]]
    assert len(rows) == 414 and len(hits) == 90
    assert all(t["hit"] == (t["kind"] == "positive") for _, t in rows)
    times = sorted(t["response_ms"] for t in hits)
    for t in hits:
        s = sum(t[k] for k in ("gap_ms", "match_ms", "output_ms", "pcm_lead_ms"))
        assert abs(s - t["response_ms"]) < .005
    shared = load("shared-turn")
    assert shared["frames"] == shared["applied"] == 0 and shared["turns"] == 1
    assert shared["events"]["load_4"] > shared["events"]["played_3"]
    a = load("spoken-results")
    assert a["personal_detector_source"] == "506aa6afebabb7d779b39567b675ec1b1f95a619"
    assert all(sum(p["matches"].values()) == 0 for p in a["cross_voice"]["profiles"])
    n = a["cross_voice"]["clips"]["jarvis"]
    assert n == 384 and sum(a["cross_voice"]["clips"].values()) - n == 1580
    for item in ("gigaspeech_keywords", "english_hey_jarvis", "gigaspeech_early"):
        obj = a[item]
        assert obj["clips"] == a["cross_voice"]["clips"]
        assert sum(obj["matches"].values()) == obj["matches"]["jarvis"]
    german = a["german_control"]
    assert german["clips"] == 862 and german["seconds"] == 11349.3
    assert all(p["triggers"] == 0 and p["recognized"] == p["controls"] == 18
               for p in german["profiles"])
    assert a["gigaspeech_german"]["triggers"] == a["gigaspeech_early_german"]["triggers"] == 0
    outputs = load("output-results")["rows"]
    device = [[row for row in outputs if row["standby"] == mode] for mode in (False, True)]
    assert [len(g) for g in device] == [6, 6]
    digits = load("digit-results")
    hard = []
    for phrase in ("Jarvis", "Hey Jarvis"):
        probes = [p for r in load("name-results")["stress"] if r["target"] == phrase
                  for p in r["conditions"]]
        counts = []
        for wanted in (True, False):
            sub = [p for p in probes if (p["prompt"].rstrip(".") == phrase) == wanted]
            counts.append((sum(x["activations"] for x in sub), sum(x["queries"] for x in sub)))
        hard.append((phrase, *counts))
    assert hard == [("Jarvis", (25, 28), (13, 700)), ("Hey Jarvis", (24, 28), (0, 700))]
    return times, device, shared, a, digits, hard


class Paper:
    def __init__(self):
        os.environ.setdefault("SOURCE_DATE_EPOCH", "1798232400")
        fonts = Path(reportlab.__file__).parent / "fonts"
        for name, file in (("Vera", "Vera.ttf"), ("VeraBold", "VeraBd.ttf")):
            pdfmetrics.registerFont(TTFont(name, str(fonts / file)))
        pdfmetrics.registerFontFamily("Vera", normal="Vera", bold="VeraBold")
        self.c = Canvas(str(HERE / "wake-words.pdf"), pagesize=(W, H),
                        invariant=1, pageCompression=1)
        self.c.setTitle("How fast is a voice trigger?")
        self.c.setSubject("Audio decisions before speech recognition. SkyUse study 4.2")
        self.c.setAuthor("SkyUse project")
        self.c.setCreator("SkyUse study tools")

    def text(self, x, y, s, size=9, color=INK, bold=False, right=False, width=R-L, href=""):
        face = "VeraBold" if bold else "Vera"
        w = pdfmetrics.stringWidth(s, face, size)
        x -= w if right else 0
        if w > width or x < L - .1 or x + w > R + .1 or not 19 <= y <= H - 19:
            raise ValueError(f"{s!r} ({w:.1f} pt at {x:.1f}, {y:.1f})")
        c = self.c
        c.setFillColor(HexColor(color))
        c.setFont(face, size)
        c.drawString(x, H - y, s)
        if href:
            c.linkURL(href, (x, H-y-2, x+w, H-y+size), thickness=0)

    def para(self, y, end, s, size=10, leading=14.5, color=INK):
        p = Paragraph(s, ParagraphStyle("main", fontName="Vera", fontSize=size,
                      leading=leading, textColor=HexColor(color), splitLongWords=False))
        _, h = p.wrap(R-L, 800)
        if y+h > end + .1:
            raise ValueError(f"{y+h} > {end} at {s[:32]}")
        p.drawOn(self.c, L, H-y-h)

    def line(self, x, y, end_x, end_y, color=RULE, weight=.65):
        self.c.setStrokeColor(HexColor(color))
        self.c.setLineWidth(weight)
        self.c.line(x, H-y, end_x, H-end_y)

    def head(self, i, name, title):
        self.c.bookmarkPage(str(i))
        self.c.addOutlineEntry(title, str(i))
        self.text(L, 41, "SKYUSE     /     RESEARCH NOTE     4.2", 8.6, PINK, True, href=REPO)
        self.text(R, 41, name.upper(), 8.6, DIM, True, True)
        self.line(L, 54, R, 54)
        self.text(L, 92, title, 22, INK, True)
        self.line(L, 739, R, 739)
        self.text(L, 758, "github.com/adrianweidig/sky_use      /      25 December 2026      /      Windows ARM64",
                  8.35, DIM, href=REPO + "/tree/main/paper/v42")
        self.text(R, 758, f"0{i}    /    04", 8.5, BLUE, True, True)

    def heading(self, y, s):
        self.text(L, y, s, 12.7, BLUE, True)

    def table(self, y, widths, labels, rows, step=25):
        assert sum(widths) == R-L
        for n, row in enumerate([labels, *rows]):
            assert len(row) == len(widths)
            x, yy = L, y+step*n
            for i, (w, val) in enumerate(zip(widths, row)):
                self.text(x+w-4 if i else x, yy, val, 8.65 if not n else 9.35,
                          DIM if not n else INK, not n, bool(i), w-9)
                x += w
            self.line(L, yy+7, R, yy+7)

    def refs(self, refs):
        x = L
        for label, url in refs:
            self.text(x, 719, label, 8.35, BLUE, True, href=url)
            x += pdfmetrics.stringWidth(label, "VeraBold", 8.35)+19
        self.c.showPage()


def onset(p, times):
    p.head(1, "Activation latency", "How fast is a voice trigger?")
    p.para(112, 173,
           "A desktop assistant only needs a yes or no answer before it can greet its user. "
           "We tested a local sound matcher that delays full transcription until the user speaks "
           "a command. In 90 synthetic trials the estimated median time from the end of the name "
           f"to the first reply signal was <b>{median(times):.1f} ms</b>. No room acoustics enter this estimate.",
           size=10.4, leading=15.1)
    p.heading(205, "A short pause accounts for most of the wait")
    p.para(219, 270,
           "We taught SkyUse three names in three German system voices, ten examples each. "
           "We varied speech rate, silence, volume and noise. The detector accepted all ten positive "
           "probes per profile and rejected all 324 negative probes. Many phrases repeat.")
    p.text(L, 293, "FIGURE 1     /     Estimated reply onset after the name ends", 9.2, DIM, True)
    p.text(R, 293, "90 trials", 8.9, DIM, True, True)
    x0, x1, top, bottom = L+47, R-11, 315, 443
    def x(v):
        return x0+(v-150)*(x1-x0)/45
    def y(v):
        return bottom-v*(bottom-top)
    for v in (0, .25, .50, .75, 1):
        p.line(x0, y(v), x1, y(v))
        p.text(x0-8, y(v)+3, f"{v:.0%}", 8.25, DIM, right=True)
    for v in range(150, 196, 5):
        p.text(x(v)+7, bottom+15, str(v), 8.3, DIM, right=True)
    prev = x0
    for i, t in enumerate(times):
        p.line(prev, y(i/len(times)), x(t), y(i/len(times)), GREEN, 1.8)
        p.line(x(t), y(i/len(times)), x(t), y((i+1)/len(times)), GREEN, 1.8)
        prev = x(t)
    p.line(prev, top, x1, top, GREEN, 1.8)
    for v, q, label in ((median(times), .5, "Median"), (times[ceil(.95*len(times))-1], .95, "p95")):
        p.line(x(v), y(q), x(v), bottom, PINK, 1)
        p.text(x(v)-19, y(q) + (-8 if q == .5 else 12), f"{label}   {v:.1f} ms", 9.3, PINK, True, True)
    p.text(L, 481, "Vertical axis    Share of trials reaching the first signal", 8.5, DIM)
    p.text(R, 481, "Horizontal axis    Milliseconds", 8.5, DIM, right=True)
    p.heading(516, "What the clock includes")
    p.para(530, 619,
           "After 120 ms of quiet, SkyUse compares short sound features with ten examples using "
           "dynamic time warping. The final 30 ms packet ended a median 130 ms after the name. "
           "Processing it took a median 1.29 ms. We included software output dispatch and 46.17 ms "
           "of the reply “Ja, Sir.” up to the first 16-bit sample above 32 in absolute amplitude. "
           "We summed intervals per trial before calculating the median and nearest-rank 95th percentile.")
    p.para(630, 698,
           "<b>Scope.</b> Timing starts after the spoken name. The profile and reply already reside in memory. "
           "The replay simulated audio input and output. A physical microphone, audio driver, loudspeaker "
           "and listener could all change the observed delay. Page 2 isolates a real output driver.",
           color=DIM)
    p.refs([("Trial records", ART+"keyword-results.json"), ("Replay code", ART+"keywords.py"),
            ("Detection method", ART+"keyword-spotting.md#the-binary-decision"), ("Version 4.2.1", REPO+"/tree/v4.2.1")])


def playback(p, groups, shared):
    p.head(2, "Audio output", "When can I speak again?")
    p.para(110, 171,
           "A quick first sound can still leave a long wait. The microphone closes during the greeting, "
           "then stays closed for 120 ms to limit echo. Two practical choices affect the pause before "
           "the command. One concerns the audio driver. The other concerns the greeting itself.")
    p.heading(189, "1   Open the output before the name")
    p.para(203, 266,
           "We tested the shared Windows audio output in six pairs with alternating order. In one condition "
           "a match opened the device. In the other, SkyUse waited for stable callbacks before enabling "
           "listening and sent zeros while idle. This moves work to startup and may cost power. "
           "The probe kept all 12 outputs digitally silent.")
    rows = []
    for group, label in zip(groups, ("On activation", "Before listening")):
        rows.append((label, str(len(group)),
                     f'{median(r["first_ms"] for r in group):.1f} ms',
                     f'{max(r["reply_gap_ms"] for r in group):.1f} ms',
                     f'{median(r["drained_ms"] for r in group):,.1f} ms'))
    p.table(289, [126, 54, 113, 112, 111],
            ("Output opens", "Runs", "First block", "Largest gap", "Completion"), rows)
    p.para(357, 407, "First block and completion are medians after the trigger. Only the first on-demand "
           "run had a 392 ms gap between blocks. The other five stayed below 22 ms. One machine and "
           "one long gap cannot establish how common the delay is.", size=9.4, leading=13.4, color=DIM)
    p.heading(431, "2   Keep the spoken confirmation short")
    p.table(458, [130, 58, 97, 102, 129],
            ("Reply text", "Rate", "Signal", "Duration", "With echo pause"),
            [("“Ja, Sir.”", "0", "46 ms", "1,435 ms", "1,555 ms"),
             ("“Ja Sir.”", "0", "57 ms", "825 ms", "945 ms"),
             ("“Ja.”", "0", "50 ms", "469 ms", "589 ms")], step=22)
    p.para(542, 597, "With Microsoft Hedda Desktop, removing the comma shortened the reply by 610 ms. "
           "The signal began 11 ms later. These sample counts omit device delays. Other voices or "
           "speech rates may handle punctuation differently.")
    p.para(613, 697,
           f'<b>One paced turn.</b> The detector rejected “Janis” and accepted “Jarvis”. With a real '
           f'muted output stream the scheduled first signal came {shared["end_to_reply_ms"]:.1f} ms '
           'after the name. After playback, Parakeet V3 transcribed “Öffne bitte den Kalender.” '
           'into a draft. The input was synthetic. SkyUse captured no screen frames and performed '
           'no desktop actions.')
    p.refs([("Output probe", ART+"output.py"), ("Twelve runs", ART+"output-results.json"),
            ("Timed turn", ART+"shared-turn.json"), ("Voice settings", ART+"keyword-spotting.md")])


def recordings(p, a):
    p.head(3, "Transfer across voices", "Whose voice did it learn?")
    p.para(109, 167,
           "Can a computer teach SkyUse a wake phrase on behalf of a person? We trained separate "
           "profiles with the German voices Hedda, Stefan and Katja. Each profile missed every "
           "recorded “Jarvis” in the Picovoice benchmark. Users should record their own examples.")
    p.heading(189, "384 spoken names and 1,580 other keyword clips")
    rows = [("Personal, synthetic examples", "0 / 384", "0 / 1,580", "No hits")]
    for item, name in (("english_hey_jarvis", "openWakeWord, Hey Jarvis"),
                       ("gigaspeech_keywords", "GigaSpeech, Jarvis")):
        r = a[item]
        n = r["matches"]["jarvis"]
        rows.append((name, f"{n} ({n/384:.1%})", "0 / 1,580", f'{r["median_offset_ms"]:.0f} ms'))
    p.table(218, [181, 111, 116, 108],
            ("Detector and target", "Hits", "False triggers", "Packet offset"), rows)
    p.para(314, 387,
           "The personal row applies to each of three profiles. The English openWakeWord graphs "
           "expect “Hey Jarvis”. This test deliberately drops “Hey”. The English GigaSpeech Zipformer "
           "uses the single keyword “Jarvis”. Each clip started a new stream. The controls were "
           "“computer”, “smart mirror”, “snowboy” and “view glass”.")
    p.para(393, 458,
           "<b>Different clocks.</b> Here the median offset runs from the reference speech end to the "
           "end of the triggering input packet on hits only. It excludes inference, reply generation and "
           "playback. The detectors accepted different subsets. These offsets cannot rank the response "
           "times a person would hear.", color=DIM)
    p.heading(489, "Does a shorter wait help the neural detector?")
    p.para(505, 572, "We changed one GigaSpeech setting from one trailing blank to zero. The decoder "
           "still waits for a blank. The median packet offset went from 350 to 340 ms, and the 95th "
           "percentile fell from 481.5 to 440 ms. The hit count stayed at 318 with zero control triggers. "
           "We explored this setting on the same recordings.")
    p.heading(598, "How to read a miss")
    p.para(614, 693,
           "These clips lack per-speaker grouping for enrollment. They test transfer across voices. "
           "For a separate pronunciation check, the transducer recognized “Hey Jarvis” in eight of nine "
           "German synthetic probes and bare “Jarvis” in zero of nine. Neither a generic English model "
           "nor a synthetic template can establish how well a specific user will fare.")
    p.refs([("Picovoice corpus", "https://github.com/Picovoice/wake-word-benchmark/tree/"+a["keywords_revision"]),
            ("openWakeWord", "https://github.com/dscripka/openWakeWord/releases/tag/v0.5.1"),
            ("sherpa-onnx", "https://k2-fsa.github.io/sherpa/onnx/kws/index.html"),
            ("Models and parameters", ART+"spoken-keywords.md")])


def robustness(p, a, digits, hard):
    p.head(4, "Limitations and protocol", "What can go wrong?")
    p.heading(132, "Enrollment can fail before the first command")
    p.para(147, 214,
           "Six people in the Free Spoken Digit Dataset each spoke ten digits. We enrolled 52 of 60 "
           "possible speaker-digit profiles from ten examples each. Seven profiles failed a "
           "consistency check and one lacked ten usable samples. Each split below tests the enrolled "
           "voice with five target clips and 45 clips of other digits per profile.")
    rows = []
    for key, label in (("development", "Development (25-29)"), ("test", "Test (0-4)"),
                       ("additional", "Additional (30-34)")):
        r = digits[key]["totals"]
        assert r["enrolled"] == 52 and r["hit"] + r["miss"] == 260 and r["ignored"]+r["false"] == 2340
        rows.append((label, f'{r["hit"]} / 260', f'{r["hit"]/260:.1%}', f'{r["false"]} / 2,340'))
    p.table(237, [187, 98, 88, 143], ("Clip indices", "Hits", "Recall", "False triggers"), rows, 22)
    p.para(324, 375, "We took the first ten usable examples from indices 5 through 24. Results changed "
           "across the remaining clips. People and templates repeat. A digit is a proxy for a short "
           "word, and these recordings do not establish personal recall for a name.", size=9.45,
           leading=13.7, color=DIM)
    p.heading(404, "Similar names can trigger a match")
    p.para(420, 502,
           f"In a separate stress test with four synthetic voices, seven rates and added noise, "
           f"“Jarvis” activated on {hard[0][1][0]} of 28 targets and {hard[0][2][0]} of 700 other "
           f"probes. “Hey Jarvis” activated on {hard[1][1][0]} of 28 targets and {hard[1][2][0]} of 700 "
           "others. The first phrase confused similar words. Try both a target and a near match in "
           "draft mode. A recording can also trigger a match. Keep permission checks separate.")
    p.heading(530, "What three hours of German speech can tell us")
    p.para(546, 623,
           "All six synthetic profiles and both GigaSpeech settings stayed quiet during the same "
           "862 FLEURS recordings of German read speech (3 h 9 min). We checked both transcript fields "
           "for the name. Copies of the segmenter matched all 108 positive checks built from 18 "
           "distinct prompts. Replaying a corpus does not multiply the duration of independent "
           "observations or predict a daily false trigger rate.")
    p.para(638, 705,
           "<b>Next experiment.</b> Enroll real names with speakers in separate rooms and record "
           "name end and audible reply on an independent clock. Include daily noise, similar names, "
           "misses and failed enrollments. The linked scripts use public datasets and local synthesis.",
           size=9.6, leading=14, color=DIM)
    p.refs([("FSDD", "https://github.com/Jakobovski/free-spoken-digit-dataset/tree/"+digits["test"]["revision"]),
            ("FLEURS, CC BY 4.0", "https://huggingface.co/datasets/google/fleurs/tree/"+a["german_revision"]),
            ("Digit trials", ART+"digits.py"), ("Noise trials", ART+"name-results.json"),
            ("Reproduction guide", ART+"spoken-keywords.md")])


def main():
    times, device, shared, a, digits, hard = metrics()
    paper = Paper()
    onset(paper, times)
    playback(paper, device, shared)
    recordings(paper, a)
    robustness(paper, a, digits, hard)
    paper.c.save()


if __name__ == "__main__":
    main()
