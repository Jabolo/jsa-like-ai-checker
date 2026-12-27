(() => {
  "use strict";
  const get = id => document.getElementById(id);
  const data = JSON.parse(get("data").textContent);
  const names = {high:"Wysoki", contextual:"Kontekstowy", additional:"Dodatkowy", outside:"Poza porównaniem", join:"Połączony fragment"};
  const number = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g,"\u00a0");
  const ratio = (x,n) => n ? (100*x/n).toFixed(1).replace(".",",")+"%" : "—";
  const node = (el,label,cls) => {
    const item = document.createElement(el);
    if (label != null) item.textContent = label;
    if (cls) item.className = cls;
    return item;
  };
  const sum = (rows,fn) => rows.reduce((a,r)=>a+fn(r),0);
  const tally = (rows,key) => sum(rows,r=>r[key]);
  const chapter = get("chapter");
  chapter.add(new Option("Cała praca","all"));
  for (const [k,v] of Object.entries(names)) get("legend").append(node("span",v,k));
  // Overlay spans by word. A single word contributes at most once to each cumulative total.
  function prepare(p) {
    const mask = Array(p.n).fill(null);
    const overlay = spans => {
      for (const [a,b,band] of spans) {
        for (let i=a; i<b; i++) {
          // The private reader keeps the baseline colour on ties.
          // The map marks the complete contextual passage in violet.
          if (!mask[i] || !band) mask[i]=band||"join";
        }
      }
      return mask.filter(Boolean).length;
    };
    p.base = overlay(p.old);
    p.again = overlay(p.fresh);
    p.count = overlay(p.context);
    p.ranges = [];
    for (let a=0,b; a<mask.length; a=b) {
      b=a+1;
      while (b<mask.length && mask[a]===mask[b]) b++;
      if (mask[a]) p.ranges.push([a,b,mask[a]]);
    }
  }
  data.chapters.forEach((c,i)=>{
    chapter.add(new Option(String(i+1).padStart(2,"0")+" · "+c.label,String(i)));
    c.rows.forEach(prepare);
  });
  chapter.value = data.chapters[data.focus] ? String(data.focus) : "all";
  let scope, targets, current;
  function showPosition() {
    get("position").textContent = (current+1)+" / "+targets.length;
    get("prev").disabled = current<=0;
    get("next").disabled = current+1>=targets.length;
  }
  function go(p) {
    current=targets.indexOf(p);
    showPosition();
    const item=get("para-"+p.id);
    item.focus({preventScroll:true});
    item.scrollIntoView({block:"start"});
  }
  function draw(track,p,offset,n,interactive) {
    for (const [a,b,k] of p.ranges) {
      const segment=node(interactive?"button":"span",null,k);
      segment.style.left=100*(offset+a)/n+"%";
      segment.style.width=100*(b-a)/n+"%";
      segment.title=p.id+" · "+names[k]+" · "+(b-a)+" sł.";
      if (interactive) {
        segment.setAttribute("aria-label",segment.title);
        segment.onclick=()=>go(p);
      }
      track.append(segment);
    }
  }
  function read() {
    current=-1;
    showPosition();
    get("readerTitle").textContent=data.private?"Tekst pracy":"Akapity bez tekstu";
    const reader=get("reader");
    reader.replaceChildren();
    for (const c of scope) {
      const rows=c.rows.filter(p=>!get("only").checked || p.count);
      if (scope.length>1 && rows.length) reader.append(node("h3",c.label));
      for (const p of rows) {
        const item=node("article");
        item.tabIndex=-1;
        item.id="para-"+p.id;
        const meta=node("div",null,"meta tools");
        meta.append(node("strong",p.id),node("span",p.m),node("span",p.count+" / "+p.n+" sł."));
        const labels = new Set([...p.old,...p.fresh].map(span=>span[2]));
        if (p.context.length) labels.add("join");
        for (const k of labels) meta.append(node("b",names[k],k));
        if (p.combined && !p.eligible) meta.append(node("span","Ocena w połączeniu"));
        if (!p.combined && !p.eligible) meta.append(node("span","Brak oceny czterech sygnałów"));
        item.append(meta);
        if (data.private && p.parts) {
          const text=node("p");
          for (const [s,k,join] of p.parts) {
            if (k || join) {
              const mark=node("mark",s,[k,join?"join":null].filter(Boolean).join(" "));
              mark.title=[names[k],join?names.join:null].filter(Boolean).join(" · ");
              text.append(mark);
            } else text.append(s);
          }
          item.append(text);
        } else {
          const strip=node("div",null,"strip");
          draw(strip,p,0,p.n,false);
          item.append(strip);
        }
        reader.append(item);
      }
    }
    if (!reader.children.length) reader.append(node("p","Brak akapitów w tym widoku."));
  }
  function refresh() {
    scope=chapter.value==="all"?data.chapters:[data.chapters[Number(chapter.value)]];
    get("title").textContent=chapter.value==="all"?"Cała praca":scope[0].label;
    const rows=scope.flatMap(c=>c.rows);
    targets=rows.filter(p=>p.count);
    const n=tally(rows,"n"), total=tally(rows,"count");
    const base=tally(rows,"base"), again=tally(rows,"again");
    get("total").textContent=ratio(total,n);
    get("words").textContent=number(total)+" / "+number(n)+" słów";
    get("baseline").textContent=number(base);
    get("fresh").textContent="+"+number(again-base);
    get("added").textContent="+"+number(total-again);
    get("counts").textContent="Akapity ze wskazaniami · "+targets.length+" / "+rows.length;
    const covered = sum(rows,p=>(p.eligible || p.combined)?p.n:0);
    const measured = sum(rows,p=>p.measured?p.n:0);
    get("coverage").textContent=number(covered)+" · "+ratio(covered,n);
    get("measured").textContent=number(measured)+" · "+ratio(measured,n);
    const short=rows.filter(p=>p.short);
    get("short").textContent="Krótkie akapity ocenione łącznie z sąsiednimi · "+short.filter(p=>p.combined).length+" / "+short.length;
    get("separate").textContent="Samodzielnie · "+ratio(sum(rows,p=>p.eligible?p.n:0),n)+" · Bez oceny czterech sygnałów · "+number(n-covered)+" sł.";
    const map=get("map");
    map.replaceChildren();
    let offset=0;
    for (const p of rows) {
      draw(map,p,offset,n,true);
      offset+=p.n;
    }
    const body=get("strata").tBodies[0];
    body.replaceChildren();
    for (const [key,label] of [["M2","2 i więcej"],["M1","jedna"],["M0","brak"]]) {
      const group=rows.filter(p=>p.m===key);
      const marked=tally(group,"count"), size=tally(group,"n");
      const tr=body.insertRow();
      for (const value of [key+" · "+label,group.filter(p=>p.count).length+" / "+group.length,
                           number(marked)+" / "+number(size),ratio(marked,size)]) tr.insertCell().textContent=value;
    }
    read();
  }
  get("prev").onclick=()=>go(targets[current-1]);
  get("next").onclick=()=>go(targets[current+1]);
  get("only").onchange=read;
  chapter.onchange=refresh;
  refresh();
})();
