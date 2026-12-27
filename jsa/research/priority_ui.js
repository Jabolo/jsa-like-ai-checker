
(() => {
  "use strict";
  const get = id => document.getElementById("r-" + id);
  const data = JSON.parse(document.getElementById("reading-data").textContent);
  const bands = ["high", "contextual", "additional"];
  const names = {queue: "Łącznie do lektury", high: "Wysoki", contextual: "Kontekstowy",
    additional: "Dodatkowy", outside: "v2 poza porównaniem", none: "Bez wskazania", gap: "Bez porównania"};
  const notes = {high: "Obie reguły", contextual: "Tylko v2", additional: "Tylko cztery sygnały"};
  const gaps = {
    unmeasured: "Brak pomiaru Bielika.", short: "Akapit ma mniej niż 45 słów.",
    long: "Akapit ma ponad 500 słów.", language: "Nie potwierdzono języka polskiego w akapicie.",
    reference: "Brak wystarczającej grupy porównawczej akapitów v2."
  };
  const features = {fast_detect_z100: "Krzywizna na 100 tokenów", nll_mean: "Średnia strata",
    nll_smooth_std: "Zmienność wygładzonej straty", top10_rate: "Trafienia w pierwszej dziesiątce"};
  const num = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
  const dec = (n, d=3) => n == null ? "—" : n.toFixed(d).replace(".", ",");
  const pct = (n, d) => d ? dec(100 * n / d, 1) + "%" : "—";
  const signed = n => (n > 0 ? "+" : "") + dec(n);
  const ordinal = i => String(i).padStart(2, "0");
  const chapterName = i => (i ? ordinal(i) + " · " : "") + data.labels[i];
  const paragraphs = n => n + (n === 1 ? " akapit" :
    n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? " akapity" : " akapitów");
  const words = n => n === 1 ? "słowo" :
    n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "słowa" : "słów";
  const sizes = p => p.spans.reduce((sum, [a,b]) => sum + b - a, 0);
  const has = (p, key) => p.spans.some(span => span[2] === key);
  const primary = p => bands.find(k => has(p, k)) || (has(p, "outside") ? "outside" : p.gap ? "gap" : "none");
  const level = p => ["high","contextual","additional","outside","none","gap"].indexOf(primary(p));
  const read = new Set();
  let chapter, scope, queue, current, kind;
  const types = document.querySelectorAll(".r-mix button");
  function tag(type, text, cls) {
    const item = document.createElement(type);
    if (text != null) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  }
  function badge(key) {
    return tag("span", names[key], "r-badge band " + key);
  }
  function filter(key, target) {
    if (data.v31 && (target || key === "all")) {
      get("stratum").value = get("length").value = "any";
      if (target) {
        get("budget").value = "100";
        get("core").checked = false;
      }
    }
    kind = "any";
    get("filter").value = key;
    refresh(target);
  }
  function cards(s) {
    const box = get("cards");
    box.replaceChildren();
    for (const key of ["queue", ...bands]) {
      const total = key === "queue", amount = s[key];
      const count = total ? s.queue_paragraphs : s.counts[key];
      const button = tag("button", null, "card r-card band " + key);
      button.dataset.key = key;
      const title = tag("span", names[key], "r-label");
      if (!total) title.prepend(tag("span", String(bands.indexOf(key) + 1), "r-number"));
      const value = tag("span", null, "r-value");
      value.append(tag("strong", s.paired ? num(amount) : "—"),
        tag("span", s.paired ? `${words(amount)} · ${pct(amount, s.words)}` : "brak porównania"));
      button.append(title, value, tag("small", (total ? "Bez powtórzeń" : notes[key]) +
        (s.paired ? ` · ${paragraphs(count)}` : "")));
      button.onclick = () => filter(get("filter").value === key ? "queue" : key);
      box.append(button);
    }
  }
  function openOnMap(id, key) {
    if (!queue.some(r => r.id === id)) filter(key === "outside" ? "outside" : "queue", id);
    else select(id);
  }
  function map(s) {
    const track = get("map");
    track.replaceChildren();
    let offset = 0;
    function segment(a, b, cls, label, action) {
      const piece = tag(action ? "button" : "span", null, "band " + cls);
      piece.style.left = 100 * (offset + a) / s.words + "%";
      piece.style.width = 100 * (b - a) / s.words + "%";
      piece.title = label;
      if (action) {
        piece.onclick = action;
        piece.setAttribute("aria-label", label);
      }
      track.append(piece);
      return piece;
    }
    for (const p of scope) {
      if (p.gap) segment(0, p.n, "gap", p.id + " · " + gaps[p.gap]);
      for (const [a,b,key] of p.spans) {
        const label = `${p.id} · ${names[key]} · słowa ${a+1}–${b}`;
        const item = segment(a, b, key, label, () => openOnMap(p.id, key));
        item.dataset.pid = p.id;
      }
      offset += p.n;
    }
    get("scope").textContent = `Pomiar v2 · ${num(s.measured)} z ${num(s.words)} słów · ${s.measured_paragraphs}/${s.paragraphs} akapitów`;
    get("scale").textContent = `Kreskowanie · poza porównaniem (${num(s.words - s.paired)} słów)`;
    get("paired").textContent = `Obie reguły · ${num(s.paired)} słów (${pct(s.paired,s.words)}) · ${s.paired_paragraphs}/${s.paragraphs} akapitów`;
    get("gap").hidden = !s.outside;
    get("gap").firstElementChild.textContent = `Osobno · v2 wskazał jeszcze ${num(s.outside)} słów bez drugiej oceny.`;
    get("outside").onclick = () => filter("outside");
  }
  function method(s) {
    const n = s.paired_paragraphs;
    get("caution").textContent = n ?
      `Filtr pilotażu na abstraktach · ${s.screened} z ${n} akapitów spełnia kryteria. Priorytety służą wyłącznie lekturze. Brak oceny autorstwa.` :
      "Brak akapitów do porównania. Zachowano informacje o pokryciu i wskazania v2.";
    get("method-counts").textContent = `${chapterName(chapter)} · v2 wskazał ${num(s.v2)} słów, w tym ${num(s.outside)} poza porównaniem.` +
      (n ? ` Cztery sygnały wskazały ${num(s.four)}. Wspólne słowa (${num(s.high)}) liczymy raz. Łącznie to ${pct(s.queue,s.words)} narracji i ${pct(s.queue,s.paired)} porównanych słów.` : "");
    get("technical").textContent = n && !data.v31 ?
      `Na liście są akapity z co najmniej dwiema wartościami pomiarowymi (${s.measurement_queue} z ${s.measurement_paragraphs}) oraz pozostałe (${s.queue_paragraphs-s.measurement_queue} z ${n-s.measurement_paragraphs}). Mianowniki obejmują tylko porównane akapity.` : "";
    const old = data.legacy[chapter-1];
    const short = scope.filter(p => p.gap === "short").length;
    const history = old ? `W v1 do serii mogło wejść ${old[0]} z ${old[1]} zmierzonych akapitów. ` : "";
    const skipped = s.paragraphs - n;
    const gapNote = skipped === short ? `Poniżej 45 słów · ${paragraphs(short)} poza porównaniem.` :
      `Poza porównaniem · ${paragraphs(skipped)}, w tym ${short} poniżej 45 słów z pomiarem.`;
    get("history").textContent = history + (skipped ? gapNote : "");
    get("rule").textContent = `Reguła czterech sygnałów · ${data.rule.slice(0,12)} · próg > ${dec(data.threshold,6)}. Decyzję obliczono przed zaokrągleniem.`;
  }
  const sumWords = rows => rows.reduce((n, p) => n + p.n, 0);
  function strata() {
    const body = get("strata").querySelector("tbody");
    body.replaceChildren();
    for (const [m,label] of [["M2","2 i więcej"],["M1","Jedna"],["M0","Brak"]]) {
      const group = scope.filter(p => !p.gap && p.m === m);
      const n = sumWords(group);
      const tr = tag("tr");
      tr.dataset.m = m;
      const title = tag("th");
      title.scope = "row";
      title.append(tag("b", m), " " + label);
      tr.append(title, tag("td", n ? group.filter(p => p.spans.length).length + " / " + group.length : "—"),
        tag("td",num(n)));
      for (const amount of [group.reduce((v,p) => v+p.v2,0), group.reduce((v,p) => v+sizes(p),0)]) {
        const cell = tag("td");
        if (n) {
          cell.append(tag("small", num(amount)), " ", tag("b", pct(amount,n)));
          const track = tag("div", null, "r-track");
          const bar = tag("div");
          bar.style.width = 100*amount/n + "%";
          track.append(bar);
          cell.append(track);
        } else cell.textContent = "—";
        tr.append(cell);
      }
      tr.append(tag("td", n ? group.filter(p => p.peers > 0 && p.peers < 4).length : "—"));
      body.append(tr);
    }
  }
  function planned() {
    const total = sumWords(scope);
    const limit = Math.floor(total * Number(get("budget").value) / 100);
    const core = get("core").checked;
    const cost = get("cost");
    cost.replaceChildren();
    function take(label, candidates) {
      let spent = 0;
      const ids = new Set();
      for (const p of candidates) {
        if (spent + p.n > limit) break;
        spent += p.n;
        ids.add(p.id);
      }
      const line = tag("div");
      line.append(tag("b",label), tag("strong", num(spent) + " słów"),
        tag("span",pct(spent,total) + " · " + paragraphs(ids.size)));
      cost.append(line);
      return ids;
    }
    const selected = scope.filter(p => !p.gap && p.spans.length && (!core || p.v2));
    const ids = take(core ? "v3.1 · bez rozszerzenia" : "v3.1", selected.sort((a,b) => level(a)-level(b)));
    take("v2",scope.filter(p => p.v2));
    return ids;
  }
  function setChapter(i, target, key="queue") {
    chapter = i;
    const s = data.summary[i];
    scope = data.rows.filter(p => !i || p.chapter === i);
    get("chapter").value = String(i);
    get("all").textContent = i || !data.focus ? "Cała praca" : "Wyniki";
    get("all").hidden = !i && !data.focus;
    get("title").textContent = data.labels[i];
    get("kicker").textContent = "Priorytety lektury" + (i ? "   /   Część " + ordinal(i) + " z " + ordinal(data.labels.length - 1) : "");
    for (const row of get("compare").querySelectorAll("[data-chapter]")) {
      row.classList.toggle("active", Number(row.dataset.chapter) === i);
    }
    if (data.v31) {
      get("kicker").textContent = "Checker v3.1 · " + get("kicker").textContent;
      strata();
    }
    cards(s);
    map(s);
    method(s);
    filter(key, target);
  }
  function refresh(target) {
    const key = get("filter").value;
    queue = scope.filter(p => key === "all" || (key === "gap" ? p.gap :
      key === "queue" ? !p.gap && p.spans.length : has(p, key)));
    if (data.v31) {
      const allowed = planned();
      const m = get("stratum").value, length = get("length").value;
      const constrained = key === "queue" || bands.includes(key);
      queue = queue.filter(p => (!constrained || allowed.has(p.id)) &&
        (m === "any" || m === p.m) &&
        (length === "any" || length === (p.n < 90 ? "short" : p.n < 180 ? "mid" : "long")));
    }
    for (const button of types) {
      const match = button.dataset.kind;
      const n = queue.filter(p => match === "any" || p.heavy === (match === "measurement")).length;
      button.dataset.count = n;
      button.setAttribute("aria-pressed", match === kind);
    }
    if (kind !== "any") queue = queue.filter(p => p.heavy === (kind === "measurement"));
    if (get("order").value === "priority") queue.sort((a,b) => level(a) - level(b));
    for (const b of get("cards").children) b.setAttribute("aria-pressed", b.dataset.key === key);
    const list = get("items");
    list.replaceChildren();
    for (const p of queue) {
      const item = tag("button", null, "r-item");
      item.dataset.pid = p.id;
      const caption = tag("span", null, "r-tags");
      const labels = bands.filter(k => has(p,k));
      for (const k of labels.length ? labels : [primary(p)]) caption.append(badge(k));
      const words = bands.includes(key) ? p.spans.reduce((n,[a,b,k]) => n + (key===k ? b-a : 0), 0) : sizes(p);
      const note = p.spans.length ? `${words}/${p.n} słów` : `${p.n} słów`;
      item.append(tag("b", p.id), caption, tag("small", data.v31 ? p.m + " · " + note : note));
      item.onclick = () => select(p.id);
      list.append(item);
    }
    select(queue.find(p => p.id === target)?.id || queue[0]?.id);
  }
  function select(id) {
    current = id;
    const i = queue.findIndex(p => p.id === id);
    const row = queue[i], evidence = get("evidence");
    evidence.replaceChildren();
    get("progress").textContent = `Przeczytane · ${queue.filter(p => read.has(p.id)).length}/${queue.length}`;
    for (const item of get("items").children) {
      item.setAttribute("aria-pressed", item.dataset.pid === id);
      item.classList.toggle("read", read.has(item.dataset.pid));
      if (item.dataset.pid === id) {
        const list = get("items");
        const top = item.getBoundingClientRect().top - list.getBoundingClientRect().top;
        if (top < 0 || top + item.offsetHeight > list.clientHeight) list.scrollTop += top;
      }
    }
    for (const item of get("map").querySelectorAll("button")) {
      item.setAttribute("aria-pressed", item.dataset.pid === id);
    }
    get("step").hidden = !row;
    if (!row) {
      get("pid").textContent = "Brak akapitów w tym filtrze";
      const all = tag("button", "Pokaż całą narrację →", "link");
      all.onclick = () => filter("all");
      evidence.append(all);
      return;
    }
    get("pid").textContent = id;
    get("index").textContent = (i+1) + " / " + queue.length;
    get("next").disabled = i === queue.length - 1;
    get("prev").disabled = i === 0;
    get("next").onclick = () => select(queue[i+1].id);
    get("prev").onclick = () => select(queue[i-1].id);
    get("done").textContent = read.has(id) ? "✓ Przeczytany" : "Oznacz jako przeczytany";
    get("done").setAttribute("aria-pressed", read.has(id));
    get("done").onclick = () => {
      if (read.has(id)) read.delete(id);
      else read.add(id);
      select(id);
    };
    describe(row, evidence);
  }

  function annotated(row, only=null) {
    const text = tag("div", null, "r-excerpt");
    let index = 0;
    for (const [k,piece] of data.excerpts[row.id]) {
      const span = k ? row.spans[index++] : null;
      const highlight = k && (!only || span === only);
      text.append(highlight ? tag("mark", piece, "band " + k) : document.createTextNode(piece));
    }
    return text;
  }
  function describe(p, container) {
    const tags = tag("div", null, "r-tags");
    for (const [a,b,k] of p.spans) {
      const item = badge(k);
      item.append(document.createTextNode(` · ${a+1}–${b}`));
      tags.append(item);
    }
    if (!p.spans.length) tags.append(badge(primary(p)));
    tags.append(tag("small", `${data.labels[p.chapter]} · ${p.n} słów` +
      (data.v31 ? ` · ${p.m} · wartości pomiarowe: ${p.measurements}` : p.heavy ? " · akapit z pomiarami" : "")));
    container.append(tags);
    const excerpt = data.excerpts?.[p.id];
    if (excerpt) {
      container.append(annotated(p));
    } else if (p.spans.length) {
      const bar = tag("div", null, "r-range");
      for (const [a,b,k] of p.spans) {
        const part = tag("span", null, "band " + k);
        part.style.left = 100 * a/p.n + "%";
        part.style.width = 100 * (b-a)/p.n + "%";
        bar.append(part);
      }
      container.append(bar);
    }
    const hints = tag("div", null, "r-hints");
    const v2 = tag("div"), four = tag("div");
    const origin = p.solo ? (p.windows ? "Akapit i okna" : "Cały akapit") :
      p.windows ? "Tylko okna" : (p.measured ? "Bez wskazania" : "Brak pomiaru");
    v2.append(tag("b", "v2 · " + origin), tag("p",
      (p.priority == null ? "Brak oceny całego akapitu." : `Akapit ${dec(p.priority)} · próg ≥ ${dec(data.cutoff,1)}.`) +
      (p.windows ? ` Okna obejmują ${p.windows} z ${p.n} słów.` : "")));
    four.append(tag("b", "Cztery sygnały · " + (p.gap ? "Brak porównania" : p.flag ? "Powyżej progu" : "Poniżej lub na progu")),
      tag("p", p.gap ? gaps[p.gap] : `Wynik ${dec(p.score)} · próg > ${dec(data.threshold)}.`));
    if (data.v31) {
      const peers = ["Brak grupy odniesienia dla akapitu.", "Szersza grupa · wszystkie akapity.",
        "Szersza grupa · zgodna pozycja w sekcji.", "Szersza grupa · zgodna pozycja i długość.",
        "Pełna grupa · pozycja, długość i typ tekstu według v2."];
      v2.append(tag("p", peers[p.peers]));
    }
    hints.append(v2, four);
    container.append(hints);
    for (const run of p.runs || []) {
      const passage = tag("details", null, "r-signals");
      passage.append(tag("summary", `Ciągły zakres v2 · ${run[0]}–${run[1]} · ${num(run[2])} słów`));
      const first = scope.findIndex(r => r.id === run[0]);
      const last = scope.findIndex(r => r.id === run[1]);
      for (const part of scope.slice(first, last+1)) {
        // The first paragraph contributes its tail. The last contributes its head.
        // Another v2 span in either paragraph belongs to a different passage.
        const spans = part.spans.filter(t => t[2] !== "additional");
        const span = part.id === run[0] ? spans[spans.length-1] : spans[0];
        passage.append(tag("p", part.id + " · v2 · " + (span[0]+1) + "–" + span[1], "r-run"));
        if (data.excerpts?.[part.id]) passage.append(annotated(part, span));
      }
      container.append(passage);
    }
    if (!p.gap) {
      const details = tag("details", null, "r-signals");
      details.append(tag("summary", "Jak cztery sygnały złożyły się na wynik?"));
      const table = tag("table"), heading = tag("tr");
      for (const col of ["Sygnał","Pomiar","Wkład"]) heading.append(tag("th", col));
      table.append(heading);
      for (const [k, label] of Object.entries(features)) {
        const line = tag("tr");
        const val = dec(p.values[k]) + (k === "top10_rate" ? "%" : "");
        line.append(tag("td", label), tag("td", val), tag("td", signed(p.terms[k])));
        table.append(line);
      }
      details.append(table, tag("p", `Suma wkładów i stałej (${signed(data.intercept)}) daje ${dec(p.score,6)}. Dodatni wkład zwiększa wynik, ujemny go zmniejsza. Wartości w tabeli zaokrąglono.`));
      container.append(details);
    }
  }
  data.labels.forEach((_, i) => {
    const option = tag("option", chapterName(i));
    option.value = String(i);
    get("chapter").append(option);
  });
  get("chapter").onchange = e => setChapter(Number(e.target.value));
  get("all").onclick = () => setChapter(chapter ? 0 : data.focus);
  for (const button of types) {
    button.onclick = () => {
      kind = button.dataset.kind;
      refresh(current);
    };
  }
  if (data.v31) {
    for (const id of ["budget","core","stratum","length"]) {
      get(id).onchange = () => refresh(current);
    }
  }
  get("filter").onchange = () => filter(get("filter").value);
  get("order").onchange = () => refresh(current);
  for (const tr of get("compare").querySelectorAll("[data-chapter]")) {
    tr.onclick = () => {
      setChapter(Number(tr.dataset.chapter));
      get("chapter").focus({preventScroll:true});
      document.getElementById("reading").scrollIntoView();
    };
  }
  function navigate() {
    const hash = location.hash.slice(1);
    const target = data.rows.find(p => p.id === hash);
    if (target) {
      setChapter(target.chapter, target.id, !target.spans.length ? "all" : target.gap ? "outside" : "queue");
    } else if (hash === "all" || hash === "wyniki") {
      setChapter(hash === "all" ? 0 : data.focus);
    } else if (chapter == null) setChapter(data.focus);
  }
  navigate();
  addEventListener("hashchange", navigate);
})();
