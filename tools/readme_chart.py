"""Render every click/read pair from the public Windows run. No network or plotting packages."""
import argparse
from html import escape
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "paper"))
from paired_checks import paired_clicks, summary


def render(pairs):
    stats = summary(pairs)
    if len(pairs) != 14 or max(max(p[2:]) for p in pairs) > 400:
        raise ValueError("Check the chart scale and pairing before changing the benchmark.")
    short = stats["sk_median_ms"]
    other = stats["cu_median_ms"]
    reduction = stats["reduction_of_medians_pct"]
    parts = ['''<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="310" viewBox="0 0 1120 310" role="img" aria-labelledby="name description">''',
             '<title id="name">SkyUse and Codex Computer Use · Click and read the window</title>',
             f'<desc id="description">Windows 11 ARM64. SkyUse 4.4.0 had lower latency in {stats["skyuse_faster"]} of 14 pairs. '
             f'Medians were {short:.1f} and {other:.1f} milliseconds. Setup and model reasoning excluded.</desc>',
             '''<defs>
  <linearGradient id="background" x2="1" y2=".6">
    <stop stop-color="#211932"/><stop offset=".48" stop-color="#0d1325"/><stop offset="1" stop-color="#101c30"/>
  </linearGradient>
  <linearGradient id="swing" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="87" y2="208">
    <stop stop-color="#9caeff"/><stop offset="1" stop-color="#ff89bc"/>
  </linearGradient>
</defs>
<rect width="1120" height="310" rx="22" fill="url(#background)"/>
<g font-family="Inter,DejaVu Sans,Arial,sans-serif" fill="#f3f5ff">''']
    add = parts.append
    add('<text x="34" y="46" font-weight="700" font-size="17" letter-spacing="2.2" fill="#ffc0df">CLICK + READ</text>')
    add(f'<text x="28" y="135" font-size="90" font-weight="bold" letter-spacing="-5">{reduction:.0f}%</text>')
    add('<text x="34" y="173" font-weight="bold" font-size="25">lower median latency</text>')
    add('<path d="M34 198H318" stroke="#42445d"/>')
    add('<text x="34" y="234" font-size="20" fill="#d2d7ee">Windows 11 · ARM64</text>')
    add('<text x="34" y="271" font-size="18" fill="#b9bfd7">SkyUse 4.4.0 · One PC</text>')
    add('<path d="M353 28V282" stroke="#35405d"/>')
    add('<circle cx="402" cy="40" r="7" fill="#ff89bc"/>')
    add(f'<text x="419" y="47" font-size="21" font-weight="bold">SkyUse <tspan fill="#ff9cc9">{short:.1f} ms</tspan></text>')
    add('<rect x="686" y="33" width="14" height="14" rx="2" fill="#a2b3ff"/>')
    add(f'<text x="713" y="47" font-size="21" font-weight="bold">Codex Computer Use <tspan fill="#afbefd">{other:.1f} ms</tspan></text>')
    for level in range(0, 401, 100):
        y = 247 - .40 * level
        add(f'<path d="M438 {y:g}H1089" stroke="#303b55"/>')
        add(f'<text x="427" y="{y+6:g}" text-anchor="end" font-size="17" fill="#aab8d7">{level}</text>')
    for i, (block, name, cu, sk) in enumerate(pairs):
        x = 462 + i * 46 + (8 if i >= 7 else 0)
        first, second = 247 - float(cu) * .40, 247 - float(sk) * .40
        add(f'<g><title>{i+1}. {escape(str(name))} · SkyUse {sk:.1f} ms · Codex {cu:.1f} ms</title>')
        add(f'<path d="M{x} {first:.2f}V{second:.2f}" stroke="url(#swing)" stroke-width="4" opacity=".8"/>')
        add(f'<rect x="{x-6.5}" y="{first-6.5:.2f}" width="13" height="13" rx="2" fill="#a2b3ff"/>')
        add(f'<circle cx="{x}" cy="{second:.2f}" r="7" fill="#ff89bc"/></g>')
    add('<path d="M765 76V250" stroke="#62718d" stroke-dasharray="3 7"/>')
    add('<text x="427" y="281" font-size="16" text-anchor="end" fill="#acbbd6">ms</text>')
    for x, label in ((600, "Pairs 1–7"), (932, "Pairs 8–14")):
        add(f'<text x="{x}" y="281" text-anchor="middle" font-size="18" fill="#d7ddf0">{label}</text>')
    add('</g></svg>')
    return "\n".join(parts) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--write", action="store_true", help="Replace the tracked chart.")
    args = parser.parse_args()
    pairs = paired_clicks(json.loads((ROOT / "paper/data/desktop-4.4.json").read_bytes()))
    stats = summary(pairs)
    asset = ROOT / "docs/media/skyuse-latency.svg"
    chart = render(pairs).encode()
    if args.write:
        asset.write_bytes(chart)
    if asset.read_bytes() != chart:
        raise SystemExit("Run python tools/readme_chart.py --write after reviewing the data.")
    if not stats['sk_range_ms'][1] < stats['cu_range_ms'][0]:
        raise SystemExit("Update the range comparison in the README.")
    print("SkyUse and Codex Computer Use ranges (ms)", stats["sk_range_ms"], stats["cu_range_ms"])


if __name__ == "__main__":
    main()
