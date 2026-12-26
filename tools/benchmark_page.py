"""Generate two self-contained views of the public measurement tables.

Run python -I -B tools/benchmark_page.py --write after changing measurements.
The default check needs no browser, desktop, network or third-party modules.
"""
import argparse
import hashlib
import json
import sys
from base64 import b64encode
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from benchmark_data import choices, series  # noqa: E402

OUT = ROOT / "docs" / "benchmarks"
URL = "https://adrianweidig.github.io/sky_use/benchmarks/"
GIT = "https://github.com/adrianweidig/sky_use"
SOURCE = "https://raw.githubusercontent.com/adrianweidig/sky_use/v4.6.1/"
RAW = {
    "click": ["paper/data/desktop-4.4.json"],
    "advice": ["benchmarks/results/windows-advice-4.4.json"],
    "speech": ["benchmarks/results/spoken-reader-4.6.1.json",
               "benchmarks/results/spoken-questions-4.6.1.json"],
}
METHOD = {
    "click": "decision-benchmark.md#with-and-without-advice",
    "advice": "decision-benchmark.md#with-and-without-advice",
    "speech": "live-evidence.md#spoken-questions-after-the-wake-cue",
}
PATHS = {"en": "index.html", "de": "de.html"}


def copy(lang):
    if lang == "de":
        return {
            "click": (
                "Klick und Prüfung", "SkyUse", "Codex Computer Use",
                "Wie schnell lässt sich ein Klick prüfen?",
                "Beide Werkzeuge klickten dieselben sieben Schaltflächen zweimal an und lasen das Fenster "
                "danach per UI Automation aus. Die Test-App bestätigte alle 28 Klicks.",
                "Die Reihenfolge wechselte nach sieben Paaren. Systemlast und Reihenfolge lassen sich "
                "daher schwer trennen. Einrichtung und Denkzeit des Agenten lagen außerhalb der Messung. "
                "Für OpenAI Skydive gibt es hier keine Zeitmessung.",
            ),
            "advice": (
                "Modellprüfung", "Direkt", "Mit Nemotron",
                "Wie lange dauert die Modellprüfung?",
                "Beide Wege trafen im separaten Versuch alle 14 Ziele. Mit Modell wartete SkyUse "
                "zusätzlich auf ein neues Bild und ließ Nemotron die Textauswahl lokal prüfen.",
                "Der Unterschied umfasst die zusätzliche Beobachtung und die Modellantwort, einschließlich "
                "des ersten Aufrufs. Bei einer eindeutigen Beschriftung ist die direkte Auswahl schneller. "
                "Für Umschreibungen kann der Modellrat hilfreich sein.",
            ),
            "speech": (
                "Sprachfragen", "Parallel", "Nacheinander",
                "Wann steht die gesprochene Frage als Text bereit?",
                "Parakeet v3 konnte die Sprache schon in der letzten Pause auswerten. Gemessen wurde vom "
                "letzten hörbaren Audioblock bis zum erkannten Auftrag. Die Wartezeit bis zum Satzende blieb gleich.",
                "24 künstlich erzeugte Fragen in sechs Sprachen, zwei Stimmen und identische Audiodaten je Paar. "
                "Mit derselben Auswertung stimmte die Beschriftung jeweils 22 von 24 Mal. Aktivierungswort, "
                "Mikrofon und Suche im Fenster waren außerhalb der Messung.",
            ),
        }
    return {
        "click": (
            "Click and read", "SkyUse", "Codex Computer Use",
            "How fast is a click and a check?",
            "Each tool clicked the same seven buttons twice and read the window through UI Automation "
            "after each click. The test app recorded all 28 clicks.",
            "The tools switched order after seven pairs. Order and system load are hard to separate. "
            "Setup and agent reasoning were outside the timer. This experiment did not time OpenAI Skydive.",
        ),
        "advice": (
            "Decision model", "Direct", "With Nemotron",
            "How much time does a model check add?",
            "Both paths hit all 14 targets in a separate experiment. With advice enabled, SkyUse also "
            "waited for a fresh frame and asked a local Nemotron model to check the text choices.",
            "The gap includes the extra observation and the model response, including the first call. "
            "For a unique label, the direct path is faster. Model advice can help when a request describes "
            "a result in different words.",
        ),
        "speech": (
            "Spoken questions", "During pause", "Sequential",
            "When is the spoken question ready as text?",
            "Parakeet v3 could decode speech during the closing pause. We timed the last audible block "
            "to the decoded task. Both paths waited for the same end-of-speech signal.",
            "We used 24 synthetic questions in six languages, two voices and identical audio within each pair. "
            "With the same parser, both paths matched 22 of 24 labels. The timer excludes wake detection, "
            "microphone hardware and the window search.",
        ),
    }


