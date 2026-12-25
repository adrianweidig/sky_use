"""Run the exact page function against a synthetic DOM. No browser, profile or network."""

import ast
import os
import shutil
import subprocess
import unittest
from pathlib import Path


_FIXTURE = r"""
'use strict';
const assert = require('node:assert/strict');
const origin = 'http://127.0.0.1:8082';
globalThis.window = globalThis;
globalThis.top = globalThis;
globalThis.location = {origin};
globalThis.innerWidth = 640;
globalThis.innerHeight = 480;
globalThis.getComputedStyle = node => ({visibility: node.visible ? 'visible' : 'hidden', opacity: '1'});
globalThis.requestAnimationFrame = cb => setImmediate(cb);
globalThis.InputEvent = class { constructor(type, data) { this.type = type; this.data = data.data; } };
const address = 'Test address';
let counter = 0, pageFocused = true;
const nodes = [];
function control(tag, name, type='button', attribs={}) {
  const x = 20 * nodes.length + 10;
  const node = {
    localName:tag, isConnected:true, type, disabled:false, readOnly:false, visible:true,
    innerText:tag === 'button' ? name : '', selectionStart:0, selectionEnd:0, typed: '',
    get value() { throw Error('value read'); },
    hasAttribute(key) { return Object.hasOwn(attribs, key); },
    getAttribute(key) { if (key === 'value') throw Error('value attribute read');
      return key === 'aria-label' ? this.name : key === 'type' ? this.type : (attribs[key] || null); },
    name,
    matches(css) { return css === ':disabled' ? this.disabled : tag === 'input'; },
    closest(sel) { return sel === 'a[href]' && tag === 'a' ? this : null; },
    querySelector() { return null; },
    getBoundingClientRect() { return {x:x-5, y:5, width:10, height:10}; },
    contains() { return false; },
    click() { counter++; },
    focus(opts) { assert.ok(opts.preventScroll); document.activeElement = node; },
    dispatchEvent(evt) { assert.ok(['input','beforeinput'].includes(evt.type)); return true; },
    setRangeText(data) { this.typed = data; },
  };
  nodes.push(node); return node;
}
const next = control('button', 'Next');
const field = control('input', address, 'text');
control('input', 'Skip this', 'password');
control('input', 'Masked', 'text', {autocomplete:'one-time-code'});
control('button', 'Hidden').visible=false;
control('button', 'Disabled').disabled=true;
const foreign = control('a','Exclude');
foreign.href='https://outside.invalid/example';
const readonly = control('textarea','Read only','textarea');
readonly.readOnly = true;
globalThis.document = {
  get cookie() {throw Error('cookie read');},
  visibilityState:'visible', hasFocus:() => pageFocused, readyState:'complete',
  baseURI:origin, activeElement:null, querySelectorAll:() => nodes, querySelector:() => null,
  elementFromPoint:(x,y) => nodes.find(n => n.getBoundingClientRect().x + 5 === x),
};
const ask = (op, extra={}) => lane({op, key:'fixture', origin, limit:150, ...extra});
(async () => {
  pageFocused = false;
  globalThis.removeEventListener = () => {};
  globalThis.addEventListener = (name, cb) => {
    assert.equal(name, 'focus');
    pageFocused = true;
    setImmediate(cb);
  };
  const list = await ask('read', {first:true});
  assert.deepEqual(list.rows.map(r => r.name), ['Next', address, 'Disabled', 'Read only']);
  assert.ok(list.rows[1].editable && list.rows[2].disabled && !list.rows[3].editable);
  assert.deepEqual(await ask('check'), {current:true});
  assert.deepEqual(await ask('focus',{slot:1}), {dispatched:true});
  assert.equal(document.activeElement,field);
  const text = 'literal (); €';
  assert.deepEqual(await ask('type',{slot:1,text}), {dispatched:true});
  assert.equal(field.typed, text);
  assert.equal(await ask('type',{slot:3,text}), null);
  assert.equal(await ask('press',{slot:2}), null);
  assert.deepEqual(await ask('press',{slot:0}), {dispatched:true});
  assert.equal(counter,1);
  next.name='Changed';
  assert.equal(await ask('press',{slot:0}),null);
  next.name='Next';
  next.isConnected=false;
  assert.equal(await ask('press',{slot:0}),null);
  next.isConnected=true;
  const hit = document.elementFromPoint;
  document.elementFromPoint = () => field;
  assert.equal(await ask('press',{slot:0}),null);
  document.elementFromPoint = hit;
  field.dispatchEvent = () => { document.activeElement = next; return true; };
  assert.equal(await ask('type',{slot:1,text:'wrong'}),null);
  assert.equal(field.typed,text);
  field.type = 'password';
  assert.equal(await ask('focus',{slot:1}),null);
  pageFocused=false;
  assert.equal(await ask('read'),null);
  pageFocused=true;
  location.origin='http://127.0.0.1:8083';
  assert.equal(await ask('press',{slot:0}),null);
  assert.equal(await ask('check'),null);
  location.origin=origin;
  delete globalThis.skyusePage;
  assert.equal(await ask('press',{slot:0}),null);
  assert.equal(counter,1);
})().catch(err => {console.error(err); process.exitCode = 1;});
"""


class PageFixture(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "optional isolated JavaScript fixture needs Node.js")
    def test_isolated_function(self):
        source = Path(__file__).parents[1] / "src/freefall/act/browser.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        page = next(ast.literal_eval(stmt.value) for stmt in tree.body if isinstance(stmt, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "_PAGE" for target in stmt.targets))
        subprocess.run(
            [shutil.which("node"), "--no-addons", "-"],
            input=f"const lane = ({page});\n{_FIXTURE}".encode("utf-8"),
            timeout=10, check=True, env={k: os.environ[k] for k in ("SystemRoot", "PATH") if k in os.environ},
        )


if __name__ == "__main__":
    unittest.main()
