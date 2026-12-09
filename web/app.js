// Ata: a local window onto the second brain. No build step, no dependencies.
"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const app = $("#app");

// ------------------------------------------------------------------ helpers

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Ata": "1" }, body: JSON.stringify(body),
  };
  const res = await fetch("/api/" + path, opts);
  const data = await res.json().catch(() => ({ error: T("invalid response") }));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function toast(msg, error = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "show" + (error ? " error" : "");
  clearTimeout(t._h);
  t._h = setTimeout(() => (t.className = ""), error ? 6000 : 2500);
}

function fmtDate(iso) {
  if (!iso) return "";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const same = y === new Date().getFullYear();
  return new Date(y, m - 1, d).toLocaleDateString(LOCALE, same ? { day: "numeric", month: "short" }
    : { day: "numeric", month: "short", year: "numeric" }).replace(/\.(?=\s|$)/g, "").replace(/ de /g, " ");
}
function ago(iso) {
  if (!iso) return T("never");
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(iso.slice(0, 10) + "T00:00").getTime()) / 864e5);
  if (days <= 0) return T("today");
  if (days === 1) return T("yesterday");
  if (days < 14) return T("{n} days ago", { n: days });
  if (days < 60) return T("{n} weeks ago", { n: Math.round(days / 7) });
  return T("{n} months ago", { n: Math.round(days / 30) });
}
const clock = (t) => {
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0");
};
const isOwner = (who, owner) => who === "Me" || (owner && who.toLowerCase() === owner.toLowerCase());

// The files name things in English ("Me", "Speaker 2", "## Summary", type "team"); the
// window shows them in its own language.
const speakerLabel = (w) => w === "Me" ? T("Me") : w === "Others" ? T("Others")
  : String(w).replace(/^Speaker (\d+)$/, (_, n) => T("Speaker {n}", { n }));
const SECTIONS = ["Summary", "Decisions", "Action items", "Topics"];
const sectionLabel = (k) => ({ "Summary": T("Summary"), "Decisions": T("Decisions"),
  "Action items": T("Action items"), "Topics": T("Topics") })[k] || k;
const typeLabel = (k) => ({ "1:1": "1:1", team: T("team"), client: T("client"),
  interview: T("interview"), other: T("other") })[k] || k;

