/* Read two same-origin snapshots. Search, filters and pagination run entirely in this page. */
(() => {
  "use strict";
  const el = id => document.getElementById(id);
  const github = "https://github.com/walidboulanouar/freefall/";
  const skyuse = "https://github.com/adrianweidig/sky_use/blob/main/";
  const stateNames = { OPEN:"stateOpen", CLOSED:"stateClosed", MERGED:"stateMerged", EARLIER:"stateEarlier", REF_ONLY:"stateRef" };
  const names = {mac:"macOS",python:"Python",rust:"Rust",windows:"Windows",linux:"Linux",ci:"CI",wire:"Protocol", live:"Live",ui:"UI"};
  const lang = () => el("lang").value;
  const text = key => window.SKY_LANG[lang()]?.[key] || window.SKY_LANG.en[key] || key;
  const number = n => new Intl.NumberFormat(lang()).format(n);
  const normalize = s => String(s).normalize("NFKC").toLowerCase().trim();
  const name = key => names[key] || key.charAt(0).toUpperCase()+key.slice(1);
  const batch = 25;
  let prs = [], issues = [], page = 0, pulls = false;
  function node(tag, label, cls) {
    const n = document.createElement(tag);
    if (label !== undefined) n.textContent = label;
    if (cls) n.className = cls;
    return n;
  }
  function link(label,url) {
    const n = node("a",label);
    n.href = url;
    return n;
  }
  function appear(values) {
    return [...new Set(values)].sort();
  }
  function options(id,values,render) {
    const select = el(id);
    const prior = select.value;
    select.replaceChildren(new Option(text("any"),""),...values.map(v=>new Option(render(v),v)));
    if (values.includes(prior)) select.value = prior;
  }
  function heading() {
    el("issueTotal").textContent = number(issues.length);
    el("prTotal").textContent = number(new Set(prs.map(r=>r.id)).size);
    el("mergeTotal").textContent = number(prs.length);
    el("view-issues").setAttribute("aria-pressed",String(!pulls));
    el("view-pr").setAttribute("aria-pressed",String(pulls));
    el("evidence-filter").hidden = pulls;
    el("caveat").dataset.t = pulls ? "untrustedInfo" : "limitsReview";
    el("caveat").textContent = text(el("caveat").dataset.t);
    const list = pulls ? prs : issues;
    options("state",appear(list.map(r=>r.state)),s=>text(stateNames[s]));
    options("area",appear(list.flatMap(r=>r.areas)),name);
    const counts = new Map();
    for (const issue of issues) counts.set(issue.status,(counts.get(issue.status) || 0) + 1);
    options("kind",appear(issues.map(r=>r.status)),s=>text(s)+" ("+number(counts.get(s))+")");
  }
  function line(container,key,...elements) {
    if (!elements.length) return;
    const block = node("div",undefined,"detail-line");
    block.append(node("b",text(key)));
    const values = node("div");
    values.append(...elements);
    block.append(values);
    container.append(block);
  }
  function related(ids,type) {
    return ids.map(id=>link("#"+id,github+type+"/"+id));
  }
  function evidence(paths) {
    return paths.map(p=>link(p.split("/").pop(),skyuse+p.split("/").map(encodeURIComponent).join("/")));
  }
  function record(r) {
    const entry = node("details");
    const header = node("summary");
    const title = node("strong",pulls ? (r.areas.map(name).join(" · ") || text("pulls")) : r.feature);
    title.lang = "en";
    header.append(node("span","#"+r.id,"id"),title,
      node("span",text(stateNames[r.state])+(r.draft ? " · "+text("draft") : ""),"status"),
      node("span",pulls ? r.head.slice(0,10) : text(r.status),pulls ? "oid" : "status "+r.status));
    const details = node("div",undefined,"detail");
    const origin = (pulls ? "pull/" : "issues/")+r.id;
    line(details,"sourceRef",link("Freefall #"+r.id,github+origin));
    if (pulls) {
      line(details,"sourceHead",link(r.head,github+"commit/"+r.head));
      line(details,"imported",node("code",r.merge));
      line(details,"files",node("span",number(r.files)));
      if (r.conflicts) line(details,"conflict",node("span",number(r.conflicts)));
      line(details,"issueLink",...related(r.closes,"issues"));
    } else {
      const expected = node("p",r.criterion);
      expected.lang = "en";
      details.append(expected);
      if (r.note) {
        const note = node("p",r.note);
        note.lang = "en";
        details.append(note);
      }
      line(details,"check",...evidence(r.files));
      line(details,"testsLink",...evidence(r.tests));
      line(details,"possible",...related(r.pulls,"pull"));
    }
    entry.append(header,details);
    return entry;
  }
  function search() {
    const state = el("state").value, area = el("area").value, kind = el("kind").value;
    const q = normalize(el("query").value);
    const num = /^#?\d+$/.test(q) ? Number(q.replace("#","")) : null;
    const results = (pulls ? prs : issues).filter(r =>
      (!state || r.state === state) && (!area || r.areas.includes(area)) &&
      (pulls || !kind || r.status === kind) &&
      (num === null ? (!q || r.key.includes(q)) : r.id === num));
    const pages = Math.ceil(results.length / batch);
    page = Math.max(0,Math.min(pages-1,page));
    el("count").textContent = results.length ?
      text("hits")+" "+number(results.length)+"  ·  "+text("lastPage")+" "+number(page+1)+" / "+number(pages) :
      text("noResults");
    el("prev").disabled = page === 0;
    el("next-batch").disabled = page + 1 >= pages;
    el("records").replaceChildren(...results.slice(page*batch,(page+1)*batch).map(record));
  }
  function clear(mode) {
    pulls = mode;
    page = 0;
    for (const id of ["query","area","kind","state"]) el(id).value = "";
    heading();
    search();
  }
  async function snapshot(file) {
    const r = await fetch("data/"+file+".json",{credentials:"omit",redirect:"error"});
    if (!r.ok) throw new Error("Missing file");
    const value = await r.json();
    if (value.schema !== 1) throw new Error("Unsupported format");
    return value;
  }
  async function start() {
    const [log,coverage] = await Promise.all([snapshot("freefall-import"),snapshot("freefall-coverage")]);
    if (log.tip !== coverage.tip || log.base !== coverage.base ||
        Object.keys(log.issues).length !== coverage.issues.length) throw new Error("Snapshots differ");
    const links = new Map();
    prs = log.merges.map(r => {
      for (const issue of r.closes) {
        if (!links.has(issue)) links.set(issue,new Set());
        links.get(issue).add(r.id);
      }
      return {...r,key:normalize([r.head,r.merge,r.tree,...r.areas].join(" "))};
    }).sort((a,b)=>b.id-a.id);
    issues = coverage.issues.map(r=>{
      const state = log.issues[r.id];
      const areas = [r.area.toLowerCase()];
      const key = normalize([r.feature,r.criterion,r.note,r.area,...r.files,...r.tests].join(" "));
      return {...r,state,key,areas,pulls:[...(links.get(r.id) || [])]};
    }).sort((a,b)=>a.id-b.id);
    const params = new URL(location.href).searchParams;
    pulls = params.get("view")==="pr";
    el("query").value = (params.get("q") || "").slice(0,96);
    el("view-pr").addEventListener("click",()=>clear(true));
    el("view-issues").addEventListener("click",()=>clear(false));
    el("clear").addEventListener("click",()=>clear(pulls));
    for (const id of ["area","state","kind","query"]) {
      el(id).addEventListener("input",()=>{page=0;search()});
    }
    el("next-batch").addEventListener("click",()=>{page++;search()});
    el("prev").addEventListener("click",()=>{page--;search()});
    document.addEventListener("sky-language",()=>{heading();search()});
    heading(); search(); el("load-error").hidden = true;
  }
  start().catch(()=>{el("load-error").hidden=false});
})();
