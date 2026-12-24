const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const html = fs.readFileSync(process.argv[2], 'utf8');
const data = html.match(/<script id="audit-json" type="application\/json">([\s\S]*?)<\/script>/)[1];
const script = html.match(/<script>\n([\s\S]*?)<\/script>/)[1];
const elements = new Map();
function element(id) {
  if (!elements.has(id)) elements.set(id, {
    id, innerHTML: '', textContent: '', hidden: false, parentElement: {}, dataset: {},
    attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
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
console.log('report interactions OK');