// A deliberately small Markdown renderer for what ata writes: headings, lists,
// bold/italic, inline code, links and [[wikilinks]] into the app's own routes.
function inline(s) {
  return esc(s)
    .replace(/\[\[(meetings|people)\/([^|\]]+)\|([^\]]*)\]\]/g, (_, kind, target, label) =>
      `<a href="#/${kind === "meetings" ? "reuniao" : "pessoa"}/${encodeURIComponent(target)}">${label}</a>`)
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*])\*([^*]+)\*/g, "$1<i>$2</i>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}
function md(text) {
  const out = [];
  let list = false, para = [];
  const flush = () => {
    if (para.length) out.push(`<p>${inline(para.join(" "))}</p>`);
    para = [];
  };
  for (const raw of String(text || "").replace(/<!--[\s\S]*?-->/g, "").split("\n")) {
    const line = raw.trimEnd();
    const h = line.match(/^(#{1,4}) (.*)/);
    const li = line.match(/^\s*[-*] (\[( |x|X)\] )?(.*)/);
    if (!li && list) { out.push("</ul>"); list = false; }
    if (h) { flush(); const n = Math.min(h[1].length + 1, 4); out.push(`<h${n}>${inline(h[2])}</h${n}>`); }
    else if (li) {
      flush();
      if (!list) { out.push("<ul>"); list = true; }
      const box = li[1] ? (li[2] === " " ? "☐ " : "☑ ") : "";
      out.push(`<li>${box}${inline(li[3])}</li>`);
    } else if (!line.trim()) flush();
    else para.push(line);
  }
  flush();
  if (list) out.push("</ul>");
  return `<div class="md">${out.join("")}</div>`;
}

function busy(btn, label) {
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span>${esc(label)}`;
  return () => { btn.disabled = false; btn.innerHTML = old; };
}

let state = { owner: "" };
// the "Perguntar" conversation survives moving around the window (not a reload)
let chat = { session: null, turns: [], draft: "", saved: {} };

// The LLM proposes things to record as ```ata-commitment {json}``` / ```ata-note {json}``` blocks
// (```ata-compromisso``` / ```ata-nota``` with Portuguese keys before).
function splitActions(answer) {
  const actions = [];
  const text = answer.replace(/```ata-(commitment|note|compromisso|nota)\s*\n([\s\S]*?)```/g, (_, kind, body) => {
    try {
      const a = JSON.parse(body);
      actions.push(kind === "commitment" || kind === "compromisso"
        ? { kind: "compromisso", quem: a.who ?? a.quem, o_que: a.what ?? a.o_que, ate: a.due ?? a.ate, detalhes: a.details ?? a.detalhes }
        : { kind: "nota", pessoa: a.person ?? a.pessoa, texto: a.text ?? a.texto });
    } catch { /* malformed: drop it */ }
    return "";
  }).trim();
  return { text, actions };
}

function actionCard(a, key) {
  if (chat.saved[key]) return `<div class="action card saved" data-key="${key}"><span class="chip ok">✓</span> ${chat.saved[key]}</div>`;
  const field = (name, label, value, attrs = "") =>
    `<label><span class="muted small">${label}</span><input type="text" name="${name}" value="${esc(value ?? "")}" ${attrs}></label>`;
  if (a.kind === "compromisso") {
    return `<div class="action card" data-key="${key}"><b>${T("Record this commitment?")}</b>
      <div class="fields">${field("quem", T("Who"), a.quem)}${field("ate", T("Due"), a.ate === "null" ? "" : a.ate, `placeholder="${T("YYYY-MM-DD")}"`)}</div>
      <label><span class="muted small">${T("What")}</span><textarea name="o_que" rows="2">${esc(a.o_que)}</textarea></label>
      <label><span class="muted small">${T("Details")}</span><textarea name="detalhes" rows="3">${esc(a.detalhes || "")}</textarea></label>
      <div class="row"><span class="spacer"></span><button class="btn primary" data-act="compromisso">${T("Record")}</button></div></div>`;
  }
  return `<div class="action card" data-key="${key}"><b>${T("Save to the person's notes?")}</b>
    <div class="fields">${field("pessoa", T("Person"), a.pessoa)}</div>
    <label><span class="muted small">${T("Note")}</span><textarea name="texto" rows="3">${esc(a.texto)}</textarea></label>
    <div class="row"><span class="spacer"></span><button class="btn primary" data-act="nota">${T("Save")}</button></div></div>`;
}
window.addEventListener("dragover", (ev) => ev.preventDefault());
window.addEventListener("drop", (ev) => ev.preventDefault());

// "Inês" from a meeting and "Inês Souza" already in the brain: ask once, then fold
// the short page into the full one (the short name stays as an alias).
function sameQuestions(list) {
  const who = (p) => `${esc(p.papel || "")}${p.papel ? " · " : ""}${Tn(p.reunioes, "{n} meeting", "{n} meetings")}`;
  return list.map((d) => `<div class="card same" data-de="${esc(d.pessoa.slug)}">
    <div><a href="#/pessoa/${encodeURIComponent(d.pessoa.slug)}" class="name">${esc(d.pessoa.nome)}</a>
      <span class="muted small">· ${who(d.pessoa)}${d.pessoa.ultima ? ", " + esc(T("the last “{title}” {when}", { title: d.pessoa.ultima.titulo, when: ago(d.pessoa.ultima.date) })) : ""}</span></div>
    ${d.candidatos.map((c) => `<div class="row same-row">
      <span>${T("is it")} <a href="#/pessoa/${encodeURIComponent(c.slug)}"><b>${esc(c.nome)}</b></a>
        <span class="muted small">(${who(c)})</span>?${c.motivo ? ` <span class="chip">${esc(c.motivo)}</span>` : ""}</span><span class="spacer"></span>
      <button class="btn primary" data-sim="${esc(c.slug)}">${T("Yes, merge")}</button>
      <button class="btn" data-nao="${esc(c.slug)}">${T("No")}</button></div>`).join("")}
  </div>`).join("");
}

function bindSame(el, list, after) {
  el.onclick = async (e) => {
    const b = e.target.closest("button[data-sim], button[data-nao]");
    if (!b) return;
    const de = b.closest("[data-de]").dataset.de;
    const d = list.find((x) => x.pessoa.slug === de);
    const c = d.candidatos.find((x) => x.slug === (b.dataset.sim || b.dataset.nao));
    b.disabled = true;
    try {
      if (b.dataset.sim) {
        await api("people/juntar", { de, para: c.slug });
        toast(T("{a} merged into {b}; “{a}” stays as another name", { a: d.pessoa.nome, b: c.nome }));
      } else {
        await api("people/distintos", { a: de, b: c.slug });
        toast(T("Ok, {a} and {b} are different people", { a: d.pessoa.nome, b: c.nome }));
      }
      refreshReviewCount();
      after(b.dataset.sim ? { de, para: c.slug } : null);
    } catch (err) { toast(err.message, true); b.disabled = false; }
  };
}

function refreshReviewCount() {
  api("rever/total").then((r) => ($("#nav-rever").textContent = r.total || ""), () => {});
}

// ------------------------------------------------------------------ views

const views = {
  async equipa() {
    const o = await api("overview");
    state.owner = o.owner;
    $("#brain-path").textContent = o.brain;
    $("#nav-abertos").textContent = o.abertos || "";
    let view = pref("ata.peopleView") || (o.team.length > 24 ? "lista" : "cartoes"), q = "";
    const cards = (list) => view === "lista"
      ? `<div class="list people-list">${list.map((p) => `
        <a class="item" href="#/pessoa/${encodeURIComponent(p.slug)}">
          <span class="body"><span class="title">${esc(p.nome)}</span>
            <span class="muted small">${esc(p.papel || "")}</span></span>
          ${p.sinais.map((s) => `<span class="chip warn">${esc(s)}</span>`).join(" ")}
          ${p.abertos ? `<span class="chip accent">${T("{n} open", { n: p.abertos })}</span>` : ""}
          <span class="muted small when">${ago(p.ultima_reuniao)}</span>
        </a>`).join("")}</div>`
      : `<div class="cards">${list.map((p) => `
      <a class="card" href="#/pessoa/${encodeURIComponent(p.slug)}">
        <div class="row"><span class="name">${esc(p.nome)}</span><span class="spacer"></span>
          ${p.abertos ? `<span class="chip accent">${T("{n} open", { n: p.abertos })}</span>` : ""}</div>
        <div class="muted small">${esc(p.papel || "")}${p.papel ? " · " : ""}${T("last meeting {when}", { when: ago(p.ultima_reuniao) })}</div>
        ${p.sinais.map((s) => `<span class="chip warn">${esc(s)}</span>`).join(" ")}
        ${p.recente.length ? `<ul>${p.recente.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
      </a>`).join("")}</div>`;
    const fold = (x) => String(x || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const teamsOf = new Map();
    for (const t of o.times) for (const m of t.membros) if (m.slug) (teamsOf.get(m.slug) || teamsOf.set(m.slug, []).get(m.slug)).push(t.nome);
    const matches = (p) => !q || fold([p.nome, p.papel, ...(p.aliases || []), ...(teamsOf.get(p.slug) || [])].join(" ")).includes(q);
    const renderPeople = () => {
      const shown = o.team.filter(matches);
      if (!shown.length) return ($("#people").innerHTML = `<div class="empty">${esc(T("No one matches “{q}”.", { q: $("#people-filter").value }))}</div>`);
      // while filtering, one flat list: the team headings would only split a handful of results
      if (q || !o.times.length) return ($("#people").innerHTML = `<h2>${q ? Tn(shown.length, "{n} person", "{n} people") : T("People")}</h2>${cards(shown)}`);
      const inTeam = new Set(o.times.flatMap((t) => t.membros.map((m) => m.slug)));
      const rest = shown.filter((p) => !inTeam.has(p.slug));
      $("#people").innerHTML = o.times.map((t) => {
        const slugs = new Set(t.membros.map((m) => m.slug).filter(Boolean));
        const ps = shown.filter((p) => slugs.has(p.slug));
        return `<details class="group" open><summary><h2><a href="#/time/${encodeURIComponent(t.slug)}" class="team-link">${esc(t.nome)}</a>
          <span class="muted small">${Tn(ps.length, "{n} person", "{n} people")}${t.abertos ? " · " + T("{n} open", { n: t.abertos }) : ""}</span></h2></summary>
          ${ps.length ? cards(ps) : `<p class="muted small">${T("No members.")} <a href="#/time/${encodeURIComponent(t.slug)}">${T("Add →")}</a></p>`}</details>`;
      }).join("") + (rest.length ? `<details class="group" open><summary><h2>${T("No team")} <span class="muted small">${rest.length}</span></h2></summary>${cards(rest)}</details>` : "");
    };
    const teamCount = o.times.length ? `<a class="card stat" href="#/times" style="text-decoration:none"><b>${o.times.length}</b><span>${Tn(o.times.length, "team", "teams")}</span></a>` : "";
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles"><h1>${T("People")}</h1>
        <div class="muted">${o.owner ? esc(T("The people {owner} talks to, from what the meetings left.", { owner: o.owner }))
          : T("The people you talk to, from what the meetings left.")}</div></div>
        <button class="btn" id="add-person">${T("+ Person")}</button></div>
      <div class="stats">
        <a class="card stat" href="#/compromissos" style="text-decoration:none"><b>${o.abertos}</b><span>${Tn(o.abertos, "open commitment", "open commitments")}</span></a>
        <a class="card stat" href="#/compromissos" style="text-decoration:none"><b style="color:${o.atrasados ? "var(--danger)" : "inherit"}">${o.atrasados}</b><span>${T("overdue")}</span></a>
        <div class="card stat"><b>${o.team.length}</b><span>${Tn(o.team.length, "person", "people")}</span></div>
        ${teamCount}
      </div>
      <div id="same"></div>
      ${!o.team.length ? `<h2>${T("People")}</h2><div class="empty">${T("No people yet. They show up by themselves after meetings, or add them with “+ Person”.")}</div>` : `
        <div class="row people-bar">
          <input type="search" id="people-filter" placeholder="${esc(T("Filter {n} people by name, role or team…", { n: o.team.length }))}" autocomplete="off">
          <div class="tabs" id="people-view">${[["cartoes", T("Cards")], ["lista", T("List")]].map(([v, l]) =>
            `<button data-v="${v}" class="${v === view ? "on" : ""}">${l}</button>`).join("")}</div>
        </div>
        <div id="people"></div>`}
      <h2>${T("Recent meetings")}</h2>
      ${meetingList(o.reunioes)}
      <p><a href="#/reunioes" class="muted small">${T("See all →")}</a></p>
    </div>`;
    api("rever/total").then((r) => {
      $("#nav-rever").textContent = r.total || "";
      if (r.total && $("#same")) $("#same").innerHTML = `<a class="card review-banner" href="#/rever">
        <b>${Tn(r.total, "{n} thing to review", "{n} things to review")}</b>
        <span class="muted small">${T("unnamed voices, repeated people, commitments that look done… One click each.")}</span>
        <span class="spacer"></span><span>${T("Review →")}</span></a>`;
    }).catch(() => {});
    if ($("#people")) {
      renderPeople();
      const filter = $("#people-filter");
      filter.oninput = () => { q = fold(filter.value.trim()); renderPeople(); };
      filter.onkeydown = (e) => {
        if (e.key === "Enter") { const first = $("#people a[href^='#/pessoa/']"); if (first) location.hash = first.getAttribute("href"); }
        if (e.key === "Escape") { filter.value = ""; filter.oninput(); }
      };
      $("#people-view").onclick = (e) => {
        const b = e.target.closest("button");
        if (!b) return;
        view = b.dataset.v;
        pref("ata.peopleView", view);
        $("#people-view").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        renderPeople();
      };
    }
    $("#add-person").onclick = async () => {
      const nome = prompt(T("The person's name:"));
      if (!nome) return;
      try { const r = await api("people/add", { nome }); location.hash = "#/pessoa/" + r.slug; }
      catch (e) { toast(e.message, true); }
    };
  },

  async rever() {
    const r = await api("rever");
    const y = window.scrollY;
    $("#nav-rever").textContent = r.total || "";
    const sec = (title, hint, body) => `<section class="review"><h2>${title}</h2>${hint ? `<p class="muted small hint">${hint}</p>` : ""}${body}</section>`;
    const when = (d) => d ? fmtDate(String(d).slice(0, 10)) : "";
    const meetingLink = (stem, titulo) => stem ? `<a href="#/reuniao/${encodeURIComponent(stem)}">${esc(titulo || T("meeting"))}</a>` : "";
    const parts = [];
    if (r.vozes.length) parts.push(sec(`${T("Unidentified voices")} <span class="muted small">${r.vozes.reduce((n, v) => n + v.falantes.length, 0)}</span>`,
      T("Say whose each voice is: Ata learns it for the next meetings and hands them what “Speaker N” agreed to do. The suggested names come from the invite and the participants."),
      r.vozes.map((v) => `<div class="card review-card" data-voices="${esc(v.stem)}">
        <div class="row"><b>${meetingLink(v.stem, v.titulo)}</b><span class="muted small">${when(v.data)}</span>
          ${v.compromissos ? `<span class="chip accent">${Tn(v.compromissos, "{n} commitment without an owner", "{n} commitments without an owner")}</span>` : ""}</div>
        ${v.falantes.map((f) => `<div class="voice-row" data-label="${esc(f.label)}">
          <div class="row"><b class="voice-label">${esc(speakerLabel(f.label))}</b>${sourceChip(f.source)}
            <a class="muted small" href="#/reuniao/${encodeURIComponent(v.stem)}?t=${f.t}" title="${T("Listen")}">▶ ${T("listen")}</a></div>
          <div class="muted small quote">“${esc(f.amostra)}”</div>
          <div class="row"><input type="text" list="rever-people" placeholder="${T("Who is it?")}" value="${f.source === "guessed" || f.source === "calendar" ? esc(f.label) : ""}">
            ${v.sugestoes.map((n) => `<button class="chip pick" data-pick="${esc(n)}">${esc(n)}</button>`).join("")}</div>
        </div>`).join("")}
        <div class="row actions"><span class="spacer"></span>
          <button class="btn link" data-act="ignorar" data-key="voices:${esc(v.stem)}">${T("Doesn't matter")}</button>
          <button class="btn primary" data-act="vozes">${T("Save names")}</button></div>
      </div>`).join("")));
    if (r.duplicados.length) parts.push(sec(`${T("The same person?")} <span class="muted small">${r.duplicados.length}</span>`,
      T("Merging moves meetings, notes, documents and commitments to one page, and the other name stays as an alias."),
      `<div class="same-list" id="rever-same">${sameQuestions(r.duplicados)}</div>`));
    if (r.feitos.length) parts.push(sec(`${T("Look done")} <span class="muted small">${r.feitos.length}</span>`,
      T("A later meeting talked about these as already done."),
      r.feitos.map((c) => `<div class="card review-card row" data-id="${esc(c.id)}">
        <div class="body"><b>${esc(speakerLabel(c.pessoa || c.who))}</b>: ${esc(c.what)}
          <div class="muted small quote">“${esc(c.evidencia)}” · ${meetingLink(c.fonte, T("in the meeting"))}</div></div>
        <button class="btn link" data-act="ignorar" data-key="done:${esc(c.id)}">${T("Not yet")}</button>
        <button class="btn primary" data-act="feito">${T("Mark done")}</button></div>`).join("")));
    if (r.atrasados.length) parts.push(sec(`${T("Overdue")} <span class="muted small">${r.atrasados.length}</span>`,
      T("Done, one more week, or no longer worth it."),
      r.atrasados.map((c) => `<div class="card review-card row" data-id="${esc(c.id)}">
        <div class="body"><b>${esc(speakerLabel(c.pessoa || c.who))}</b>: ${esc(c.what)}
          <div class="muted small"><span class="chip danger">${T("due {date}", { date: fmtDate(c.due) })}</span> ${meetingLink(c.stem, fmtDate(c.date))}</div></div>
        <button class="btn link danger" data-act="descartar">${T("Discard")}</button>
        <button class="btn" data-act="adiar">${T("+1 week")}</button>
        <button class="btn primary" data-act="feito">${T("Done")}</button></div>`).join("")));
    if (r.mencionadas.length) parts.push(sec(`${T("Only mentioned")} <span class="muted small">${r.mencionadas.length}</span>`,
      T("These people were talked about but weren't in the meetings, so they have no page. Follow the ones that matter."),
      r.mencionadas.map((m) => `<div class="card review-card row" data-nome="${esc(m.nome)}">
        <div class="body"><b>${esc(m.nome)}</b> <span class="muted small">${Tn(m.entradas.length, "in {n} meeting", "in {n} meetings")}</span>
          <ul class="small muted">${m.entradas.slice(0, 2).map((e) => `<li>${meetingLink(e.stem, e.title)}${(e.notes || []).length ? ": " + esc(e.notes.join(" · ")) : ""}</li>`).join("")}</ul></div>
        <select data-act="e-alguem"><option value="">${T("It's someone I already know…")}</option></select>
        <button class="btn link" data-act="ignorar-nome">${T("Ignore")}</button>
        <button class="btn primary" data-act="acompanhar">${T("Follow")}</button></div>`).join("")));
    if (r.so_mencionadas.length) parts.push(sec(`${T("Pages of people who were never in a meeting")} <span class="muted small">${r.so_mencionadas.length}</span>`,
      T("Ata made them because these people were talked about, but no meeting lists them as present. Keep the ones you follow; archiving takes the page out of People (to .ata/trash/people/) and the name stops making pages."),
      r.so_mencionadas.map((p) => `<div class="card review-card row" data-slug="${esc(p.slug)}">
        <div class="body"><a href="#/pessoa/${encodeURIComponent(p.slug)}"><b>${esc(p.nome)}</b></a>
          <span class="muted small">${Tn(p.reunioes, "in {n} meeting, never as a participant", "in {n} meetings, never as a participant")}</span>
          ${p.notas.length ? `<div class="muted small">${esc(p.notas.join(" · "))}</div>` : ""}</div>
        <button class="btn link" data-act="ignorar" data-key="keep:${esc(p.slug)}">${T("Keep")}</button>
        <button class="btn" data-act="arquivar">${T("Archive")}</button></div>`).join("")));
    const teamLink = (x) => `<a href="#/time/${encodeURIComponent(x.slug)}">${esc(x.nome)}</a>`;
    if (r.times.length) parts.push(sec(`${T("Teams")} <span class="muted small">${r.times.length}</span>`, "",
      r.times.map((tm) => tm.tipo === "membro" ? `<div class="card review-card row" data-key="${esc(tm.chave)}">
        <div class="body">${T("{person} was in {n} meetings of {team} and isn't in any team.", {
          person: `<a href="#/pessoa/${encodeURIComponent(tm.pessoa.slug)}"><b>${esc(tm.pessoa.nome)}</b></a>`, n: tm.reunioes, team: teamLink(tm.time) })}</div>
        <button class="btn link" data-act="ignorar" data-key="${esc(tm.chave)}">${T("No")}</button>
        <button class="btn primary" data-act="membro" data-p="${esc(tm.pessoa.slug)}" data-t="${esc(tm.time.slug)}">${esc(T("Add to {team}", { team: tm.time.nome }))}</button></div>`
      : `<div class="card review-card row" data-key="${esc(tm.chave)}">
        <div class="body">${meetingLink(tm.reuniao.stem, tm.reuniao.titulo)} <span class="muted small">${when(tm.reuniao.data)}</span>:
          ${T("{n} of {total} people are from {team}.", { n: tm.pessoas, total: tm.total, team: teamLink(tm.time) })}</div>
        <button class="btn link" data-act="ignorar" data-key="${esc(tm.chave)}">${T("No")}</button>
        <button class="btn primary" data-act="ligar" data-stem="${esc(tm.reuniao.stem)}" data-t="${esc(tm.time.slug)}">${esc(T("Link to {team}", { team: tm.time.nome }))}</button></div>`).join("")));
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles"><h1>${T("To review")}</h1>
        <div class="muted">${T("What Ata wasn't sure about. Answer once and it remembers.")}</div></div></div>
      ${parts.join("") || `<div class="empty">${T("Nothing to review. ✓")}</div>`}
      <datalist id="rever-people"></datalist></div>`;
    window.scrollTo(0, y);
    const again = () => views.rever();
    api("people").then((ps) => {
      $("#rever-people").innerHTML = ps.map((p) => `<option value="${esc(p.nome)}">`).join("");
      app.querySelectorAll("select[data-act=e-alguem]").forEach((sel) => (sel.innerHTML += ps
        .map((p) => `<option value="${esc(p.slug)}">${esc(p.nome)}</option>`).join("")));
    });
    if ($("#rever-same")) bindSame($("#rever-same"), r.duplicados, again);
    app.querySelectorAll("select[data-act=e-alguem]").forEach((sel) => sel.onchange = async () => {
      if (!sel.value) return;
      const nome = sel.closest("[data-nome]").dataset.nome;
      try {
        await api("mencionadas/juntar", { nome, slug: sel.value });
        toast(T("{a} linked to {b}", { a: nome, b: sel.selectedOptions[0].textContent }));
        refreshReviewCount(); again();
      } catch (e) { toast(e.message, true); }
    });
    $(".page", app).onclick = async (e) => {
      const pick = e.target.closest("[data-pick]");
      if (pick) { $("input", pick.closest(".voice-row")).value = pick.dataset.pick; return; }
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      const card = b.closest(".review-card");
      const act = b.dataset.act;
      const id = card?.dataset.id, nome = card?.dataset.nome, slug = card?.dataset.slug;
      let done = () => {};
      try {
        if (act === "vozes") {
          const nomes = [...card.querySelectorAll(".voice-row")].map((row) => ({ label: row.dataset.label, name: $("input", row).value.trim() }))
            .filter((x) => x.name);
          if (!nomes.length) return toast(T("Type or pick at least one name"), true);
          done = busy(b, T("Saving and summarizing… (~30 s)"));
          await api("speaker", { stem: card.dataset.voices, nomes });
          toast(T("Voices saved"));
        } else if (act === "ignorar") await api("rever/ignorar", { chave: b.dataset.key });
        else if (act === "feito") { await api("commitments/toggle", { id }); toast(T("Marked done")); }
        else if (act === "adiar") { await api("commitments/adiar", { id, dias: 7 }); toast(T("One more week")); }
        else if (act === "descartar") {
          if (!confirm(T("Delete this commitment?"))) return;
          await api("commitments/delete", { id });
        } else if (act === "acompanhar") {
          const res = await api("mencionadas/acompanhar", { nome });
          toast(T("{name} now has a page", { name: nome }));
          if (res.slug) refreshReviewCount();
        } else if (act === "ignorar-nome") { await api("mencionadas/ignorar", { nome }); toast(T("I won't make a page for {name}", { name: nome })); }
        else if (act === "arquivar") { await api("people/arquivar", { slug }); toast(T("Archived")); }
        else if (act === "membro") { await api("teams/membership", { pessoa: b.dataset.p, time: b.dataset.t, membro: true }); toast(T("Added to the team")); }
        else if (act === "ligar") {
          const m = await api("meeting/" + b.dataset.stem);
          await api(`meeting/${b.dataset.stem}/times`, { times: [...m.times.map((x) => x.slug), b.dataset.t] });
          toast(T("Meeting linked to the team"));
        }
        refreshReviewCount();
        again();
      } catch (err) { toast(err.message, true); done(); }
    };
  },

  async times() {
    const [ts, people] = await Promise.all([api("teams"), api("people")]);
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles"><h1>${T("Teams")}</h1>
        <div class="muted">${T("Who works with whom. A meeting joins a team when its title names it or when the members are most of it.")}</div></div>
        <button class="btn primary" id="add-team">${T("+ Team")}</button></div>
      ${ts.length ? `<div class="cards">${ts.map((tm) => `
        <a class="card" href="#/time/${encodeURIComponent(tm.slug)}">
          <div class="row"><span class="name">${esc(tm.nome)}</span><span class="spacer"></span>
            ${tm.atrasados ? `<span class="chip danger">${T("{n} overdue", { n: tm.atrasados })}</span>` : tm.abertos ? `<span class="chip accent">${T("{n} open", { n: tm.abertos })}</span>` : ""}</div>
          <div class="muted small">${tm.membros.length ? esc(tm.membros.map((m) => m.nome).join(", ")) : T("no members")}</div>
          <div class="row" style="margin-top:6px">${[...tm.jira.map((k) => "Jira " + k), ...tm.confluence.map((k) => "Confluence " + k), ...tm.slack]
            .map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</div>
        </a>`).join("")}</div>`
        : `<div class="empty">${T("No teams yet. Make one with “+ Team” and say who's in it.")}</div>`}
      ${ts.length && people.length ? `<h2>${T("Who is in which team")}</h2>
        <div class="row people-bar"><p class="muted small" style="margin:0;flex:1">${T("Tick to put someone in a team; a person can be in several.")}</p>
          <input type="search" id="matrix-filter" placeholder="${T("Filter people…")}" autocomplete="off"></div>
        <div class="matrix-wrap"><table class="matrix" id="matrix">
          <thead><tr><th></th>${ts.map((tm) => `<th><a href="#/time/${encodeURIComponent(tm.slug)}">${esc(tm.nome)}</a></th>`).join("")}</tr></thead>
          <tbody>${people.map((p) => `<tr data-q="${esc([p.nome, ...(p.aliases || [])].join(" ").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase())}"><th><a href="#/pessoa/${encodeURIComponent(p.slug)}">${esc(p.nome)}</a></th>${ts.map((tm) =>
            `<td><input type="checkbox" data-p="${esc(p.slug)}" data-t="${esc(tm.slug)}" ${tm.membros.some((m) => m.slug === p.slug) ? "checked" : ""}
              aria-label="${esc(T("{person} in {team}", { person: p.nome, team: tm.nome }))}"></td>`).join("")}</tr>`).join("")}</tbody>
        </table></div>` : ""}
    </div>`;
    if ($("#matrix-filter")) $("#matrix-filter").oninput = (e) => {
      const q = e.target.value.trim().normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
      $("#matrix").querySelectorAll("tbody tr").forEach((tr) => (tr.hidden = !!q && !tr.dataset.q.includes(q)));
    };
    if ($("#matrix")) $("#matrix").onchange = async (e) => {
      const box = e.target;
      box.disabled = true;
      try { await api("teams/membership", { pessoa: box.dataset.p, time: box.dataset.t, membro: box.checked }); }
      catch (err) { box.checked = !box.checked; toast(err.message, true); }
      box.disabled = false;
    };
    $("#add-team").onclick = async () => {
      const nome = prompt(T("The team's name:"));
      if (!nome) return;
      try { const r = await api("teams/add", { nome }); location.hash = "#/time/" + r.slug; }
      catch (e) { toast(e.message, true); }
    };
  },

  async time(slug) {
    const t = await api("team/" + slug);
    const people = await api("people");
    const open = t.compromissos.filter((c) => !c.done);
    const list = (a) => a.join(", ");
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles">
        <div class="muted small"><a href="#/times">${T("Teams")}</a> /</div>
        <h1>${esc(t.nome)}</h1>
        <div class="muted">${Tn(t.membros.length, "{n} person", "{n} people")} · ${Tn(t.reunioes.length, "{n} meeting", "{n} meetings")}${open.length ? " · " + Tn(open.length, "{n} open commitment", "{n} open commitments") : ""}</div>
      </div>
      <button class="btn primary" id="brief">${T("State of play")}</button></div>
      <div id="briefing">${t.briefing ? briefingCard(t.briefing, T("State of play")) : ""}</div>
      <div class="grid2">
        <section>
          <h2>${T("The team's meetings")}</h2>
          ${meetingList(t.reunioes)}
          <div class="row" style="margin-top:8px"><select id="link-meeting" style="max-width:100%"><option value="">${T("Link a meeting to this team…")}</option></select></div>
          <h2>${T("Open commitments")}</h2>
          ${commitmentList(open)}
          ${t.decisoes.length ? `<h2>${T("Decisions")}</h2>${t.decisoes.slice(0, 8).map((d) => `
            <div class="timeline-entry"><div class="row"><b>${fmtDate(d.date)}</b>
              <a href="#/reuniao/${encodeURIComponent(d.stem)}">${esc(d.titulo)}</a></div>
              <ul>${d.decisoes.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`).join("")}` : ""}
        </section>
        <section>
          <h2>${T("Members")}</h2>
          <div class="row" id="members">${t.membros.map((m, i) => `<span class="chip member">
            ${m.slug ? `<a href="#/pessoa/${encodeURIComponent(m.slug)}">${esc(m.nome)}</a>` : esc(m.nome)}
            <button class="btn link" data-rm="${i}" title="${T("Take out of the team")}">✕</button></span>`).join("") || `<span class="muted small">${T("No one yet.")}</span>`}</div>
          <form class="row" id="add-member" style="margin-top:8px">
            <input type="text" id="member" list="team-people" placeholder="${T("The person's name")}" style="flex:1">
            <datalist id="team-people">${people.filter((p) => !t.membros.some((m) => m.slug === p.slug))
              .map((p) => `<option value="${esc(p.nome)}">`).join("")}</datalist>
            <button class="btn">${T("Add")}</button>
          </form>
          <h2>${T("Where the team works")}</h2>
          <div class="list">
            <label class="item"><span class="body">${T("Jira projects")} <span class="muted small">${T("(keys, e.g. PAY)")}</span></span><input type="text" id="jira" value="${esc(list(t.jira))}"></label>
            <label class="item"><span class="body">${T("Confluence spaces")} <span class="muted small">${T("(keys)")}</span></span><input type="text" id="confluence" value="${esc(list(t.confluence))}"></label>
            <label class="item"><span class="body">${T("Slack channels")}</span><input type="text" id="slack" value="${esc(list(t.slack))}" placeholder="#team-…"></label>
            <label class="item"><span class="body">${T("Other names")} <span class="muted small">${T("(as it shows up in titles)")}</span></span><input type="text" id="aliases" value="${esc(list(t.aliases))}"></label>
          </div>
          <h2>${T("Notes")}</h2>
          <textarea id="notes" placeholder="${T("Mission, the quarter's goals, rituals, what's at stake…")}">${esc(t.notas)}</textarea>
          <div class="row" style="margin-top:10px"><button class="btn link danger" id="delete">${T("Delete team")}</button><span class="spacer"></span><button class="btn" id="save">${T("Save")}</button></div>
          <p class="muted small">${T("Separate several values with commas. The state of play uses Jira, Confluence and Slack when they're connected.")}</p>
        </section>
      </div></div>`;
    bindCommitments();
    api("meetings").then((all) => {
      const others = all.filter((m) => !m.times.some((x) => x.slug === slug)).slice(0, 60);
      $("#link-meeting").innerHTML = `<option value="">${T("Link a meeting to this team…")}</option>` + others.map((m) =>
        `<option value="${esc(m.stem)}">${esc(fmtDate(m.data))} · ${esc(m.titulo)}</option>`).join("");
      $("#link-meeting").onchange = async (e) => {
        const m = others.find((x) => x.stem === e.target.value);
        if (!m) return;
        try { await api(`meeting/${m.stem}/times`, { times: [...m.times.map((x) => x.slug), slug] }); route(); }
        catch (err) { toast(err.message, true); }
      };
    });
    const split = (id) => $("#" + id).value.split(",").map((x) => x.trim()).filter(Boolean);
    const saveMembers = async (membros) => {
      try { await api("team/" + slug, { membros }); route(); } catch (e) { toast(e.message, true); }
    };
    $("#add-member").onsubmit = (e) => {
      e.preventDefault();
      const name = $("#member").value.trim();
      if (name) saveMembers([...t.membros.map((m) => m.nome), name]);
    };
    $("#members").onclick = (e) => {
      const b = e.target.closest("[data-rm]");
      if (b) saveMembers(t.membros.filter((_, i) => i !== Number(b.dataset.rm)).map((m) => m.nome));
    };
    $("#save").onclick = async () => {
      try {
        await api("team/" + slug, { jira: split("jira").map((k) => k.toUpperCase()), confluence: split("confluence"),
          slack: split("slack").map((c) => c.startsWith("#") ? c : "#" + c), aliases: split("aliases"), notas: $("#notes").value });
        toast(T("Saved"));
        route();
      } catch (e) { toast(e.message, true); }
    };
    $("#delete").onclick = async () => {
      if (!confirm(T("Delete the team “{name}”? The people and the meetings stay.", { name: t.nome }))) return;
      try { await api(`team/${slug}/apagar`, {}); location.hash = "#/times"; } catch (e) { toast(e.message, true); }
    };
    $("#brief").onclick = async (ev) => {
      const done = busy(ev.currentTarget, T("Preparing… (~1 min)"));
      try {
        await api("briefing-time/" + slug, {});
        const fresh = await api("team/" + slug);
        $("#briefing").innerHTML = briefingCard(fresh.briefing, T("State of play"));
      } catch (e) { toast(e.message, true); }
      done();
    };
  },

  async pessoa(slug) {
    const p = await api("person/" + slug);
    const open = p.compromissos.filter((c) => !c.done), done = p.compromissos.filter((c) => c.done);
    const mine = p.meus.filter((c) => !c.done);
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles">
        <div class="muted small"><a href="#/">${T("People")}</a> /</div>
        <h1>${esc(p.nome)}</h1>
        <div class="muted">${esc(p.papel || T("no role set"))} · ${T("last meeting {when}", { when: ago(p.ultima_reuniao) })}
          ${p.ultima_1on1 ? " · " + T("last 1:1 {when}", { when: ago(p.ultima_1on1) }) : ""}</div>
        <div class="row" style="margin-top:6px">${(p.times || []).map((tm) =>
          `<a class="chip accent" href="#/time/${encodeURIComponent(tm.slug)}">${esc(tm.nome)}</a>`).join("")}${p.sinais.map((s) => `<span class="chip warn">${esc(s)}</span>`).join("")}</div>
      </div>
      <button class="btn primary" id="brief">${T("Prepare 1:1")}</button></div>
      <div id="same"></div>
      <div id="briefing">${p.briefing ? briefingCard(p.briefing) : ""}</div>
      <div class="grid2">
        <section>
          <h2>${T("Timeline")}</h2>
          ${p.timeline.length ? p.timeline.map((e) => `
            <div class="timeline-entry">
              <div class="row"><b>${fmtDate(e.date)}</b>
                ${e.stem ? `<a href="#/reuniao/${encodeURIComponent(e.stem)}">${esc(e.titulo)}</a>` : esc(e.titulo)}
                ${e.tipo ? `<span class="chip">${esc(typeLabel(e.tipo))}</span>` : ""}</div>
              <ul>${e.notas.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>
            </div>`).join("") : `<div class="empty">${T("No meetings yet.")}</div>`}
        </section>
        <section>
          <h2>${esc(T("{name}'s commitments", { name: p.nome }))}</h2>
          ${commitmentList(open, { showWho: false })}
          ${done.length ? `<details><summary class="muted small">${T("{n} done", { n: done.length })}</summary>${commitmentList(done, { showWho: false })}</details>` : ""}
          ${mine.length ? `<h2>${esc(T("Yours, agreed with {name}", { name: p.nome }))}</h2>${commitmentList(mine, { showWho: false })}` : ""}
          <h2>${T("Notes")}</h2>
          <textarea id="notes" placeholder="${esc(T("What you want to remember about {name}: context, goals, how they like to get feedback…", { name: p.nome }))}">${esc(p.notas)}</textarea>
          <h2>${T("Documents")}</h2>
          <div id="docs">${docList(p.anexos)}</div>
          <label class="dropzone" id="drop">
            <input type="file" id="files" multiple hidden accept="${DOC_TYPES}">
            ${T("Drop old 1:1 notes, reviews, career plans here…")}<br>
            <span class="muted small">md, txt, docx, doc, pdf, rtf, odt, html · ${T("the text goes into the briefings")}</span>
          </label>
          <h2>${T("Teams")}</h2>
          <div class="row" id="person-teams">${(p.times || []).map((tm) => `<span class="chip member">
            <a href="#/time/${encodeURIComponent(tm.slug)}">${esc(tm.nome)}</a>
            <button class="btn link" data-leave="${esc(tm.slug)}" title="${T("Take out of the team")}">✕</button></span>`).join("")
            || `<span class="muted small">${T("Not in any team yet.")}</span>`}</div>
          <div class="row" style="margin-top:8px">
            <select id="join-team"><option value="">${T("Add to a team…")}</option></select>
          </div>
          <h2>${T("Details")}</h2>
          <div class="list">
            <label class="item"><span class="body">${T("Role")}</span><input type="text" id="papel" value="${esc(p.papel)}" placeholder="${T("e.g. Senior Engineer")}"></label>
            <label class="item"><span class="body">Email <span class="muted small">${T("(links to the calendar)")}</span></span><input type="email" id="email" value="${esc(p.email)}"></label>
            <label class="item"><span class="body">${T("Other names")} <span class="muted small">${T("(comma-separated)")}</span></span><input type="text" id="aliases" value="${esc(p.aliases.join(", "))}"></label>
          </div>
          <div class="row" style="margin-top:10px">
            <select id="merge-into" title="${T("When this page and another are the same person")}"><option value="">${T("Merge into another person…")}</option></select>
            <span class="spacer"></span><button class="btn" id="save">${T("Save")}</button></div>
        </section>
      </div></div>`;
    bindCommitments();
    api("people/duplicados").then((ds) => {
      const mine = ds.map((d) => d.pessoa.slug === slug ? d : { ...d, candidatos: d.candidatos.filter((c) => c.slug === slug) })
        .filter((d) => d.candidatos.length);
      if (!mine.length) return;
      $("#same").innerHTML = `<h2>${T("The same person?")}</h2><div class="same-list">${sameQuestions(mine)}</div>`;
      bindSame($("#same"), mine, (merged) => {
        if (merged && merged.de === slug) location.hash = "#/pessoa/" + encodeURIComponent(merged.para);
        else route();
      });
    }).catch(() => {});
    api("people").then((all) => {
      $("#merge-into").innerHTML = `<option value="">${T("Merge into another person…")}</option>` + all.filter((q) => q.slug !== slug)
        .map((q) => `<option value="${esc(q.slug)}">${esc(q.nome)}</option>`).join("");
    });
    $("#merge-into").onchange = async (e) => {
      const q = [...e.target.options].find((o) => o.value === e.target.value);
      if (!q || !q.value) return;
      if (!confirm(T("“{a}” and “{b}” are the same person?\n\nThe meetings, notes, documents, teams and commitments of “{a}” move to “{b}”, and “{a}” stays as another name of “{b}”.", { a: p.nome, b: q.textContent }))) {
        e.target.value = "";
        return;
      }
      try {
        await api("people/juntar", { de: slug, para: q.value });
        toast(T("Merged into {name}", { name: q.textContent }));
        refreshReviewCount();
        location.hash = "#/pessoa/" + encodeURIComponent(q.value);
      } catch (err) { toast(err.message, true); e.target.value = ""; }
    };
    $("#save").onclick = async () => {
      try {
        await api("person/" + slug, {
          notas: $("#notes").value, papel: $("#papel").value, email: $("#email").value,
          aliases: $("#aliases").value.split(",").map((s) => s.trim()).filter(Boolean),
        });
        toast(T("Saved"));
      } catch (e) { toast(e.message, true); }
    };
    api("teams").then((ts) => {
      const mineT = new Set((p.times || []).map((tm) => tm.slug));
      $("#join-team").innerHTML = `<option value="">${T("Add to a team…")}</option>` +
        ts.filter((tm) => !mineT.has(tm.slug)).map((tm) => `<option value="${esc(tm.slug)}">${esc(tm.nome)}</option>`).join("") +
        `<option value="+">${T("+ New team…")}</option>`;
    });
    const membership = async (time, membro) => {
      try { await api("teams/membership", { pessoa: slug, time, membro }); route(); } catch (e) { toast(e.message, true); }
    };
    $("#join-team").onchange = async (e) => {
      let time = e.target.value;
      if (time === "+") {
        const nome = prompt(T("The team's name:"));
        if (!nome) { e.target.value = ""; return; }
        try { time = (await api("teams/add", { nome })).slug; } catch (err) { toast(err.message, true); return; }
      }
      if (time) membership(time, true);
    };
    $("#person-teams").onclick = (e) => {
      const b = e.target.closest("[data-leave]");
      if (b) membership(b.dataset.leave, false);
    };
    const refreshDocs = async () => { $("#docs").innerHTML = docList((await api("person/" + slug)).anexos); };
    const upload = async (files) => {
      const drop = $("#drop");
      for (const f of files) {
        drop.classList.add("busy");
        try {
          const r = await uploadDoc(slug, f);
          toast(r.chars ? T("{name} added", { name: r.name }) : T("{name} added, but I couldn't read its text", { name: r.name }), !r.chars);
        } catch (e) { toast(`${f.name}: ${e.message}`, true); }
        drop.classList.remove("busy");
      }
      refreshDocs();
    };
    $("#files").onchange = (ev) => upload([...ev.target.files]);
    const drop = $("#drop");
    drop.ondragover = (ev) => { ev.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (ev) => { ev.preventDefault(); drop.classList.remove("over"); upload([...ev.dataTransfer.files]); };
    $("#docs").onclick = async (ev) => {
      const b = ev.target.closest("button[data-doc]");
      if (!b) return;
      const name = b.dataset.doc, action = b.dataset.action;
      if (action === "apagar" && !confirm(T("Remove “{name}”?", { name }))) return;
      try { await api(`anexos/${slug}/${action}`, { name }); if (action === "apagar") refreshDocs(); }
      catch (e) { toast(e.message, true); }
    };
    $("#brief").onclick = async (ev) => {
      const done = busy(ev.currentTarget, T("Preparing… (~30 s)"));
      try {
        await api("briefing/" + slug, {});
        const fresh = await api("person/" + slug);
        $("#briefing").innerHTML = briefingCard(fresh.briefing);
      } catch (e) { toast(e.message, true); }
      done();
    };
  },

  async reuniao(stem, params) {
    const m = await api("meeting/" + stem);
    const sec = m.secoes;
    const order = SECTIONS;
    const speakers = m.falantes.filter((f) => f.label !== "Me");
    const pending = speakers.filter((f) => f.source !== "confirmed" && f.source !== "voice");
    const who = (w) => m.pessoas[w]
      ? `<a href="#/pessoa/${encodeURIComponent(m.pessoas[w])}" class="who">${esc(w)}</a>`
      : `<span class="who ${isOwner(w, state.owner) ? "eu" : ""}">${esc(speakerLabel(w))}</span>`;
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles">
        <div class="muted small"><a href="#/reunioes">${T("Meetings")}</a> /</div>
        <h1>${esc(m.titulo)}</h1>
        <div class="muted">${fmtDate(m.data)} ${esc(m.data.slice(11))} · ${m.duracao_min} min
          ${m.tipo ? ` · <span class="chip">${esc(typeLabel(m.tipo))}</span>` : ""}
          ${m.tags.map((tag) => ` <span class="chip">#${esc(tag)}</span>`).join("")}</div>
      </div>
      <div class="row"><button class="btn link danger" id="delete-meeting" title="${T("Delete the meeting and what it left in the second brain")}">${T("Delete")}</button>
      <button class="btn" id="refresh" title="${T("Summarize again from the transcript")}">${T("Summarize again")}</button>
      <details class="menu" id="copy-menu"><summary class="btn">${T("Copy")} ▾</summary>
        <div class="menu-items">
          <button class="btn link" data-copy="resumo">${T("Summary, decisions and actions")}</button>
          <button class="btn link" data-copy="transcricao" ${m.transcricao.length ? "" : "disabled"}>${T("Transcript")}</button>
          <button class="btn link" data-copy="tudo">${T("Everything")}</button>
          <span class="muted small">${T("in Markdown, to paste elsewhere")}</span>
        </div></details></div></div>
      ${m.audio ? `<div class="player"><audio id="audio" controls preload="metadata" src="/audio/${encodeURIComponent(m.audio.split("/").pop())}"></audio></div>` : ""}
      <div class="grid2">
        <section>
          ${order.filter((k) => sec[k]).map((k) => `<h2>${sectionLabel(k)}</h2>${md(sec[k])}`).join("")}
          <h2>${T("Transcript")}</h2>
          <div class="transcript">${m.transcricao.map((l, i) => `
            <div class="line" data-t="${l.t}" id="l${i}">
              <span class="ts" data-seek="${l.t}">${clock(l.t)}</span>${who(l.who)}<span class="said">${esc(l.text)}</span>
            </div>`).join("") || `<div class="empty">${T("No speech detected.")}</div>`}</div>
        </section>
        <section>
          <h2>${T("Voices")}</h2>
          ${speakers.length ? `
            <p class="muted small">${T("Name a voice and Ata recognizes it in the next meetings.")}
              ${pending.length ? T("Confirming or correcting summarizes the meeting again (~30 s).") : ""}</p>
            ${speakers.map((f) => `
              <div class="speaker" data-label="${esc(f.label)}">
                <b style="min-width:80px">${esc(speakerLabel(f.label))}</b>
                ${sourceChip(f.source)}
                <span class="spacer"></span>
                ${f.source === "confirmed" ? "" : `
                  ${f.source === "guessed" || f.source === "calendar" ? `<button class="btn" data-confirm>${T("Confirm")}</button>` : ""}
                  <input type="text" placeholder="${/^Speaker \d+$/.test(f.label) ? T("Who is it?") : T("Correct the name")}" list="people-list">
                  <button class="btn" data-name>OK</button>`}
              </div>`).join("")}
            <datalist id="people-list"></datalist>`
            : `<p class="muted small">${T("This meeting has no separate voices.")}</p>`}
          ${m.todos_times?.length ? `<h2>${T("Teams")}</h2>
            <div class="row" id="meeting-teams">${m.times.map((tm) => `<span class="chip member accent">
              <a href="#/time/${encodeURIComponent(tm.slug)}">${esc(tm.nome)}</a>
              <button class="btn link" data-unlink="${esc(tm.slug)}" title="${T("Unlink from the team")}">✕</button></span>`).join("")
              || `<span class="muted small">${T("None.")}</span>`}</div>
            <div class="row" style="margin-top:8px">
              ${m.todos_times.some((tm) => !m.times.some((x) => x.slug === tm.slug)) ? `<select id="link-team"><option value="">${T("Link to a team…")}</option>${m.todos_times
                .filter((tm) => !m.times.some((x) => x.slug === tm.slug)).map((tm) => `<option value="${esc(tm.slug)}">${esc(tm.nome)}</option>`).join("")}</select>` : ""}
              <span class="muted small">${m.times_manual ? `${T("picked by hand")} · <button class="btn link" id="auto-teams">${T("back to automatic")}</button>`
                : T("automatic: by the title and the participants")}</span>
            </div>` : ""}
          ${m.participantes.length ? `<h2>${T("Participants")}</h2><div class="row">${m.participantes.map((p) =>
            m.pessoas[p] ? `<a class="chip" href="#/pessoa/${encodeURIComponent(m.pessoas[p])}">${esc(p)}</a>` : `<span class="chip">${esc(p)}</span>`).join("")}</div>` : ""}
        </section>
      </div></div>`;

    $("#copy-menu").onclick = async (e) => {
      const b = e.target.closest("[data-copy]");
      if (!b) return;
      $("#copy-menu").open = false;
      const what = b.dataset.copy;
      try {
        await copyText(meetingMarkdown(m, what));
        toast(what === "resumo" ? T("Summary copied") : what === "transcricao" ? T("Transcript copied") : T("Meeting copied"));
      } catch { toast(T("Couldn't copy"), true); }
    };
    $("#delete-meeting").onclick = async (ev) => {
      if (!confirm(T("Delete “{title}”?\n\nThe note, the audio, the entries on people's pages, the decisions and the open commitments that came from it go (the ones you ticked or edited stay). The files go to .ata/trash/.", { title: m.titulo }))) return;
      const done = busy(ev.currentTarget, T("Deleting…"));
      try { await api(`meeting/${stem}/apagar`, {}); toast(T("Meeting deleted")); location.hash = "#/reunioes"; }
      catch (e) { done(); toast(e.message, true); }
    };
    const setTeams = async (times) => {
      try { await api(`meeting/${stem}/times`, { times }); route(); } catch (e) { toast(e.message, true); }
    };
    const current = (m.times || []).map((tm) => tm.slug);
    if ($("#link-team")) $("#link-team").onchange = (e) => e.target.value && setTeams([...current, e.target.value]);
    if ($("#meeting-teams")) $("#meeting-teams").onclick = (e) => {
      const b = e.target.closest("[data-unlink]");
      if (b) setTeams(current.filter((x) => x !== b.dataset.unlink));
    };
    if ($("#auto-teams")) $("#auto-teams").onclick = () => setTeams(null);
    const audio = $("#audio");
    app.querySelectorAll("[data-seek]").forEach((el) => el.onclick = () => {
      if (!audio) return;
      audio.currentTime = Number(el.dataset.seek);
      audio.play();
    });
    if (audio) {
      const lines = [...app.querySelectorAll(".line")];
      audio.ontimeupdate = () => {
        const now = audio.currentTime;
        let cur = null;
        for (const l of lines) { if (Number(l.dataset.t) <= now + 0.3) cur = l; else break; }
        lines.forEach((l) => l.classList.toggle("current", l === cur));
      };
      if (params.get("t")) {
        audio.currentTime = Number(params.get("t"));
        const line = lines.find((l) => Number(l.dataset.t) >= Number(params.get("t")));
        line?.scrollIntoView({ block: "center" });
      }
    }
    api("people").then((ps) => {
      const dl = $("#people-list");
      if (dl) dl.innerHTML = [...new Set([...(m.convidados || []), ...ps.map((p) => p.nome)])]
        .map((n) => `<option value="${esc(n)}">`).join("");
    });
    const rename = async (row, name, btn) => {
      if (!name) return;
      const done = busy(btn, "");
      try {
        await api("speaker", { stem, label: row.dataset.label, name });
        toast(`${speakerLabel(row.dataset.label)} → ${name}. ${T("Voice saved.")}`);
        views.reuniao(stem, params);
      } catch (e) { toast(e.message, true); done(); }
    };
    app.querySelectorAll(".speaker").forEach((row) => {
      const input = $("input", row);
      $("[data-name]", row)?.addEventListener("click", (e) => rename(row, input.value.trim(), e.currentTarget));
      input?.addEventListener("keydown", (e) => { if (e.key === "Enter") rename(row, input.value.trim(), $("[data-name]", row)); });
      $("[data-confirm]", row)?.addEventListener("click", (e) => rename(row, row.dataset.label, e.currentTarget));
    });
    $("#refresh").onclick = async (ev) => {
      const done = busy(ev.currentTarget, T("Summarizing…"));
      try { await api("refresh", { stem }); toast(T("Summary updated")); views.reuniao(stem, params); }
      catch (e) { toast(e.message, true); done(); }
    };
  },

  async reunioes() {
    const ms = await api("meetings");
    const tipos = [...new Set(ms.map((m) => m.tipo).filter(Boolean))];
    const teams = [...new Map(ms.flatMap((m) => m.times).map((tm) => [tm.slug, tm])).values()];
    let tipo = "", team = "";
    app.innerHTML = `<div class="page"><h1>${T("Meetings")}</h1>
      <div class="row">
        <div class="tabs" id="tabs"><button class="on" data-t="">${T("All")}</button>${tipos.map((k) => `<button data-t="${esc(k)}">${esc(typeLabel(k))}</button>`).join("")}</div>
        <span class="spacer"></span>
        ${teams.length ? `<select id="team-filter"><option value="">${T("All teams")}</option>${teams.map((tm) =>
          `<option value="${esc(tm.slug)}">${esc(tm.nome)}</option>`).join("")}<option value="-">${T("No team")}</option></select>` : ""}
      </div>
      <div id="list">${meetingList(ms)}</div></div>`;
    const render = () => $("#list").innerHTML = meetingList(ms.filter((m) => (!tipo || m.tipo === tipo) &&
      (!team || (team === "-" ? !m.times.length : m.times.some((tm) => tm.slug === team)))));
    $("#tabs").onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      $("#tabs").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      tipo = b.dataset.t;
      render();
    };
    if ($("#team-filter")) $("#team-filter").onchange = (e) => { team = e.target.value; render(); };
  },

  async compromissos() {
    const all = await api("commitments");
    let filter = "abertos";
    const render = () => {
      const list = all.filter((c) => filter === "todos" || (filter === "abertos" ? !c.done : filter === "atrasados" ? c.overdue : c.done));
      const groups = {};
      for (const c of list) (groups[c.pessoa || c.who] ||= []).push(c);
      const names = Object.keys(groups).sort((a, b) =>
        (isOwner(b, state.owner) - isOwner(a, state.owner)) || a.localeCompare(b));
      $("#groups").innerHTML = names.length ? names.map((n) =>
        `<h2>${esc(n)} <span class="muted small">${groups[n].length}</span></h2>${commitmentList(groups[n], { showWho: false })}`).join("")
        : `<div class="empty">${T("Nothing here.")}</div>`;
      bindCommitments(render, all);
    };
    const FILTERS = { abertos: T("Open"), atrasados: T("Overdue"), feitos: T("Done@commitments"), todos: T("All@commitments") };
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles"><h1>${T("Commitments")}</h1>
        <div class="muted">${T("Who agreed to do what. They live in <code>commitments.md</code>.")}</div></div></div>
      <form class="card row" id="add">
        <input type="text" id="who" placeholder="${T("Who")}" list="people-list" style="width:150px" required>
        <input type="text" id="what" placeholder="${T("What")}" style="flex:1;min-width:200px" required>
        <input type="date" id="due" title="${T("Deadline (optional)")}">
        <button class="btn primary">${T("Add")}</button>
        <datalist id="people-list"></datalist>
      </form>
      <div class="tabs" id="tabs">${Object.entries(FILTERS).map(([f, label]) =>
        `<button data-f="${f}" class="${f === filter ? "on" : ""}">${label}</button>`).join("")}</div>
      <div id="groups"></div></div>`;
    api("people").then((ps) => {
      $("#people-list").innerHTML = [state.owner, ...ps.map((p) => p.nome)].filter(Boolean)
        .map((n) => `<option value="${esc(n)}">`).join("");
    });
    $("#tabs").onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      filter = b.dataset.f;
      $("#tabs").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      render();
    };
    $("#add").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("commitments/add", { who: $("#who").value, what: $("#what").value, due: $("#due").value });
        toast(T("Added"));
        views.compromissos();
      } catch (err) { toast(err.message, true); }
    };
    render();
  },

  async decisoes() {
    const ds = await api("decisions");
    const render = (q) => {
      q = q.toLowerCase();
      const rows = ds.map((d) => ({ ...d, decisoes: d.decisoes.filter((x) => !q || x.toLowerCase().includes(q)) }))
        .filter((d) => d.decisoes.length);
      $("#list").innerHTML = rows.length ? rows.map((d) => `
        <div class="timeline-entry"><div class="row"><b>${fmtDate(d.date)}</b>
          ${d.stem ? `<a href="#/reuniao/${encodeURIComponent(d.stem)}">${esc(d.titulo)}</a>` : esc(d.titulo)}</div>
          <ul>${d.decisoes.map((x) => `<li>${inline(x)}</li>`).join("")}</ul></div>`).join("")
        : `<div class="empty">${q ? T("No decisions with that text.") : T("No decisions.")}</div>`;
    };
    app.innerHTML = `<div class="page"><h1>${T("Decisions")}</h1>
      <input type="text" id="filter" placeholder="${T("Filter decisions…")}" style="width:100%;margin:12px 0">
      <div id="list"></div></div>`;
    $("#filter").oninput = (e) => render(e.target.value);
    render("");
  },

  async perguntar() {
    if (!state.llm) state.llm = await api("llm").catch(() => ({ label: "", agent: false }));
    const who = state.llm.label || T("The assistant");
    const how = state.llm.agent
      ? T("{llm} reads your second brain (read-only) and answers with the sources.", { llm: who })
      : (state.llm.local ? T("Ata picks the notes that matter for each question and {llm} answers from them, with the sources (nothing leaves the Mac).", { llm: who })
        : T("Ata picks the notes that matter for each question and {llm} answers from them, with the sources.", { llm: who }));
    const turn = (tt) => `
      <div class="turn">
        <div class="q">${esc(tt.q)}</div>
        ${tt.a === null ? `<div class="card a muted"><span class="spinner"></span>${T("Thinking…")}</div>`
          : tt.error ? `<div class="card a error">${esc(tt.error)}</div>` : `<div class="card a">${md(splitActions(tt.a).text)}</div>`}
        ${tt.a ? splitActions(tt.a).actions.map((a, i) => actionCard(a, chat.turns.indexOf(tt) + ":" + i)).join("") : ""}
      </div>`;
    const render = () => {
      const started = chat.turns.length > 0, waiting = chat.turns.some((tt) => tt.a === null);
      app.innerHTML = `<div class="page chat"><div class="header"><div class="titles"><h1>${T("Ask")}</h1>
          <div class="muted">${esc(how)} ${T("You can reply to carry on the conversation.")}${state.llm.problem ? ` <span class="error">${esc(state.llm.problem)}</span>` : ""}</div></div>
          ${started ? `<button class="btn" id="new" ${waiting ? "disabled" : ""}>${T("New conversation")}</button>` : ""}</div>
        <div id="thread">${chat.turns.map(turn).join("")}</div>
        <form id="ask" class="card">
          <textarea id="q" placeholder="${started ? T("Reply or ask more…")
            : T("e.g. What did Marta say about the migration in the last weeks?  ·  Which of my commitments are overdue?  ·  Sum up November's decisions.")}" style="min-height:${started ? 60 : 80}px">${esc(chat.draft)}</textarea>
          <div class="row" style="margin-top:8px"><span class="muted small">${T("⌘↵ to send")}</span><span class="spacer"></span>
            <button class="btn primary" ${waiting ? "disabled" : ""}>${started ? T("Send") : T("Ask")}</button></div>
        </form></div>`;
      const form = $("#ask"), q = $("#q");
      $("#thread").onclick = async (ev) => {
        const b = ev.target.closest("button[data-act]");
        if (!b) return;
        const card = b.closest(".action"), key = card.dataset.key, val = (n) => $(`[name=${n}]`, card).value.trim();
        const done = busy(b, T("Recording…"));
        try {
          if (b.dataset.act === "compromisso") {
            await api("commitments/add", { who: val("quem"), what: val("o_que"), due: val("ate") || null, details: val("detalhes") });
            chat.saved[key] = T("Recorded in Commitments");
          } else {
            const r = await api("notes/append", { pessoa: val("pessoa"), texto: val("texto") });
            chat.saved[key] = T("Recorded in {person}'s notes", { person: `<a href="#/pessoa/${encodeURIComponent(r.slug)}">${esc(val("pessoa"))}</a>` });
          }
          card.classList.add("saved");
          card.innerHTML = `<span class="chip ok">✓</span> ${chat.saved[key]}`;
        } catch (e) { done(); toast(e.message, true); }
      };
      q.focus();
      q.oninput = () => (chat.draft = q.value);
      q.onkeydown = (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) form.requestSubmit(); };
      if ($("#new")) $("#new").onclick = () => { chat = { session: null, turns: [], draft: "", saved: {} }; render(); };
      form.onsubmit = async (e) => {
        e.preventDefault();
        const text = q.value.trim();
        if (!text || chat.turns.some((tt) => tt.a === null)) return;
        const t = { q: text, a: null }, mine = chat;
        mine.turns.push(t);
        mine.draft = "";
        render();
        window.scrollTo(0, document.body.scrollHeight);
        try {
          const r = await api("ask", { question: text, session: mine.session });
          mine.session = r.session;
          t.a = r.answer;
        } catch (err) {
          t.a = "";
          t.error = err.message;
          if (!mine.session) mine.turns.pop(), mine.draft = text;  // nothing to continue: let them retry
        }
        if (mine === chat && location.hash.startsWith("#/perguntar")) {
          render();
          const turns = document.querySelectorAll(".turn");
          turns[turns.length - 1]?.scrollIntoView({ block: "start" });
          if (t.error && !mine.session) toast(t.error, true);
        }
      };
    };
    render();
  },

  // An update to share: "State of me" (Lenny Rachitsky) for the manager, or a "5-15"
  // (Will Larson) for peers. Built by `ata semana` from the period's meetings.
  async atualizacao(id) {
    const FORMATS = {
      "state-of-me": { label: "State of me", who: T("my manager"),
        hint: T("For your manager: blockers and what you ask for, current priorities, what's on your radar."),
        notes: T("What your manager should know that isn't in the meetings: blockers, holidays, what worries you, ideas for next quarter…") },
      "5-15": { label: "5-15", who: T("my peers and the team"),
        hint: T("For peers and the team: what moved, decisions, next steps, risks. 15 min to write, 5 to read."),
        notes: T("What you want in that isn't in the meetings: deliveries, things you learned, requests…") },
    };
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const today = new Date(), monday = new Date(today);
    monday.setDate(today.getDate() - ((today.getDay() + 6) % 7));
    const shift = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
    const PERIODS = {
      semana: [T("This week"), iso(monday), iso(today)],
      passada: [T("Last week"), iso(shift(monday, -7)), iso(shift(monday, -1))],
      quinze: [T("Last 14 days"), iso(shift(today, -13)), iso(today)],
    };
    const fmtPeriod = (u) => `${fmtDate(u.de)} – ${fmtDate(u.ate)}`;
    const updates = await api("updates");
    let fmt = pref("ata.updateFormat") || "state-of-me", current = id ? await api("update/" + id) : null;
    if (current) fmt = current.formato;
    const history = () => updates.length ? `<div class="list">${updates.map((u) => `
      <a class="item ${current?.id === u.id ? "on" : ""}" href="#/atualizacao/${encodeURIComponent(u.id)}">
        <span class="body"><span class="title">${esc(fmtPeriod(u))}</span>
          <span class="meta">${esc(FORMATS[u.formato]?.label || u.formato)} · ${esc(T("for {who}", { who: u.para }))}</span></span></a>`).join("")}</div>`
      : `<p class="muted small">${T("None yet.")}</p>`;
    const result = () => !current ? "" : `<div class="card update" id="result">
      <div class="row"><b>${esc(FORMATS[current.formato]?.label || "")} · ${esc(fmtPeriod(current))}</b>
        <span class="muted small">${esc(T("for {who}", { who: current.para }))}</span><span class="spacer"></span>
        <button class="btn" id="edit">${T("Edit")}</button><button class="btn primary" id="copy">${T("Copy")}</button></div>
      <div id="update-body">${md(current.texto)}</div>
      <p class="muted small">${esc(T("Generated {when}. Read it before sharing: it comes from your meetings.", { when: current.gerado }))}</p></div>`;
    app.innerHTML = `<div class="page">
      <div class="header"><div class="titles"><h1>${T("Update")}</h1>
        <div class="muted">${T("What you did in a period, ready to share, from the meetings, decisions and commitments.")}</div></div></div>
      <div class="grid2 update-grid"><section>
        <form class="card update-form" id="gen">
          <div class="tabs" id="fmt">${Object.entries(FORMATS).map(([k, f]) => `<button type="button" data-f="${k}" class="${k === fmt ? "on" : ""}">${f.label}</button>`).join("")}</div>
          <p class="muted small" id="fmt-hint">${esc(FORMATS[fmt].hint)}</p>
          <div class="row">
            <div class="tabs" id="period">${Object.entries(PERIODS).map(([k, [l]]) => `<button type="button" data-p="${k}" class="${k === "semana" ? "on" : ""}">${l}</button>`).join("")}</div>
            <input type="date" id="de" value="${current?.de || PERIODS.semana[1]}"> <span class="muted">${T("to@dates")}</span> <input type="date" id="ate" value="${current?.ate || PERIODS.semana[2]}">
          </div>
          <label><span class="muted small">${T("For whom")}</span>
            <input type="text" id="para" value="${esc(current?.para || pref("ata.updateFor." + fmt) || "")}" placeholder="${esc(FORMATS[fmt].who)}"></label>
          <label><span class="muted small">${T("What's on your mind")} <span class="muted">${T("(optional, goes in as you write it)")}</span></span>
            <textarea id="notas" placeholder="${esc(FORMATS[fmt].notes)}">${esc(current?.notas || "")}</textarea></label>
          <div class="row"><span class="muted small" id="sources"></span><span class="spacer"></span>
            <button class="btn primary" id="go">${T("Generate")}</button></div>
        </form>
        ${result()}
      </section><section>
        <h2>${T("Earlier")}</h2>${history()}
      </section></div></div>`;

    const sources = async () => {
      const de = $("#de").value, ate = $("#ate").value;
      if (!de || !ate) return;
      try {
        const c = await api(`updates/fontes?de=${de}&ate=${ate}`);
        $("#sources").textContent = T("It will use {meetings}, {decisions}, {done} and {open}.", {
          meetings: Tn(c.reunioes, "{n} meeting", "{n} meetings"),
          decisions: Tn(c.decisoes, "{n} decision", "{n} decisions"),
          done: Tn(c.feitos, "{n} done commitment", "{n} done commitments"),
          open: Tn(c.abertos, "{n} open commitment of yours", "{n} open commitments of yours") });
      } catch { $("#sources").textContent = ""; }
    };
    sources();
    $("#de").onchange = $("#ate").onchange = () => { $("#period").querySelectorAll("button").forEach((x) => x.classList.remove("on")); sources(); };
    $("#period").onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      [, $("#de").value, $("#ate").value] = PERIODS[b.dataset.p];
      $("#period").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      sources();
    };
    $("#fmt").onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const para = $("#para");
      if (para.value === (pref("ata.updateFor." + fmt) || "")) para.value = pref("ata.updateFor." + b.dataset.f) || "";
      fmt = b.dataset.f;
      pref("ata.updateFormat", fmt);
      para.placeholder = FORMATS[fmt].who;
      $("#notas").placeholder = FORMATS[fmt].notes;
      $("#fmt-hint").textContent = FORMATS[fmt].hint;
      $("#fmt").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    };
    $("#gen").onsubmit = async (e) => {
      e.preventDefault();
      const de = $("#de").value, ate = $("#ate").value, para = $("#para").value.trim();
      if (!de || !ate || ate < de) return toast(T("Pick a valid period"), true);
      if (para) pref("ata.updateFor." + fmt, para);
      const done = busy($("#go"), T("Writing… (~1 min)"));
      try {
        const r = await api("updates/gerar", { de, ate, formato: fmt, para, notas: $("#notas").value });
        location.hash = "#/atualizacao/" + encodeURIComponent(r.id);
        if (id === r.id) route();
      } catch (err) { done(); toast(err.message, true); }
    };
    if (!current) return;
    $("#copy").onclick = async () => {
      const text = $("#update-text")?.value ?? current.texto;
      try { await copyText(text + "\n"); toast(T("Copied, in Markdown")); } catch { toast(T("Couldn't copy"), true); }
    };
    $("#edit").onclick = async (e) => {
      const ta = $("#update-text");
      if (!ta) {
        $("#update-body").innerHTML = `<textarea id="update-text" class="update-text">${esc(current.texto)}</textarea>`;
        e.currentTarget.textContent = T("Save");
        return $("#update-text").focus();
      }
      try {
        await api("update/" + current.id, { texto: ta.value });
        current.texto = ta.value;
        $("#update-body").innerHTML = md(current.texto);
        e.currentTarget.textContent = T("Edit");
        toast(T("Saved"));
      } catch (err) { toast(err.message, true); }
    };
  },

  // #/quem?q=email&q=name: opened by the app from a calendar event
  async quem(_, params) {
    try {
      const r = await api("match?" + params.getAll("q").map((q) => "q=" + encodeURIComponent(q)).join("&"));
      location.replace("#/pessoa/" + encodeURIComponent(r.slug));
    } catch {
      location.replace("#/");
      toast(T("I don't know this person yet: they show up after the first recorded meeting."));
    }
  },

  async procurar(_, params) {
    const q = params.get("q") || "";
    $("#search").value = q;
    const hits = await api("search?q=" + encodeURIComponent(q));
    const re = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
    app.innerHTML = `<div class="page"><h1>“${esc(q)}”</h1><p class="muted">${Tn(hits.length, "{n} result", "{n} results")}</p>
      <div class="list">${hits.map((h) => {
        const href = h.kind === "reuniao" ? "#/reuniao/" + encodeURIComponent(h.stem)
          : h.kind === "pessoa" ? "#/pessoa/" + encodeURIComponent(h.stem)
          : h.stem === "compromissos" ? "#/compromissos" : "#/decisoes";
        return `<div class="item hit"><div class="body"><a class="title" href="${href}">${esc(h.titulo)}</a>
          <span class="chip">${({ reuniao: T("meeting"), pessoa: T("person") })[h.kind] || h.kind}</span> <span class="muted small">${h.count}×</span>
          <div class="meta">${esc(h.snippet).replace(re, (m) => `<mark>${m}</mark>`)}</div></div></div>`;
      }).join("") || `<div class="empty">${T("Nothing found.")}</div>`}</div></div>`;
  },
};