def number(value, lang, places=1):
    rounded = Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return str(rounded).replace(".", "," if lang == "de" else ".")


def plot(a, b, limit):
    left, right = (f"{100 * v / limit:.4f}%" for v in (a, b))
    return (f'<svg aria-hidden="true" focusable="false" width="100%" height="20">'
            f'<line x1="{left}" y1="10" x2="{right}" y2="10"/>'
            f'<circle cx="{left}" cy="10" r="4.5"/>'
            f'<rect x="{right}" y="6" width="8" height="8" rx="1" transform="translate(-4 0)"/></svg>')


def dataset(key, labels, lang):
    return {"@context": "https://schema.org", "@type": "Dataset",
            "name": f"SkyUse · {labels[0]} · Windows 11 ARM64", "inLanguage": lang,
            "description": " ".join(labels[4:]), "url": URL + PATHS[lang].removesuffix("index.html") + "#" + key,
            "creator": {"@type": "Organization", "name": "SkyUse", "url": GIT},
            "distribution": [{"@type": "DataDownload", "encodingFormat": "application/json",
                              "contentUrl": SOURCE + path} for path in RAW[key]]}


def choice_table(lang):
    """Text selection has different units of work and is outside the click pairs."""
    scores = choices()

    def tr(en, de):
        return de if lang == "de" else en

    methods = {"exact": tr("Exact match", "Wortvergleich"),
               "model": tr("Always ask", "Immer fragen"),
               "hybrid": tr("Match, then ask", "Erst vergleichen")}
    rows = []
    for key, name in methods.items():
        values = scores[key]
        ms = number(values["median_ms"], lang, 5 if key == "exact" else 2)
        rows.append(f'<tr><th scope="row">{name}</th><td>{values["correct"]}/{values["trials"]}</td>'
                    f'<td>{values["model_calls"]}</td><td>{ms}</td></tr>')
    intro = tr("An exact match misses “How can I make the letters bigger?” when the label says “Increase font size”. "
               "In a separate test, asking Nemotron only when needed solved all 12 text cases with eight calls.",
               "„Ich möchte die Liste von A bis Z sehen.“ passt sinngemäß zu „Aufsteigend sortieren“. "
               "Im separaten Texttest löste SkyUse alle zwölf Fälle mit acht Anfragen an Nemotron, "
               "wenn es zuerst die Beschriftung prüfte.")
    scope = tr("Each route correctly declined four requests. The median covers text selection only. "
               "Repeated prompts and a warm model can affect timing.",
               "Alle Verfahren lehnten vier Anfragen zu Recht ab. Die Zeit umfasst nur die Textauswahl. "
               "Wiederholte Fragen und vorherige Modellanfragen können sie beeinflussen.")
    return f"""
  <section class="choice" aria-labelledby="text-heading">
    <div><p class="cap">SkyUse 4.6.1 · {tr('Text only', 'Nur Text')}</p>
      <h3 id="text-heading">{tr('When is the model worth asking?', 'Wann lohnt sich die Modellanfrage?')}</h3>
      <p>{intro}</p>
      <div class="sources">
        <a href="{GIT}/blob/main/docs/decision-benchmark.md#choosing-labels">{tr('Check this run', 'Nachrechnen')} ↗</a>
        <a href="{GIT}/blob/main/benchmarks/results/windows-semantic-4.6.1.json">{tr('36 decisions', '36 Entscheidungen')} ↗</a>
      </div>
    </div>
    <div>
      <table class="choices">
        <caption class="sr">{tr('Local label selection with and without Nemotron, median time in milliseconds',
                               'Lokale Auswahl mit und ohne Nemotron, Median in Millisekunden')}</caption>
        <thead><tr><th scope="col">{tr('Route', 'Weg')}</th>
          <th scope="col">{tr('Correct', 'Richtig')}</th><th scope="col">{tr('Calls', 'Anfragen')}</th>
          <th scope="col">Median (ms)</th></tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
      <p>{scope}</p>
    </div>
  </section>"""


