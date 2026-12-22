"use strict";
const $ = (s, el = document) => el.querySelector(s);
const MK = {"1X2": "Resultado", "OU25": "Golos +/-2.5", "BTTS": "Ambas marcam"};
const SEL = {"1X2": {H: "Casa", D: "Empate", A: "Fora"}, "OU25": {O: "Mais 2.5", U: "Menos 2.5"}, "BTTS": {Y: "Sim", N: "Não"}};
[["CRN", "Cantos", [8.5, 9.5, 10.5]], ["CRD", "Cartões", [3.5, 4.5, 5.5]]].forEach(([p, name, lines]) => lines.forEach(l => {
  const code = p + String(l).replace(".", "");
  MK[code] = `${name} +/-${l}`;
  SEL[code] = {O: `Mais ${l}`, U: `Menos ${l}`};
}));
const pct = (x, d = 1) => x == null ? "—" : (x * 100).toFixed(d) + "%";
const num = (x, d = 2) => x == null ? "—" : Number(x).toFixed(d);
const sgn = (x, d = 1) => x == null ? "—" : `<span class="${x >= 0 ? "pos" : "neg"}">${x >= 0 ? "+" : ""}${(x * 100).toFixed(d)}%</span>`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const fmtDate = iso => new Date(iso).toLocaleString("pt-PT", {weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"});
const selName = p => `${MK[p.market]}: ${SEL[p.market][p.selection]}`;

async function api(path, opts = {}) {
  const token = localStorage.getItem("adminToken") || "";
  const r = await fetch(path, {...opts, headers: {"Content-Type": "application/json", "X-Admin-Token": token, ...(opts.headers || {})}});
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

// ------------------------------------------------------------ tabs
const loaders = {};
let current = "picks";
document.querySelectorAll("#tabs button").forEach(b => b.onclick = () => show(b.dataset.tab));
function show(tab) {
  current = tab;
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach(s => s.classList.toggle("active", s.id === "tab-" + tab));
  location.hash = tab;
  loaders[tab]?.();
}

// ------------------------------------------------------------ charts
function lineChart(series, {zero = null, labels = null} = {}) {
  const all = series.flat().filter(v => v != null);
  if (all.length < 2) return '<div class="empty">Sem dados suficientes para o gráfico.</div>';
  const W = 600, H = 220, P = 30;
  let min = Math.min(...all, zero ?? Infinity), max = Math.max(...all, zero ?? -Infinity);
  if (min === max) { min -= 1; max += 1; }
  const n = Math.max(...series.map(s => s.length));
  const x = i => P + (i / Math.max(1, n - 1)) * (W - 2 * P), y = v => H - P + 0 - ((v - min) / (max - min)) * (H - 2 * P);
  const colors = ["#38bdf8", "#22c55e", "#fbbf24", "#a78bfa", "#f87171"];
  let out = `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">`;
  if (zero != null) out += `<line x1="${P}" x2="${W - P}" y1="${y(zero)}" y2="${y(zero)}" stroke="#4b5b7a" stroke-dasharray="4 4"/>`;
  series.forEach((s, k) => {
    const pts = s.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const op = series.length > 5 ? 0.35 : 1;
    out += `<polyline fill="none" stroke="${series.length > 5 ? "#38bdf8" : colors[k % 5]}" stroke-opacity="${op}" stroke-width="${series.length > 5 ? 1 : 2}" points="${pts}"/>`;
  });
  out += `<text x="4" y="14" fill="#8b9ab4" font-size="11">${num(max, 1)}</text><text x="4" y="${H - 6}" fill="#8b9ab4" font-size="11">${num(min, 1)}</text>`;
  if (labels) out += `<text x="${P}" y="${H - 6}" fill="#8b9ab4" font-size="11">${esc(labels[0])}</text><text x="${W - P}" y="${H - 6}" text-anchor="end" fill="#8b9ab4" font-size="11">${esc(labels[1])}</text>`;
  return out + "</svg>";
}

function statsKpis(a) {
  if (!a || !a.n) return '<div class="empty">Ainda sem apostas resolvidas.</div>';
  return `<div class="grid">
    <div class="kpi"><div class="v">${a.n}</div><div class="l">Apostas</div></div>
    <div class="kpi"><div class="v">${pct(a.hit_rate)}</div><div class="l">Taxa de acerto</div></div>
    <div class="kpi"><div class="v">${num(a.avg_odds)}</div><div class="l">Odd média</div></div>
    <div class="kpi"><div class="v">${sgn(a.roi)}</div><div class="l">ROI (1u/aposta)</div></div>
    <div class="kpi"><div class="v ${a.profit_units >= 0 ? "pos" : "neg"}">${a.profit_units >= 0 ? "+" : ""}${num(a.profit_units, 1)}u</div><div class="l">Lucro</div></div>
    <div class="kpi"><div class="v">${num(a.max_drawdown_units, 1)}u</div><div class="l">Pior queda</div></div>
  </div>`;
}

function breakdown(obj, nameFn = k => k) {
  const rows = Object.entries(obj || {}).filter(([, v]) => v.n);
  if (!rows.length) return "";
  return `<div class="scroll"><table><tr><th></th><th>Apostas</th><th>Acerto</th><th>Odd média</th><th>ROI</th><th>Lucro</th></tr>
    ${rows.map(([k, v]) => `<tr><td>${esc(nameFn(k))}</td><td>${v.n}</td><td>${pct(v.hit_rate)}</td><td>${num(v.avg_odds)}</td><td>${sgn(v.roi)}</td><td>${num(v.profit_units, 1)}u</td></tr>`).join("")}</table></div>`;
}

// ------------------------------------------------------------ status
let STATUS = null;
async function loadStatus() {
  try {
    STATUS = await api("/api/status");
    const pill = $("#status-pill");
    if (STATUS.running) pill.textContent = "A analisar…";
    else if (STATUS.last_run) pill.textContent = "Atualizado " + new Date(STATUS.last_run + "Z").toLocaleString("pt-PT", {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"});
    else pill.textContent = "Sem análise ainda";
  } catch (e) { $("#status-pill").textContent = "Offline"; }
}

// ------------------------------------------------------------ oportunidades
loaders.picks = async () => {
  const el = $("#tab-picks");
  el.innerHTML = '<div class="empty">A carregar…</div>';
  const [picks, sugg] = await Promise.all([api("/api/picks").catch(() => null), api("/api/suggestions?limit=20").catch(() => [])]);
  if (!picks) { el.innerHTML = '<div class="empty">Sem ligação ao servidor.</div>'; return; }
  let h = `<div class="card"><h3>Oportunidades com valor esperado positivo</h3>
    <div class="mut">Seleções em que a probabilidade estimada (modelo + mercado, calibrada com o histórico) é maior do que a implícita na odd média. EV = probabilidade × odd − 1. Stake sugerida = Kelly fracionado (% da banca).</div></div>`;
  if (!picks.length) h += `<div class="card mut">Nenhuma aposta com valor comprovado nos próximos dias (o mercado é eficiente e o modelo ainda não o bate no backtest). Em baixo estão as <b>propostas do modelo</b> para cada jogo.</div>`;
  picks.forEach(p => {
    h += `<div class="card"><div class="match"><div><span class="badge">${esc(p.league_name)}</span><span class="mut">${fmtDate(p.kickoff)}</span></div><span class="badge go">EV ${sgn(p.ev)}</span></div>
      <div class="teams" style="margin:6px 0">${esc(p.home)} vs ${esc(p.away)}</div>
      <div class="row"><b>${selName(p)}</b> @ ${num(p.odds)}</div>
      <div class="grid" style="margin-top:8px">
        <div class="kpi"><div class="v">${pct(p.p_final)}</div><div class="l">Prob. estimada</div></div>
        <div class="kpi"><div class="v">${num(p.fair_odds)}</div><div class="l">Odd justa</div></div>
        <div class="kpi"><div class="v">${pct(p.p_market)}</div><div class="l">Prob. do mercado</div></div>
        <div class="kpi"><div class="v">${pct(p.stake, 2)}</div><div class="l">Stake sugerida</div></div>
      </div></div>`;
  });
  const props = (sugg || []).filter(x => x.kind !== "valor");
  if (props.length) {
    h += `<div class="card"><h3>Propostas do modelo</h3><div class="mut">A melhor aposta de cada jogo segundo o modelo Poisson (onde a probabilidade do modelo mais supera a da odd). Ainda <b>sem valor comprovado</b>: use stakes pequenas ou só para acompanhar.</div></div>`;
    props.forEach(p => { h += propCard(p); });
  } else if (!picks.length) {
    h += `<div class="card empty">A análise ainda está a correr ou não há jogos. Tente daqui a 1–2 minutos.</div>`;
  }
  el.innerHTML = h;
};

function propLine(p) {
  if (!p) return "";
  const tag = p.kind === "valor" ? '<span class="badge go">Aposta com valor</span>' : p.kind === "palpite" ? '<span class="badge warn-b">Proposta do modelo</span>' : '<span class="badge">Mais provável</span>';
  return `<div class="prop">${tag} <b>${selName(p)}</b>${p.odds ? ` @ ${num(p.odds)}` : ""} · prob. ${pct(p.p_model_cal ?? p.p_final)}${p.ev_model != null ? ` · EV modelo ${sgn(p.ev_model)}` : ""}</div>`;
}

function propCard(p) {
  return `<div class="card"><div class="match"><div><span class="badge">${esc(p.league_name)}</span><span class="mut">${fmtDate(p.kickoff)}</span></div></div>
    <div class="teams" style="margin:6px 0">${esc(p.home)} vs ${esc(p.away)}</div>${propLine(p)}
    <div class="mut" style="font-size:13px;margin-top:4px">Odd justa (modelo): ${num(1 / Math.max(p.p_model_cal ?? p.p_final, 1e-6))} · Prob. do mercado: ${pct(p.p_market)}</div></div>`;
}

// ------------------------------------------------------------ jogos
loaders.games = async () => {
  const el = $("#tab-games");
  el.innerHTML = '<div class="empty">A carregar…</div>';
  const fx = await api("/api/fixtures?days=7").catch(() => null);
  if (!fx) { el.innerHTML = '<div class="empty">Sem ligação ao servidor.</div>'; return; }
  if (!fx.length) { el.innerHTML = '<div class="card empty">Ainda sem jogos. Corre a primeira análise em Definições.</div>'; return; }
  const leagues = [...new Set(fx.map(f => f.league_name))];
  let h = `<div class="card row"><select id="lg-filter"><option value="">Todas as ligas (${fx.length} jogos)</option>${leagues.map(l => `<option>${esc(l)}</option>`).join("")}</select></div><div id="games-list"></div>`;
  el.innerHTML = h;
  const render = () => {
    const f = $("#lg-filter").value;
    $("#games-list").innerHTML = fx.filter(g => !f || g.league_name === f).map(gameCard).join("");
  };
  $("#lg-filter").onchange = render;
  render();
};

function gameCard(g) {
  const m = g.model || {};
  const preds = g.predictions || [];
  const has = preds.some(p => p.is_pick);
  const rowsFor = list => list.map(p => `<tr class="${p.is_pick ? "pick" : ""}"><td>${selName(p)}</td><td>${pct(p.p_model)}</td><td>${pct(p.p_market)}</td><td><b>${pct(p.p_final)}</b></td><td>${num(p.fair_odds)}</td><td>${num(p.odds)}</td><td>${p.ev == null ? "—" : sgn(p.ev)}</td></tr>`).join("");
  const rows = rowsFor(preds.filter(p => !p.market.startsWith("CR")));
  const trows = rowsFor(preds.filter(p => p.market.startsWith("CR")));
  return `<div class="card"><div class="match"><div><span class="badge">${esc(g.league_name)}</span><span class="mut">${fmtDate(g.kickoff)}</span></div>${has ? '<span class="badge go">valor</span>' : ""}${g.score ? `<b>${g.score[0]}-${g.score[1]}</b>` : ""}</div>
    <div class="teams" style="margin:6px 0">${esc(g.home)} vs ${esc(g.away)}</div>
    ${propLine(g.suggestion)}
    ${m.lh ? `<div class="mut">Golos esperados: ${num(m.lh)} – ${num(m.la)} · Resultados mais prováveis: ${(m.top_scores || []).slice(0, 3).map(s => `${s.score} (${pct(s.p, 0)})`).join(", ")}${m.known === false ? ' · <span class="warn">equipa com pouco histórico</span>' : ""}${m.corners ? `<br>Cantos esperados: ${num(m.corners.home, 1)} – ${num(m.corners.away, 1)} (total ${num(m.corners.total, 1)})` : ""}${m.cards ? ` · Cartões esperados: ${num(m.cards.total, 1)}` : ""}</div>` : '<div class="mut">Sem modelo para esta liga.</div>'}
    ${rows ? `<details style="margin-top:8px"><summary>Probabilidades, odds justas e EV</summary><div class="scroll"><table><tr><th>Mercado</th><th>Modelo</th><th>Mercado</th><th>Final</th><th>Odd justa</th><th>Odd</th><th>EV</th></tr>${rows}</table></div></details>` : ""}
    ${trows ? `<details><summary>Cantos e cartões</summary><div class="scroll"><table><tr><th>Mercado</th><th>Modelo</th><th>Mercado</th><th>Final</th><th>Odd justa</th><th>Odd</th><th>EV</th></tr>${trows}</table></div></details>` : ""}
  </div>`;
}

// ------------------------------------------------------------ apostas (golos esperados por equipa)
const betName = b => `${b.team_name} ${b.side === "O" ? "marca mais de" : "marca menos de"} ${b.line} golo${b.line > 1 ? "s" : ""}`;
const typeName = k => `${k[0] === "O" ? "Mais" : "Menos"} ${k.slice(1)}`;

function strategyTable(st) {
  if (!st || !st.all || !st.all.n) return '<div class="mut">Ainda sem dados.</div>';
  const row = (name, v) => v && v.n ? `<tr><td>${name}</td><td>${v.n}</td><td>${pct(v.hit_rate)}</td><td>${pct(v.avg_prob)}</td><td><b>${num(v.break_even_odds)}</b></td></tr>` : "";
  return `<div class="scroll"><table><tr><th>Tipo</th><th>Apostas</th><th>Acerto</th><th>Prob. média</th><th>Odd mínima</th></tr>
    ${row("Todas", st.all)}${row("Menos favoritas", st.underdog)}${row("Favoritas", st.favourite)}
    ${Object.entries(st.by_type || {}).map(([k, v]) => row(typeName(k), v)).join("")}</table></div>
    <div class="mut" style="font-size:13px;margin-top:6px">Odd mínima = 1 / taxa de acerto. Só há lucro a longo prazo se a casa de apostas pagar mais do que este valor.</div>`;
}

loaders.bets = async () => {
  const el = $("#tab-bets");
  el.innerHTML = '<div class="empty">A carregar…</div>';
  const d = await api("/api/apostas").catch(() => null);
  if (!d) { el.innerHTML = '<div class="empty">Sem ligação ao servidor.</div>'; return; }
  const list = d.upcoming;
  let h = `<div class="card"><h3>Apostas pelos golos esperados</h3><div class="mut">
    Para a equipa <b>menos favorita</b> de cada jogo, compara os golos esperados (da análise em Jogos) com a linha mais próxima (0.5, 1.5 ou 2.5).
    Se os golos esperados estão acima da linha, aposta em <b>Mais</b>; se estão abaixo, em <b>Menos</b>. Só entra se a distância for pelo menos ${d.rules.margin}.
    Ex.: 0.71 → marca mais de 0.5; 1.29 → marca menos de 1.5; 1.61 → marca mais de 1.5. Apostas simples. Só entram probabilidades entre ${pct(d.rules.p_min, 0)} e ${pct(d.rules.p_max, 0)}.</div>
</div>`;
  if (!list.length) h += '<div class="card empty">Sem apostas para os próximos jogos (ou a análise ainda está a correr).</div>';
  list.forEach(b => {
    h += `<div class="card"><div class="match"><div><span class="badge">${esc(b.league_name)}</span><span class="mut">${fmtDate(b.kickoff)}</span></div>${b.underdog ? '<span class="badge warn-b">menos favorita</span>' : '<span class="badge">favorita</span>'}</div>
      <div class="teams" style="margin:6px 0">${esc(b.home)} vs ${esc(b.away)}</div>
      <div class="prop"><b>${esc(betName(b))}</b></div>
      <div class="grid" style="margin-top:8px">
        <div class="kpi"><div class="v">${num(b.lam)}</div><div class="l">Golos esperados</div></div>
        <div class="kpi"><div class="v">${pct(b.p)}</div><div class="l">Probabilidade</div></div>
        <div class="kpi"><div class="v">${num(b.fair_odds)}</div><div class="l">Odd justa (aceitar acima)</div></div>
      </div></div>`;
  });
  h += `<div class="card"><h3>Teste histórico da estratégia ${d.backtest.seasons ? "(" + d.backtest.seasons.map(x => "20" + x.slice(0, 2) + "/" + x.slice(2)).join(", ") + ")" : ""}</h3>${strategyTable(d.backtest)}</div>
    <div class="card"><h3>Resultados reais</h3>${strategyTable(d.live_stats)}
    ${d.recent.length ? `<div class="scroll" style="margin-top:8px"><table><tr><th>Jogo</th><th>Aposta</th><th>Golos</th><th>Res.</th></tr>${d.recent.slice(0, 40).map(b => `<tr><td>${new Date(b.kickoff).toLocaleDateString("pt-PT")} ${esc(b.home)} – ${esc(b.away)}</td><td>${esc(betName(b))}</td><td>${b.goals ?? "—"}</td><td>${b.result === 1 ? '<span class="pos">✔</span>' : '<span class="neg">✘</span>'}</td></tr>`).join("")}</table></div>` : ""}</div>`;
  el.innerHTML = h;
};

// ------------------------------------------------------------ histórico
loaders.history = async () => {
  const el = $("#tab-history");
  el.innerHTML = '<div class="empty">A carregar…</div>';
  const [h, ap] = await Promise.all([api("/api/history").catch(() => null), api("/api/apostas").catch(() => null)]);
  if (!h) { el.innerHTML = '<div class="empty">Sem ligação ao servidor.</div>'; return; }
  const s = h.stats;
  let top = "";
  if (ap) {
    const ls = ap.live_stats.all || {};
    const byDay = {};
    ap.recent.forEach(b => { const d = new Date(b.kickoff).toLocaleDateString("pt-PT", {weekday: "short", day: "2-digit", month: "2-digit"}); (byDay[d] = byDay[d] || []).push(b); });
    top = `<div class="card"><h3>Histórico das apostas (separador Apostas)</h3>
      ${ls.n ? `<div class="grid"><div class="kpi"><div class="v">${ls.n}</div><div class="l">Apostas resolvidas</div></div>
        <div class="kpi"><div class="v pos">${Math.round(ls.n * ls.hit_rate)}</div><div class="l">Acertos</div></div>
        <div class="kpi"><div class="v">${pct(ls.hit_rate)}</div><div class="l">Taxa de acerto</div></div>
        <div class="kpi"><div class="v">${num(ls.break_even_odds)}</div><div class="l">Odd mínima p/ lucro</div></div></div>` : '<div class="mut">Ainda sem apostas resolvidas.</div>'}</div>
      ${Object.entries(byDay).map(([d, list]) => `<div class="card"><h3>${d} · ${list.filter(b => b.result === 1).length}/${list.length} certas</h3><div class="scroll"><table><tr><th>Aposta</th><th>Golos</th><th></th></tr>
        ${list.map(b => `<tr><td style="white-space:normal"><b>${esc(b.team_name)} ${b.side === "O" ? "mais" : "menos"} ${b.line}</b><br><span class="mut" style="font-size:12px">${esc(b.home)} – ${esc(b.away)}</span></td><td>${b.goals ?? "—"}</td><td>${b.result === 1 ? '<span class="pos">✔</span>' : '<span class="neg">✘</span>'}</td></tr>`).join("")}</table></div></div>`).join("")}`;
  }
  el.innerHTML = top + `<div class="card"><h3>Apostas com valor (EV) da app</h3><div class="mut" style="margin-bottom:8px">${h.pending} apostas à espera de resultado.</div>${statsKpis(s.all)}</div>
    <div class="card"><h3>Evolução (unidades)</h3>${lineChart([s.curve.map(c => c[1])], {zero: 0, labels: s.curve.length ? [s.curve[0][0], s.curve[s.curve.length - 1][0]] : null})}</div>
    <div class="card"><h3>Por mercado</h3>${breakdown(s.by_market, k => MK[k]) || '<div class="mut">—</div>'}</div>
    <div class="card"><h3>Por liga</h3>${breakdown(s.by_league, k => STATUS?.leagues?.[k] || k) || '<div class="mut">—</div>'}</div>
    <div class="card"><h3>Últimas apostas</h3><div class="scroll"><table><tr><th>Jogo</th><th>Seleção</th><th>Odd</th><th>Prob.</th><th>EV</th><th>Res.</th></tr>
    ${h.recent.map(p => `<tr><td>${new Date(p.kickoff).toLocaleDateString("pt-PT")} ${esc(p.home)} – ${esc(p.away)}</td><td>${selName(p)}</td><td>${num(p.odds)}</td><td>${pct(p.p_final)}</td><td>${sgn(p.ev)}</td><td>${p.result === 1 ? '<span class="pos">✔</span>' : '<span class="neg">✘</span>'}</td></tr>`).join("")}</table></div></div>`;
};

// ------------------------------------------------------------ backtest
loaders.backtest = async () => {
  const el = $("#tab-backtest");
  el.innerHTML = '<div class="empty">A carregar…</div>';
  const b = await api("/api/backtest").catch(() => null);
  if (!b || !b.picks) { el.innerHTML = '<div class="card empty">O backtest corre automaticamente na primeira análise (ou em Definições).</div>'; return; }
  const s = b.picks;
  el.innerHTML = `<div class="card"><h3>Rentabilidade histórica (épocas ${b.seasons.map(x => "20" + x.slice(0, 2) + "/" + x.slice(2)).join(", ")})</h3>
    <div class="mut" style="margin-bottom:8px">${esc(b.note)} ${b.n_matches} jogos simulados.</div>${statsKpis(s.all)}</div>
    <div class="card"><h3>Lucro acumulado (unidades)</h3>${lineChart([s.curve.map(c => c[1])], {zero: 0, labels: s.curve.length ? [s.curve[0][0], s.curve[s.curve.length - 1][0]] : null})}</div>
    <div class="card"><h3>Por mercado</h3>${breakdown(s.by_market, k => MK[k])}</div>
    <div class="card"><h3>Por liga</h3>${breakdown(s.by_league, k => STATUS?.leagues?.[k] || k)}</div>
    <div class="card mut">Como ler: um ROI positivo num backtest não garante lucro futuro. Uma amostra pequena (menos de ~500 apostas) tem muita variância; olhe também para a pior queda.</div>`;
};

// ------------------------------------------------------------ banca
loaders.bankroll = () => {
  const el = $("#tab-bankroll");
  if (el.dataset.ready) return;
  el.dataset.ready = 1;
  el.innerHTML = `<div class="card"><h3>Simulador de gestão de banca</h3>
    <div class="mut" style="margin-bottom:10px">Aplica uma estratégia de stake às apostas já resolvidas (backtest ou reais) e simula milhares de futuros possíveis.</div>
    <div class="form">
      <div><label>Fonte</label><select id="bk-source"><option value="backtest">Backtest histórico</option><option value="live">Apostas reais da app</option></select></div>
      <div><label>Mercado</label><select id="bk-market"><option value="">Todos</option><option value="1X2">Resultado</option><option value="OU25">Golos +/-2.5</option><option value="BTTS">Ambas marcam</option>${Object.keys(MK).filter(k => k.startsWith("CR")).map(k => `<option value="${k}">${MK[k]}</option>`).join("")}</select></div>
      <div><label>Banca inicial (€)</label><input id="bk-initial" type="number" value="1000" min="1"></div>
      <div><label>Método</label><select id="bk-method"><option value="flat">Stake fixa (% banca inicial)</option><option value="percent">% da banca atual</option><option value="kelly">Kelly fracionado</option></select></div>
      <div><label>Stake (% banca)</label><input id="bk-value" type="number" value="1" step="0.1" min="0.1"></div>
      <div><label>Fração de Kelly</label><input id="bk-kelly" type="number" value="0.25" step="0.05" min="0.05" max="1"></div>
      <div><label>Stake máx. (% banca)</label><input id="bk-max" type="number" value="5" step="0.5"></div>
      <div><label>Simulação</label><select id="bk-mode"><option value="bootstrap">Realista (reamostrar histórico)</option><option value="model">Teórica (prob. do modelo)</option></select></div>
      <div><label>Nº de apostas a simular</label><input id="bk-n" type="number" value="500" min="50" max="3000"></div>
    </div>
    <button class="btn" id="bk-run">Simular</button></div><div id="bk-out"></div>`;
  $("#bk-run").onclick = async () => {
    const out = $("#bk-out");
    out.innerHTML = '<div class="empty">A simular…</div>';
    const body = {source: $("#bk-source").value, market: $("#bk-market").value || null, initial: +$("#bk-initial").value,
      method: $("#bk-method").value, value: +$("#bk-value").value / 100, kelly_mult: +$("#bk-kelly").value,
      max_pct: +$("#bk-max").value / 100, mode: $("#bk-mode").value, n_bets: +$("#bk-n").value, n_sims: 1000, simulate: true};
    try {
      const r = await api("/api/bankroll", {method: "POST", body: JSON.stringify(body)});
      if (r.error) { out.innerHTML = `<div class="card empty">${esc(r.error)}</div>`; return; }
      const rp = r.replay, mc = r.monte_carlo;
      out.innerHTML = `<div class="card"><h3>Reaplicado ao histórico (${rp.n_bets} apostas)</h3><div class="grid">
        <div class="kpi"><div class="v">${num(rp.final, 0)} €</div><div class="l">Banca final</div></div>
        <div class="kpi"><div class="v">${sgn(rp.growth)}</div><div class="l">Crescimento</div></div>
        <div class="kpi"><div class="v">${sgn(rp.yield)}</div><div class="l">Yield</div></div>
        <div class="kpi"><div class="v neg">-${pct(rp.max_drawdown)}</div><div class="l">Pior queda</div></div></div>
        ${lineChart([rp.curve], {zero: rp.initial})}</div>
        <div class="card"><h3>Monte Carlo: ${mc.n_sims} futuros de ${mc.n_bets} apostas</h3><div class="grid">
        <div class="kpi"><div class="v">${num(mc.final_median, 0)} €</div><div class="l">Mediana final</div></div>
        <div class="kpi"><div class="v">${num(mc.final_p5, 0)} – ${num(mc.final_p95, 0)}</div><div class="l">Intervalo 90%</div></div>
        <div class="kpi"><div class="v">${pct(mc.prob_profit)}</div><div class="l">Prob. de lucro</div></div>
        <div class="kpi"><div class="v">${pct(mc.prob_lose_half)}</div><div class="l">Prob. perder ≥50%</div></div>
        <div class="kpi"><div class="v">${pct(mc.prob_ruin)}</div><div class="l">Prob. de ruína</div></div>
        <div class="kpi"><div class="v">-${pct(mc.drawdown_median)}</div><div class="l">Queda mediana</div></div></div>
        ${lineChart(mc.sample_paths, {zero: mc.initial})}
        <div class="mut">Base: ${mc.source_bets} apostas, acerto ${pct(mc.source_hit_rate)}, ROI ${sgn(mc.source_roi)}.</div></div>`;
    } catch (e) { out.innerHTML = `<div class="card empty">${esc(e.message)}</div>`; }
  };
};

// ------------------------------------------------------------ modelo
loaders.model = async () => {
  const el = $("#tab-model");
  el.innerHTML = '<div class="empty">A carregar…</div>';
  const st = await api("/api/learning").catch(() => null);
  if (!st) { el.innerHTML = '<div class="empty">Sem ligação ao servidor.</div>'; return; }
  let h = `<div class="card"><h3>Como a app aprende</h3><div class="mut">
    1) <b>Poisson + Dixon-Coles</b> por liga, com mais peso aos jogos recentes, estima golos esperados de cada equipa.<br>
    2) <b>Calibração</b>: compara probabilidades previstas com o que aconteceu e corrige enviesamentos.<br>
    3) <b>Peso modelo/mercado</b>: aprende quanto confiar no modelo versus nas odds.<br>
    4) <b>Margem mínima de EV</b>: escolhida pelo histórico de ROI com margem de segurança estatística.<br>
    Atualizado: ${st.updated_at ? new Date(st.updated_at + "Z").toLocaleString("pt-PT") : "ainda não"}.</div></div>`;
  for (const [m, s] of Object.entries(st.markets)) {
    const met = (st.metrics || {})[m] || {};
    h += `<div class="card"><h3>${MK[m]}</h3><div class="grid">
      <div class="kpi"><div class="v">${s.n}</div><div class="l">Previsões resolvidas</div></div>
      <div class="kpi"><div class="v">${pct(s.blend, 0)}</div><div class="l">Peso do modelo</div></div>
      <div class="kpi"><div class="v">${pct(s.min_edge, 0)}</div><div class="l">EV mínimo</div></div>
      <div class="kpi"><div class="v">${s.calib ? num(s.calib[0]) + " / " + num(s.calib[1]) : "—"}</div><div class="l">Calibração (a / b)</div></div>
      <div class="kpi"><div class="v">${num(met.logloss_model_same ?? met.logloss_model, 4)}</div><div class="l">Log-loss modelo</div></div>
      <div class="kpi"><div class="v">${num(met.logloss_market, 4)}</div><div class="l">Log-loss mercado</div></div></div>
      ${met.final_reliability?.length ? `<details style="margin-top:8px"><summary>Fiabilidade (previsto vs observado)</summary><div class="scroll"><table><tr><th>Faixa</th><th>N</th><th>Previsto</th><th>Observado</th></tr>${met.final_reliability.map(r => `<tr><td>${r.bin}</td><td>${r.n}</td><td>${pct(r.pred)}</td><td>${pct(r.obs)}</td></tr>`).join("")}</table></div></details>` : ""}
      ${met.edge_table ? `<details><summary>ROI histórico por margem mínima de EV</summary><div class="scroll"><table><tr><th>EV ≥</th><th>Apostas</th><th>ROI</th><th>ROI − 1 erro</th></tr>${met.edge_table.map(r => `<tr><td>${pct(r[0], 0)}</td><td>${r[1]}</td><td>${r[2] == null ? "—" : sgn(r[2])}</td><td>${r[3] == null ? "—" : sgn(r[3])}</td></tr>`).join("")}</table></div></details>` : ""}
    </div>`;
  }
  el.innerHTML = h;
};

// ------------------------------------------------------------ definições
loaders.settings = async () => {
  await loadStatus();
  const el = $("#tab-settings");
  const s = STATUS || {};
  el.innerHTML = `<div class="card"><h3>Estado</h3><div class="grid">
      <div class="kpi"><div class="v" style="font-size:14px">${esc(s.data_source || "—")}</div><div class="l">Fonte de dados</div></div>
      <div class="kpi"><div class="v">${s.counts?.fixtures ?? "—"}</div><div class="l">Jogos guardados</div></div>
      <div class="kpi"><div class="v">${s.counts?.live_predictions ?? "—"}</div><div class="l">Previsões reais</div></div>
      <div class="kpi"><div class="v">${s.counts?.backtest_predictions ?? "—"}</div><div class="l">Previsões backtest</div></div>
      <div class="kpi"><div class="v">${esc(s.database || "—")}</div><div class="l">Base de dados</div></div>
      <div class="kpi"><div class="v">${s.api_football?.remaining ?? "—"}</div><div class="l">Pedidos API-Football restantes</div></div></div>
      ${s.database === "sqlite" ? '<p class="warn">Atenção: sem DATABASE_URL o histórico perde-se quando o servidor reinicia. Configure uma base PostgreSQL (ver README).</p>' : ""}
      <div class="mut">Ligas: ${Object.values(s.leagues || {}).map(esc).join(", ")}</div></div>
    <div class="card"><h3>Ações de administração</h3>
      <label>Token de administração (ADMIN_TOKEN definido no Render)</label>
      <div class="row"><input id="tok" type="password" value="${esc(localStorage.getItem("adminToken") || "")}" style="flex:1"><button class="btn ghost" id="tok-save">Guardar</button></div>
      <div class="row" style="margin-top:10px"><button class="btn" id="run-now">Analisar agora</button><button class="btn ghost" id="run-bt">Refazer backtest</button></div>
      <div id="run-msg" class="mut" style="margin-top:8px"></div></div>
    <div class="card"><h3>Registo da última execução ${s.last_run_info ? `(${esc(s.last_run_info.kind)}, ${esc(s.last_run_info.status)})` : ""}</h3><pre>${esc(s.last_run_info?.log || "—")}</pre></div>`;
  $("#tok-save").onclick = () => { localStorage.setItem("adminToken", $("#tok").value.trim()); $("#run-msg").textContent = "Token guardado neste dispositivo."; };
  const trigger = async path => {
    localStorage.setItem("adminToken", $("#tok").value.trim());
    try { const r = await api(path, {method: "POST"}); $("#run-msg").textContent = r.started ? "Iniciado. Pode demorar alguns minutos; esta página atualiza sozinha." : r.message; poll(); }
    catch (e) { $("#run-msg").textContent = "Erro: " + e.message; }
  };
  $("#run-now").onclick = () => trigger("/api/run");
  $("#run-bt").onclick = () => trigger("/api/backtest/run");
};

let pollTimer = null;
function poll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    await loadStatus();
    if (current === "settings") loaders.settings();
    if (STATUS?.running) poll(); else loaders[current]?.();
  }, 4000);
}

// ------------------------------------------------------------ PWA
let deferred = null;
window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); deferred = e; $("#install-btn").classList.remove("hidden"); });
$("#install-btn").onclick = async () => { if (!deferred) return; deferred.prompt(); await deferred.userChoice; deferred = null; $("#install-btn").classList.add("hidden"); };
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");

loadStatus().then(() => { if (STATUS?.running) poll(); });
show((location.hash || "#picks").slice(1) in loaders ? location.hash.slice(1) : "picks");