// ------------------------------------------------------------------ pieces

function meetingList(ms) {
  if (!ms.length) return `<div class="empty">${T("No meetings yet. Record one from the icon in the menu bar.")}</div>`;
  return `<div class="list">${ms.map((m) => `
    <div class="item"><div class="body">
      <a class="title" href="#/reuniao/${encodeURIComponent(m.stem)}">${esc(m.titulo)}</a>
      ${m.tipo ? `<span class="chip">${esc(typeLabel(m.tipo))}</span>` : ""}
      ${(m.times || []).map((tm) => `<a class="chip accent" href="#/time/${encodeURIComponent(tm.slug)}">${esc(tm.nome)}</a>`).join(" ")}
      <div class="meta">${fmtDate(m.data)} · ${m.duracao_min} min${m.participantes.length ? " · " + esc(m.participantes.join(", ")) : ""}</div>
    </div></div>`).join("")}</div>`;
}

const commitmentIndex = new Map();  // id -> commitment, for the editor

function commitmentList(cs, { showWho = true } = {}) {
  if (!cs.length) return `<p class="muted small">${T("None.@commitments")}</p>`;
  cs.forEach((c) => commitmentIndex.set(c.id, c));
  return `<div class="list">${cs.map((c) => `
    <div class="item c-item ${c.done ? "done" : ""}" data-item="${c.id}">
      <input type="checkbox" data-cid="${c.id}" ${c.done ? "checked" : ""} aria-label="${T("Done")}">
      <div class="body">
        <button class="c-open what" data-edit="${c.id}" title="${T("Edit, details, calendar")}">${showWho ? `<b>${esc(speakerLabel(c.who))}</b>: ` : ""}${esc(c.what)}</button>
        ${c.details ? `<div class="c-details">${esc(c.details.length > 160 ? c.details.slice(0, 160) + "…" : c.details)}</div>` : ""}
        <div class="meta">
          ${c.due ? `<span class="chip ${c.overdue ? "danger" : ""}">${c.overdue ? T("overdue · {date}", { date: fmtDate(c.due) }) : T("due {date}", { date: fmtDate(c.due) })}</span>` : ""}
          ${c.calendar ? `<span class="chip accent" title="${T("In the calendar")}">📅 ${esc(c.calendar)}</span>` : ""}
          ${c.stem ? `<a href="#/reuniao/${encodeURIComponent(c.stem)}">${fmtDate(c.date)}</a>` : `<span>${T("added by hand")}</span>`}
        </div>
        <div class="c-editor" hidden></div>
      </div>
    </div>`).join("")}</div>`;
}

