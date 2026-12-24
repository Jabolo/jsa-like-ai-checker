import json
import shutil
import subprocess
import unittest

from jsa.review_tools import REVIEW_TOOLS


@unittest.skipUnless(shutil.which('node'), 'Node.js required')
class ReviewToolsTest(unittest.TestCase):
    def test_import_notes_export_and_summary(self):
        script = REVIEW_TOOLS.split('<script>', 1)[1].split('</script>', 1)[0]
        harness = r'''
const assert = require('assert');
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.value = ''; this.textContent = ''; this.files = []; this.classList = {add() {}, remove() {}}; }
  append(...nodes) { for (const n of nodes) { n.parentNode = this; this.children.push(n); } }
  insertBefore(node, ref) { node.parentNode = this; this.children.splice(this.children.indexOf(ref), 0, node); }
  replaceChildren() { this.children = []; }
  setAttribute() {}
  addEventListener(type, cb) { this['on' + type] = cb; }
  click() { if (this.onclick) this.onclick(); }
  querySelector(selector) {
    if (selector === '.p-actions[data-pid]') return this.actions;
    if (selector === '.review-note') return this.children.find(x => x.className === 'review-note');
    if (selector === '.review-note textarea') return this.querySelector('.review-note')?.children[1];
  }
  querySelectorAll(selector) { return selector === '.p-card' ? this.children : []; }
}
const main = new Element('main'), header = new Element('header'), button = new Element('button'), body = new Element('body');
header.append(button); body.append(header, main);
const card = new Element('article'); card.actions = new Element('div'); card.actions.dataset.pid = 'p1'; main.append(card);
const notice = new Element('div');
const document = { body, createElement: tag => new Element(tag), getElementById(id) { return ({'main-content':main, 'btn-export-state':button, 'storage-notice':notice})[id] || body.children.find(x => x.id === id); } };
const el = id => document.getElementById(id);
const DATA = {meta:{run_id:'run1', source_file:'source'}, paragraphs:[{id:'p1', section_id:'s1', review_series:1, word_count:10}]};
for (let i = 0; i < 49; i++) DATA.paragraphs.push({id:'extra'+i, section_id:'s1', word_count:0});
const full = true, storageKey = 'key', allowedStatuses = new Set(['todo','reviewed']);
const sectionMap = new Map([['s1',{title:'Sekcja'}]]), statuses = new Map();
const store = new Map(); const localStorage = { getItem:k => store.get(k), setItem:(k,v) => store.set(k,v) };
let renders = 0, printed = false, blob;
function saveStatuses() { store.set(storageKey, JSON.stringify(Object.fromEntries(statuses))); }
function render() { renders++; }
function isScored() { return true; }
class MutationObserver { constructor(cb) { this.cb=cb; } observe() {} }
const listeners = {}; const window = {addEventListener(name, fn) { listeners[name] = fn; }, print() { listeners.beforeprint(); printed = true; listeners.afterprint(); }};
class Blob { constructor(parts) { blob = parts.join(''); } }
const URL = {createObjectURL:() => 'blob:x', revokeObjectURL() {}};
''' + script + r'''
(async () => {
  const panel = header.children[0].children[1];
  const [exp, imp, print, input, message] = panel.children;
  const note = card.querySelector('.review-note textarea');
  note.value = '<script>alert(1)</script>'; note.oninput();
  assert.equal(JSON.parse(store.get('key-notes-v1')).p1, note.value);
  statuses.set('p1','todo'); exp.onclick();
  let exported = JSON.parse(blob);
  assert.deepEqual(exported, {version:1, run_id:'run1', statuses:{p1:'todo'}, notes:{p1:note.value}});
  async function load(value) { input.files = [{size:100, text:async () => JSON.stringify(value)}]; await input.onchange(); }
  await load({...exported, run_id:'other'});
  assert.equal(statuses.get('p1'), 'todo'); assert(message.textContent.includes('innej analiz'));
  await load({...exported, statuses:{p1:'bad'}});
  assert.equal(statuses.get('p1'), 'todo'); assert(message.textContent.includes('statusy'));
  await load({...exported, notes:{unknown:'bad'}});
  assert.equal(statuses.get('p1'), 'todo');
  await load({...exported, statuses:{p1:'reviewed'}, notes:{p1:'Nowa'}});
  assert.equal(statuses.get('p1'), 'reviewed'); assert.equal(renders, 1);
  exp.onclick(); assert.equal(JSON.parse(blob).notes.p1, 'Nowa');
  print.onclick(); assert(printed);
  const summary = body.children.find(x => x.id === 'review-print-summary');
  assert(summary.children.some(x => x.textContent.includes('Źródło: source')));
  assert(summary.children.some(x => x.children.some(y => y.textContent.includes('Seria 1') && y.textContent.includes('p1'))));
  assert(summary.children.some(x => x.children.some(y => y.textContent.includes('Nowa'))));
  const large = {version:1, run_id:'run1', statuses:{}, notes:{}};
  for (let i = 0; i < 49; i++) large.notes['extra'+i] = '\x01'.repeat(20000);
  const largeJson = JSON.stringify(large);
  assert(Buffer.byteLength(largeJson) > 5000000);
  input.files = [{size:Buffer.byteLength(largeJson), text:async () => largeJson}];
  await input.onchange();
  assert(message.textContent.includes('Zaimportowano'));
  exp.onclick();
  assert.equal(JSON.parse(blob).notes.extra0.length, 20000);
  const generated = blob;
  assert(Buffer.byteLength(generated) > 5000000);
  input.files = [{size:Buffer.byteLength(generated), text:async () => generated}];
  await input.onchange();
  assert(message.textContent.includes('Zaimportowano'));
  input.files = [{size:100000000, text:async () => { throw Error('Should not read'); }}];
  await input.onchange();
  assert(message.textContent.includes('zbyt duży'));
})().catch(err => { console.error(err); process.exitCode = 1; });
'''
        subprocess.run(['node', '-e', harness], check=True, capture_output=True, text=True)


if __name__ == '__main__':
    unittest.main()