def panel(lang, key, values):
    def tr(en, de):
        return de if lang == "de" else en

    def fmt(x, digits=1):
        return number(x, lang, digits)

    tab, a, b, question, finding, caveat = copy(lang)[key]
    unit = " ms"
    limit = {"click": 400, "advice": 1000, "speech": 1200}[key]
    version = "4.6.1" if key == "speech" else "4.4.0"
    pairs = [(Decimal(str(u)), Decimal(str(v))) for u, v in values]
    first, second = map(median, zip(*pairs))
    delta = median(v - u for u, v in pairs)
    wins = sum(u < v for u, v in pairs)
    if not all(0 < u < v < limit for u, v in pairs):
        raise ValueError(f"{key} has changed. Check the axis and conclusions.")
    result = fmt(100 * (1 - first / second), 0 if key == "click" else 1)
    title = f"{result} %" if lang == "de" else f"{result}%"
    summary = tr(f"lower median time with {a}", f"weniger Zeit im Median mit {a}")
    if key == "advice":
        title = fmt(delta) + unit
        summary = tr("added per model check, median of paired gaps",
                     "zusätzlich im Median der 14 Zeitabstände")
    if key == "speech":
        title = fmt(second - first) + unit
        summary = tr("less time to decode a question, comparing the two medians",
                     "weniger Wartezeit im Vergleich der beiden Mediane")
    digits = 2 if key == "speech" else 3
    rows = []
    for i, (x, y) in enumerate(pairs, 1):
        rows.append(f'<tr data-gap="{y - x}"><th scope="row">{i:02d}</th>'
                    f'<td class="plot">{plot(x, y, limit)}</td>'
                    f'<td class="a">{fmt(x, digits)}</td><td class="b">{fmt(y, digits)}</td>'
                    f'<td class="gap">{fmt(y - x, digits)}</td></tr>')
    axis = "".join(f"<span>{i * limit // 4}</span>" for i in range(5))
    raw = "".join(f'<a href="{SOURCE + path}">{escape(label)} ↗</a>'
                  for path, label in zip(RAW[key], ([a + " · JSON", b + " · JSON"] if key == "speech"
                                             else [tr("Raw JSON", "Rohdaten · JSON")]), strict=True))
    relative = f"{wins}/{len(values)}"
    by_pair = tr("faster", "schneller")
    return f"""
<article id="{key}" aria-labelledby="{key}-heading">
  <div class="summary">
    <p class="cap">SkyUse {version} · {len(values)} {tr('pairs', 'Paare')}</p>
    <h2 id="{key}-heading">{question}</h2>
    <p class="reading"><strong>{title}</strong>{summary}</p>
    <div class="metrics">
      <div><span class="a"><i></i>{a}</span><b>{fmt(first)}{unit}</b></div>
      <div><span class="b"><i></i>{b}</span><b>{fmt(second)}{unit}</b></div>
    </div>
    <p class="note">{tr('Medians in milliseconds. Lower is faster.', 'Mediane in Millisekunden. Kleiner ist schneller.')}</p>
    <p>{finding}</p>
  </div>
  <div class="board">
    <div class="head">
      <h3>{tr('Time per pair', 'Zeit je Paar')} <span>· ms</span></h3>
      <label hidden><span>{tr('Order', 'Sortieren')}</span>
        <select>
          <option value="order">{tr('Pair number', 'Paarnummer')}</option>
          <option value="gap">{tr('Largest gap', 'Größter Abstand')}</option>
          <option value="small">{tr('Smallest gap', 'Kleinster Abstand')}</option>
        </select>
      </label>
    </div>
    <p class="legend"><span class="a"><i></i>A · {a}</span><span class="b"><i></i>B · {b}</span></p>
    <table>
      <caption class="sr">{tab}. {tr('All values in milliseconds. Difference equals the second time minus the first.', 'Alle Werte in Millisekunden. Die Differenz ist die zweite Zeit minus die erste.')}</caption>
      <thead><tr>
        <th scope="col"><span aria-hidden="true">#</span><span class="sr">{tr('Pair', 'Paar')}</span></th>
        <th scope="col" class="plot"><span class="sr">{tr('Paired times', 'Zeiten im Vergleich')}</span><div class="axis" aria-hidden="true">{axis}</div></th>
        <th scope="col" class="a"><i></i> A<span class="sr"> · {a}</span></th>
        <th scope="col" class="b"><i></i> B<span class="sr"> · {b}</span></th>
        <th scope="col" class="gap"><span aria-hidden="true">B − A</span><span class="sr">{tr('Difference', 'Differenz')}</span></th>
      </tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
    <p class="foot"><span><span class="a"><i></i>A</span> {by_pair} · <b>{relative}</b></span><span>{tr('Median of B − A', 'Median von B − A')} <b>{fmt(delta)} ms</b></span></p>
  </div>
  <aside>
    <h3>{tr('How to read this test', 'So liest du den Vergleich')}</h3>
    <p>{caveat}</p>
    <div class="sources"><a href="{GIT}/blob/main/docs/{METHOD[key]}">{tr('Method', 'Methode')} ↗</a>{raw}</div>
  </aside>{choice_table(lang) if key == 'advice' else ''}
</article>"""