// A meeting as Markdown, to paste somewhere else. what: "resumo" | "transcricao" | "tudo"
function meetingMarkdown(m, what) {
  const head = [`# ${m.titulo}`, "",
    [`${fmtDate(m.data)} ${m.data.slice(11)}`.trim(), m.duracao_min ? `${m.duracao_min} min` : "", typeLabel(m.tipo)].filter(Boolean).join(" · "),
    m.participantes.length ? `${T("Participants")}: ${m.participantes.join(", ")}` : ""].filter((x, i) => i < 2 || x);
  const summary = SECTIONS.filter((k) => m.secoes[k]).map((k) => `## ${sectionLabel(k)}\n\n${m.secoes[k]}`);
  const lines = m.transcricao.map((l) => `**[${clock(l.t)}] ${speakerLabel(l.who)}:** ${l.text}`).join("\n\n");
  const transcript = lines ? [`## ${T("Transcript")}\n\n${lines}`] : [];
  const body = what === "resumo" ? summary : what === "transcricao" ? transcript : [...summary, ...transcript];
  return [head.join("\n"), ...body].join("\n\n") + "\n";
}

// a click outside an open dropdown closes it
document.addEventListener("click", (e) => document.querySelectorAll("details.menu[open]").forEach((d) => { if (!d.contains(e.target)) d.open = false; }));

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return; } catch { /* fall back below */ }
  const ta = Object.assign(document.createElement("textarea"), { value: text });
  ta.style.cssText = "position:fixed;opacity:0;top:0;left:0";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  if (!ok) throw new Error("copy failed");
}

