"""The fixed, offline phone view. No application strings or credentials in its source."""
import base64
import hashlib

_STYLE = """
:root{color-scheme:dark;font:16px/1.5 system-ui,sans-serif;color:#f4f6ff;background:#0b1120}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(ellipse at 85% 0,#242340,transparent 58%);min-height:100vh}
main{width:min(100%,29rem);margin:auto;padding:2rem 1.25rem}
header{display:flex;align-items:center;font-size:1.1rem;font-weight:650;gap:.75rem}
i{width:2.1rem;height:2.1rem;background:linear-gradient(145deg,#ff80b8 50%,#a7c7ff 50%);
  clip-path:polygon(0 39%,100% 0,61% 100%,45% 56%)}
section{margin:2rem 0 1.3rem;padding:1.4rem;background:#151e33;border:1px solid #2e405b;border-radius:20px}
h1{font-size:clamp(1.42rem,5.5vw,1.9rem);line-height:1.24;margin:.8rem 0;letter-spacing:-.03em}
small{font-size:.77rem;letter-spacing:.13em;color:#a6cafe;font-weight:700}
p{font-size:.95rem;color:#c0cfe6;margin:.5rem 0}
button{display:block;width:100%;margin-top:1rem;padding:.94rem 1rem;border-radius:12px;
  font:inherit;font-weight:640;color:#f4f6ff;background:#22304e;border:1px solid #394f78}
button:disabled{opacity:.5}button:focus-visible{outline:2px solid white;outline-offset:3px}
#pair{color:#2c1021;background:#ff80b8;border-color:#ff80b8}
#leave{color:#ff9ac5;background:none;border:none}
[hidden]{display:none}
"""
_SCRIPT = """
'use strict';
let ticket = location.hash.slice(1), key = '', timer, active = true;
history.replaceState(null, '', location.pathname);
const by = id => document.getElementById(id);
const de = navigator.language.toLowerCase().startsWith('de');
document.documentElement.lang = de ? 'de' : 'en';
const msg = (english, german) => de ? german : english;
const states = {
  ready: msg('Live is ready', 'Live ist bereit'),
  paused: msg('Live is paused', 'Live pausiert'),
  busy: msg('Working', 'In Bearbeitung'),
  review: msg('Check the computer', 'Am Computer prüfen')
};
by('info').textContent = msg(
  'Status only. Review suggestions on the computer. No screen, keyboard or approval access.',
  'Nur Status. Vorschläge prüfst du am Computer. Kein Zugriff auf Bildschirm, Tastatur oder Freigaben.');
by('hint').textContent = msg('Closing this page ends the link.', 'Schließen der Seite trennt die Verbindung.');
by('title').textContent = msg('Pair with Studio', 'Mit Studio koppeln');
by('pair').textContent = msg('Connect this phone', 'Dieses Telefon verbinden');
by('leave').textContent = msg('Disconnect', 'Trennen');
by('summary').textContent = msg('Suggest a summary', 'Überblick vorschlagen');
by('next').textContent = msg('Suggest a next-step hint', 'Hinweis zum nächsten Schritt vorschlagen');
function finish() {
  clearTimeout(timer);
  active = false;
  ticket = key = '';
  for (const id of ['pair','choices','leave','hint']) by(id).hidden = true;
  by('title').textContent = msg('Disconnected', 'Verbindung getrennt');
  by('info').textContent = msg('Start a new link in SkyUse Studio.', 'Starte eine neue Kopplung in SkyUse Studio.');
}
async function call(path, credential, payload = {}, leaving = false) {
  const result = await fetch(path, {method:'POST', cache:'no-store', credentials:'omit',
    redirect:'error', referrerPolicy:'same-origin', mode:'same-origin', keepalive:leaving,
    headers:{'Content-Type':'application/json','Authorization':'Bearer ' + credential},
    body:JSON.stringify(payload)});
  if (!result.ok && result.status !== 409) throw Error();
  return result.status === 409 ? null : result.json();
}
let running = false;
async function sync(choice) {
  if (!active || running || !key) return;
  running = true;
  clearTimeout(timer);
  by('summary').disabled = by('next').disabled = true;
  try {
    let state = await call(choice ? '/suggest' : '/state', key, choice || {});
    if (!state && active) state = await call('/state', key);
    if (!active) return;
    by('title').textContent = state.pending ? msg('Waiting for review','Wartet auf Prüfung') : states[state.phase];
    by('choices').hidden = !state.templates;
    by('summary').disabled = by('next').disabled = state.phase !== 'ready' || state.pending || !state.available;
    timer = setTimeout(() => sync(), 2000);
  } catch { finish(); }
  finally { running = false; }
}
function leave(){
  if (key) call('/leave',key,{},true).catch(()=>{});
  finish();
}
by('pair').onclick = async () => {
  by('pair').disabled = true;
  try {
    const attempt = call('/pair', ticket);
    ticket = '';
    const data = await attempt;
    if (!active) return;
    key = data.key;
    by('pair').hidden = true;
    by('leave').hidden = false;
    await sync();
  } catch { finish(); }
};
by('leave').onclick = leave;
by('summary').onclick = () => sync('summary');
by('next').onclick = () => sync('next');
window.addEventListener('pagehide',leave);
if (location.protocol !== 'https:' || !/^[a-zA-Z0-9_-]{43}$/.test(ticket)) finish();
"""


def _sha(value):
    return base64.b64encode(hashlib.sha256(value.encode("utf-8")).digest()).decode("ascii")


CSP = (
    "default-src 'none'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
    f"script-src 'sha256-{_sha(_SCRIPT)}'; style-src 'sha256-{_sha(_STYLE)}'"
).encode("ascii")
PAGE = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SkyUse Live</title><style>{_STYLE}</style></head>
<body><main><header><i aria-hidden="true"></i>SkyUse Studio</header>
<section><small>SKYUSE LIVE</small><h1 id="title" role="status">…</h1>
<p id="info"></p><button id="pair"></button>
<div id="choices" hidden><button id="summary"></button><button id="next"></button></div>
</section><p id="hint"></p><button id="leave" hidden></button>
</main><script>{_SCRIPT}</script></body></html>""".encode("utf-8")