def page(lang, data):
    def tr(en, de):
        return de if lang == "de" else en

    other = "en" if lang == "de" else "de"
    canonical = URL + PATHS[lang].removesuffix("index.html")
    title = tr("How fast is SkyUse?", "Wie schnell ist SkyUse?")
    desc = tr("Compare SkyUse with Codex Computer Use. Inspect every measured click, the cost of local "
              "model advice and the latency of spoken questions on Windows 11 ARM64.",
              "SkyUse und Codex Computer Use im Vergleich. Sieh dir jede Klickzeit, den Aufwand für ein "
              "lokales Modell und die Dauer der Spracherkennung unter Windows 11 ARM64 an.")
    content = copy(lang)
    tabs = "".join(f'<a href="#{key}">{text[0]}</a>' for key, text in content.items())
    schema = json.dumps([dataset(key, labels, lang) for key, labels in content.items()],
                        ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    digest = b64encode(hashlib.sha256(schema.encode()).digest()).decode()
    return f"""<!doctype html>
<!-- Generated by tools/benchmark_page.py from the archived pairs. -->
<html lang="{lang}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' 'sha256-{digest}'; style-src 'self'; img-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'">
  <meta name="referrer" content="no-referrer">
  <title>{title} · Codex Computer Use · {tr('Local model', 'Lokales Modell')} · {tr('Voice', 'Sprache')}</title>
  <meta name="description" content="{desc}">
  <link rel="canonical" href="{canonical}">
  <link rel="alternate" hreflang="en" href="{URL}">
  <link rel="alternate" hreflang="de" href="{URL}de.html">
  <meta property="og:url" content="{canonical}">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{desc}">
  <meta property="og:image" content="https://adrianweidig.github.io/sky_use/media/skyuse-mcp.png">
  <link rel="icon" href="../media/skyuse-icon.png">
  <link rel="stylesheet" href="pairs.css">
  <script type="application/ld+json">{schema}</script>
  <script src="pairs.js" defer></script>
</head>
<body>
<header>
  <a class="brand" href="../index.html?lang={lang}"><img width="35" height="35" src="../media/skyuse-icon.png" alt="">SkyUse</a>
  <a href="{GIT}">GitHub ↗</a>
  <a href="{PATHS[other]}" hreflang="{other}" lang="{other}">{tr('Deutsch', 'English')}</a>
</header>
<main>
  <div class="intro">
    <div><p class="cap">Windows 11 · ARM64</p><h1>{title}</h1></div>
    <p>{tr('Three experiments on one PC. The time scale changes with the test. Each line connects two runs of the same task.',
           'Drei Versuche auf einem PC. Jeder Versuch hat eine eigene Zeitskala. Eine Linie verbindet zwei Durchläufe derselben Aufgabe.')}</p>
  </div>
  <nav aria-label="{tr('Experiment', 'Versuch')}">{tabs}</nav>
{''.join(panel(lang, key, data[key]) for key in content)}
</main>
<footer>
  <p>{tr('Measured by the SkyUse project. Your hardware, apps and system load can change these times.',
         'Gemessen vom SkyUse-Projekt. Hardware, Anwendungen und Systemlast beeinflussen die Zeiten.')}</p>
  <div class="sources">
    <a href="{GIT}/blob/main/tools/benchmark_page.py">{tr('Rebuild this page', 'Seite nachrechnen')} ↗</a>
    <a href="{GIT}/blob/main/docs/self-benchmark.md">{tr('Benchmark your setup', 'Selbst messen')} ↗</a>
    <a href="../practice.html?lang={lang}">{tr('Try SkyUse', 'Ausprobieren')} →</a>
  </div>
</footer>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = series()
    for lang, name in PATHS.items():
        path = OUT / name
        html = page(lang, data)
        if args.write:
            path.write_text(html, encoding="utf-8", newline="\n")
        elif not path.exists() or path.read_text(encoding="utf-8") != html:
            raise SystemExit(f"Regenerate {name} with python -I -B tools/benchmark_page.py --write")
    print(f"{len(PATHS)} pages / {sum(map(len, data.values()))} pairs")


if __name__ == "__main__":
    main()