const hasBridge = () => !!window.webkit?.messageHandlers?.ata;
const bridge = (msg) => window.webkit.messageHandlers.ata.postMessage(msg);
const pref = (k, v) => { try { return v === undefined ? localStorage.getItem(k) : localStorage.setItem(k, v); } catch { return null; } };

function commitmentEditor(c) {
  const today = new Date().toISOString().slice(0, 10);
  return `<form class="c-form">
    <div class="c-grid">
      <label><span class="muted small">${T("Who")}</span><input type="text" name="who" value="${esc(c.who)}" list="people-list" required></label>
      <label><span class="muted small">${T("Due")}</span><input type="date" name="due" value="${esc(c.due || "")}"></label>
    </div>
    <label><span class="muted small">${T("What")}</span><input type="text" name="what" value="${esc(c.what)}" required></label>
    <label><span class="muted small">${T("Description")}</span><textarea name="details" rows="4" placeholder="${T("Context, links, next steps…")}">${esc(c.details)}</textarea></label>
    <div class="row"><button type="button" class="btn link danger" data-do="delete">${T("Delete")}</button><span class="spacer"></span>
      <button type="button" class="btn" data-do="cancel">${T("Cancel")}</button><button class="btn primary">${T("Save")}</button></div>
  </form>
  <div class="c-cal">
    <div class="small"><b>${T("Put in the calendar")}</b> <span class="muted">${c.calendar ? esc(T("already there: {when}", { when: c.calendar })) : T("a block to deal with it")}</span></div>
    <div class="row">
      <input type="date" name="cdate" value="${esc(c.due || today)}">
      <input type="time" name="ctime" value="${esc(pref("ata.calTime") || "09:00")}" title="${T("Empty = all day")}">
      <select name="cmin">${[15, 30, 45, 60, 90, 120].map((m) => `<option value="${m}" ${String(m) === (pref("ata.calMin") || "30") ? "selected" : ""}>${m} min</option>`).join("")}</select>
      ${hasBridge() ? `<select name="ccal"><option>…</option></select>` : ""}
      <button type="button" class="btn" data-do="calendar">${hasBridge() ? T("Add") : T("Download .ics")}</button>
    </div>
  </div>`;
}

