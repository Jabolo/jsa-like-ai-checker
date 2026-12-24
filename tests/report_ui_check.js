const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const html = fs.readFileSync(process.argv[2], 'utf8');
const data = html.match(/<script id="audit-json" type="application\/json">([\s\S]*?)<\/script>/)[1];
const script = html.match(/<script>\n([\s\S]*?)<\/script>/)[1];
const elements = new Map();
function element(id) {
  if (!elements.has(id)) elements.set(id, {
    id, innerHTML: '', textContent: '', hidden: ['expert-controls', 'expert-sidebar'].includes(id), parentElement: {}, dataset: {},
    querySelectorAll() { return []; }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
    classList: { toggle() {}, remove() {} }, scrollIntoView() {},
  });
  return elements.get(id);
}
element('audit-json').textContent = data;
const sandbox = {
  document: { getElementById: element },
  localStorage: { getItem() { return '{}'; }, setItem() {} },
};
vm.createContext(sandbox);
vm.runInContext(script, sandbox);
if (process.argv[3] === 'aggregate') {
  assert.equal(element('expert-controls').hidden, false);
  assert.equal(element('expert-sidebar').hidden, false);
  assert.equal(element('btn-expert').hidden, true);
  assert(element('main-content').innerHTML.includes('Raport bez tekstu'));
  console.log('aggregate controls OK');
  process.exit(0);
}
if (process.argv[3] === 'series') {
  const main = element('main-content').innerHTML;
  assert(main.includes('1 fragment do przeczytania'));
  assert(main.includes('33,3%'));
  assert(main.includes('Seria 1 · 3 akapity'));
  assert(main.includes('Jak wybrano fragmenty?'));
  assert(main.includes('Czy liczby i jednostki zgadzają się z wynikami?'));
  assert(main.includes('<details class="explanation" open>'));
  assert(main.includes('Tekst 0'));
  assert(main.includes('Sąsiedni kontekst'));
  assert(main.includes('Dane / pomiary'));
  assert.equal((element('dna-bar').innerHTML.match(/ series/g) || []).length, 3);
  assert.equal((element('dna-bar').innerHTML.match(/class="dna-cell q[1-5]/g) || []).length, 9);
  assert(element('simple-legend').innerHTML.includes('Najbardziej przewidywalne'));
  function mapClass(pid) {
    const match = element('dna-bar').innerHTML.match(new RegExp(`class="dna-cell (q[1-5])[^"]*"[^>]*data-pid="${pid}"`));
    return match && match[1];
  }
  assert.equal(mapClass('p0'), 'q5');
  assert.equal(mapClass('p8'), 'q1');
  assert(!element('dna-bar').innerHTML.includes('PPL 2.00'));
  element('simple-map-mode').onchange({target: {value: 'ppl'}});
  assert.equal(mapClass('p0'), 'q5');
  assert(element('dna-bar').innerHTML.includes('PPL 2.00'));
  assert(element('main-content').innerHTML.includes('Rodzaj akapitu: dane lub pomiary'));
  assert(element('main-content').innerHTML.includes('średniej bezpośrednio sąsiadujących ocenionych akapitów'));
  element('simple-map-mode').onchange({target: {value: 'top10_rate'}});
  assert(element('simple-map-help').textContent.includes('Top-10'));
  assert.equal(mapClass('p0'), 'q1');
  assert.equal(mapClass('p8'), 'q5');
  assert(element('dna-bar').innerHTML.includes('p0 · Top-10 80.00 · Najniższy Top-10'));
  vm.runInContext('DATA.paragraphs[0].neural.top10_rate = null; DATA.paragraphs[1].neural.top10_rate = 82; renderMap()', sandbox);
  assert(element('dna-bar').innerHTML.includes('dna-cell unknown series'));
  const map = element('dna-bar').innerHTML;
  const p1 = map.match(/class="dna-cell (q[1-5])[^"]*"[^>]*data-pid="p1"/);
  const p2 = map.match(/class="dna-cell (q[1-5])[^"]*"[^>]*data-pid="p2"/);
  assert(p1 && p2 && p1[1] === p2[1]);
  element('simple-map-mode').onchange({target: {value: 'fast_detect_z'}});
  assert.equal(mapClass('p0'), 'q1');
  assert.equal(mapClass('p8'), 'q5');
  assert(element('simple-legend').innerHTML.includes('Najwyższa krzywizna'));
  element('simple-map-mode').onchange({target: {value: 'summary'}});
  vm.runInContext('statuses.set("p0", "reviewed"); render()', sandbox);
  assert(element('dna-bar').innerHTML.includes('series reviewed'));
  vm.runInContext('jump("s0", "p3")', sandbox);
  assert(element('main-content').innerHTML.includes('<details open><summary>Sąsiedni kontekst'));
  console.log('series interactions OK');
  process.exit(0);
}
assert(element('main-content').innerHTML.includes('Brak dłuższych serii'));
assert(element('main-content').innerHTML.includes('Wszystkie ocenione akapity'));
assert(element('expert-controls').hidden !== false);
element('btn-expert').onclick({currentTarget: element('btn-expert')});
let ranks = vm.runInContext('documentRanking()', sandbox);
assert.equal(ranks.size, 6);
assert.equal(ranks.get('p0').level, 'high');
assert.equal(ranks.get('p5').level, 'low');
assert.equal((element('dna-bar').innerHTML.match(/dna-cell high/g) || []).length, 2);
assert(element('legend-high').textContent.includes('bardziej przewidywalne · 2 · 2.000–3.000'));
assert(element('main-content').innerHTML.includes('z najniższym PPL'));
assert.equal((element('dna-bar').innerHTML.match(/dna-cell mid/g) || []).length, 2);
assert.equal((element('dna-bar').innerHTML.match(/dna-cell low/g) || []).length, 2);
assert.equal((element('main-content').innerHTML.match(/<article /g) || []).length, 6);
element('btn-only-first').onclick({currentTarget: element('btn-only-first')});
assert.equal((element('main-content').innerHTML.match(/<article /g) || []).length, 2);
element('metric-mode').onchange({target: {value: 'top10_rate'}});
ranks = vm.runInContext('documentRanking()', sandbox);
assert.equal(ranks.get('p5').level, 'high');
assert(element('legend-high').textContent.includes('wyższy Top-10 · 2 · 84.000–85.000%'));
assert(element('main-content').innerHTML.includes('z najwyższym wynikiem Top-10'));
assert.equal((element('main-content').innerHTML.match(/<article /g) || []).length, 2);
vm.runInContext('state.section = "s1"; render()', sandbox);
assert.equal(vm.runInContext('documentRanking().get("p5").level', sandbox), 'high');
assert(element('main-content').innerHTML.includes('w całej pracy'));
vm.runInContext('DATA.paragraphs[0].neural.ppl = 3; DATA.paragraphs[1].neural.ppl = 3; state.metric = "ppl"', sandbox);
ranks = vm.runInContext('documentRanking()', sandbox);
assert.equal(ranks.get('p0').level, ranks.get('p1').level);
assert.equal(ranks.get('p0').rank, ranks.get('p1').rank);
vm.runInContext('DATA.paragraphs[0].neural.ppl = 3; DATA.paragraphs[1].neural.ppl = 3; DATA.paragraphs[2].neural.ppl = 3; DATA.paragraphs[3].neural.ppl = 3; DATA.paragraphs[4].neural.ppl = 3; DATA.paragraphs[5].neural.ppl = 3', sandbox);
ranks = vm.runInContext('documentRanking()', sandbox);
assert.equal(new Set([...ranks.values()].map(x => x.level)).size, 1);
assert.deepEqual(Array.from(vm.runInContext(`
  DATA.paragraphs.forEach((p,i) => { p.neural.ppl = i+1; p.neural.top10_rate = 99-i; p.neural.fast_detect_z = 8-i; });
  extraReadings(DATA.paragraphs).map(p=>p.id)`, sandbox)), ['p0']);
assert.equal(vm.runInContext('DATA.paragraphs[0].is_caption=true; extraReadings(DATA.paragraphs).length',sandbox),0);
assert.equal(vm.runInContext('DATA.paragraphs[0].is_caption=false; DATA.paragraphs[0].review_series=1; extraReadings(DATA.paragraphs).length',sandbox),0);
assert.equal(vm.runInContext('DATA.paragraphs[0].review_series=null; DATA.paragraphs[0].neural.fast_detect_z=null; extraReadings(DATA.paragraphs).length',sandbox),0);
console.log('report interactions OK');