async function openEditor(item, c) {
  const box = $(".c-editor", item);
  if (!box.hidden) { box.hidden = true; return; }
  app.querySelectorAll(".c-editor").forEach((e) => (e.hidden = true));
  box.innerHTML = commitmentEditor(c);
  box.hidden = false;
  if (!$("#people-list")) document.body.insertAdjacentHTML("beforeend", `<datalist id="people-list"></datalist>`);
  if (!$("#people-list").children.length) api("people").then((ps) => {
    $("#people-list").innerHTML = [state.owner, ...ps.map((p) => p.nome)].filter(Boolean).map((n) => `<option value="${esc(n)}">`).join("");
  });
  $("[name=what]", box).focus();
  if (hasBridge()) {
    bridge({ action: "calendars" }).then((cals) => {
      const last = pref("ata.calendar");
      $("[name=ccal]", box).innerHTML = cals.map((k) => `<option value="${esc(k.id)}" ${(last ? k.id === last : k.default) ? "selected" : ""}>${esc(k.title)} · ${esc(k.account)}</option>`).join("");
    }).catch((e) => toast(String(e.message || e), true));
  }
  const form = $(".c-form", box), val = (n) => $(`[name=${n}]`, box).value.trim();
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("commitments/edit", { id: c.id, who: val("who"), what: val("what"), due: val("due") || null, details: $("[name=details]", box).value });
      toast(T("Saved"));
      route();
    } catch (err) { toast(err.message, true); }
  };
  box.onclick = async (e) => {
    const act = e.target.closest("[data-do]")?.dataset.do;
    if (act === "cancel") box.hidden = true;
    if (act === "delete") {
      if (!confirm(T("Delete “{what}”?", { what: c.what }))) return;
      try { await api("commitments/delete", { id: c.id }); toast(T("Deleted")); route(); } catch (err) { toast(err.message, true); }
    }
    if (act === "calendar") {
      const date = val("cdate"), time = val("ctime"), minutes = Number(val("cmin"));
      if (!date) return toast(T("The date is missing"), true);
      pref("ata.calTime", time); pref("ata.calMin", String(minutes));
      const start = time ? `${date}T${time}` : date;
      const title = "✅ " + (isOwner(c.who, state.owner) ? c.what : `${c.who}: ${c.what}`);
      const notes = [c.details, c.stem ? T("Agreed in the meeting of {date}.", { date: c.date }) : "", T("Commitment recorded in Ata.")].filter(Boolean).join("\n\n");
      const when = `${fmtDate(date)}${time ? " " + time : ""}`;
      const done = busy(e.target.closest("button"), T("Adding…"));
      try {
        if (hasBridge()) {
          const cal = val("ccal");
          pref("ata.calendar", cal);
          const name = await bridge({ action: "addEvent", title, notes, start, minutes, calendar: cal });
          await api("commitments/calendar", { id: c.id, label: `${when} · ${name}` });
          toast(T("Added to the {name} calendar", { name }));
        } else {
          location.href = `/ics?id=${c.id}&start=${encodeURIComponent(start)}&min=${minutes}`;
          await api("commitments/calendar", { id: c.id, label: `${when} (.ics)` });
          toast(T("Open the downloaded .ics to put it in the calendar"));
        }
        route();
      } catch (err) { done(); toast(String(err.message || err), true); }
    }
  };
}

function bindCommitments(rerender, all) {
  app.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => {
    const c = commitmentIndex.get(b.dataset.edit);
    if (c) openEditor(b.closest(".c-item"), c);
  });
  app.querySelectorAll("[data-cid]").forEach((box) => box.onchange = async () => {
    box.disabled = true;
    try {
      const r = await api("commitments/toggle", { id: box.dataset.cid });
      box.closest(".item").classList.toggle("done", box.checked);
      const c = all?.find((x) => x.id === box.dataset.cid);
      if (c) { c.done = box.checked; c.overdue = c.overdue && !c.done; c.id = r.id; }
      commitmentIndex.set(r.id, { ...(commitmentIndex.get(box.dataset.cid) || {}), id: r.id, done: box.checked });
      box.dataset.cid = r.id;
      box.closest(".c-item").querySelector("[data-edit]").dataset.edit = r.id;
      if (rerender) setTimeout(rerender, 400);
    } catch (e) { box.checked = !box.checked; toast(e.message, true); }
    box.disabled = false;
  });
}

function sourceChip(source) {
  return {
    voice: `<span class="chip ok" title="${T("Recognized by the voice")}">✓ ${T("known voice")}</span>`,
    confirmed: `<span class="chip ok">✓ ${T("confirmed")}</span>`,
    guessed: `<span class="chip warn" title="${T("Inferred by the LLM from the conversation")}">${T("inferred")}</span>`,
    calendar: `<span class="chip warn" title="${T("1:1 in the calendar: the other voice should be the guest's")}">${T("from the calendar")}</span>`,
    unknown: `<span class="chip">${T("unidentified")}</span>`,
    "no-voice": `<span class="chip" title="${T("A meeting from before voice prints: the name stays in this meeting only")}">${T("unidentified · no voice")}</span>`,
  }[source] || "";
}

const DOC_TYPES = ".md,.markdown,.txt,.csv,.json,.yaml,.yml,.doc,.docx,.rtf,.odt,.html,.htm,.webarchive,.pdf";

function fmtSize(n) {
  return n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`;
}

function docList(docs) {
  if (!docs || !docs.length) return "";
  return `<div class="list">${docs.map((d) => `
    <div class="item">
      <div class="body"><button class="btn link doc-name" data-doc="${esc(d.name)}" data-action="abrir" title="${T("Open@file")}">${esc(d.name)}</button>
        <div class="meta">${fmtSize(d.size)} · ${fmtDate(d.date)}${d.chars ? "" : ` · <span class="chip warn">${T("no readable text")}</span>`}</div></div>
      <button class="btn link" data-doc="${esc(d.name)}" data-action="apagar" title="${T("Remove")}">✕</button>
    </div>`).join("")}</div>`;
}

async function uploadDoc(slug, file) {
  const res = await fetch("/api/upload/" + encodeURIComponent(slug), {
    method: "POST", body: file,
    headers: { "X-Ata": "1", "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" },
  });
  const data = await res.json().catch(() => ({ error: T("invalid response") }));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function briefingCard(b, label = "Briefing") {
  return `<div class="card" style="margin-bottom:22px;border-color:var(--accent)">
    <div class="row"><b>${esc(label)}</b><span class="spacer"></span><span class="muted small">${esc(T("generated {when}", { when: b.quando }))}</span></div>
    ${md(b.texto)}</div>`;
}

// ------------------------------------------------------------------ router

async function route() {
  const [path, query] = location.hash.slice(1).split("?");
  const parts = (path || "/").split("/").filter(Boolean).map(decodeURIComponent);
  const params = new URLSearchParams(query || "");
  const name = parts[0] || "equipa";
  const view = views[name] || views.equipa;
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active",
    a.dataset.nav === name || (name === "pessoa" && a.dataset.nav === "equipa") || (name === "time" && a.dataset.nav === "times") || (name === "reuniao" && a.dataset.nav === "reunioes")));
  try {
    await view(parts[1], params);
    document.title = "Ata · " + ($("h1", app)?.textContent || "");
  } catch (e) {
    app.innerHTML = `<div class="page"><h1>${T("Oops")}</h1><p class="muted">${esc(e.message)}</p><p><a href="#/">${T("Back to People")}</a></p></div>`;
  }
  if (!location.hash.includes("t=")) window.scrollTo(0, 0);
}

window.addEventListener("hashchange", route);
$("#search-form").onsubmit = (e) => {
  e.preventDefault();
  const q = $("#search").value.trim();
  if (q) location.hash = "#/procurar?q=" + encodeURIComponent(q);
};
document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "k") { e.preventDefault(); $("#search").focus(); $("#search").select(); }
});
// The language first (it names everything), then the rest.
api("settings").catch(() => ({ lang: "en" })).then((s) => {
  setLang(s.lang);
  api("overview").then((o) => {
    state.owner = o.owner;
    $("#brain-path").textContent = o.brain;
    $("#nav-abertos").textContent = o.abertos || "";
  }).catch(() => {});
  refreshReviewCount();
  route();
});
