"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const eur = x => (x >= 0 ? "" : "−") + Math.abs(x).toFixed(2).replace(".", ",") + " €";
const odd = x => Number(x).toFixed(2).replace(".", ",");
const pct = x => Math.round(x * 100) + "%";
const time = iso => new Date(iso + "Z").toLocaleTimeString("pt-PT", {hour: "2-digit", minute: "2-digit"});
const dayKey = iso => new Date(iso + "Z").toLocaleDateString("sv-SE");
const dayName = key => {
  const t = new Date(); const k = d => d.toLocaleDateString("sv-SE");
  const add = n => { const d = new Date(t); d.setDate(d.getDate() + n); return k(d); };
  if (key === k(t)) return "Hoje";
  if (key === add(1)) return "Amanhã";
  if (key === add(-1)) return "Ontem";
  return new Date(key + "T12:00").toLocaleDateString("pt-PT", {weekday: "long", day: "2-digit", month: "2-digit"});
};
// Apostas II: os mesmos jogos, com "favorito ganha ou empata + ambas marcam"
const toCombo = all => all.filter(b => b.combo).map(b => ({...b, ...b.combo, isCombo: true}));
const comboText = b => `${b.fav === "H" ? b.home : b.away} ganha ou empata (${b.fav === "H" ? "1X" : "X2"}) + ambas marcam`;
const betText = b => b.isCombo ? comboText(b) : `${b.team_name} ${b.side === "O" ? "mais" : "menos"} de ${String(b.line).replace(".", ",")} golos`;

let DATA = null;
document.querySelectorAll("nav button").forEach(b => b.onclick = () => {
  document.querySelectorAll("nav button").forEach(x => x.classList.toggle("on", x === b));
  document.querySelectorAll("main section").forEach(s => s.hidden = s.id !== b.dataset.tab);
});

function groupByDay(list) {
  const g = {};
  list.forEach(b => (g[dayKey(b.kickoff)] = g[dayKey(b.kickoff)] || []).push(b));
  return g;
}

// as apostas de cada dia aparecem na véspera, às 18h
const shownAt = iso => { const d = new Date(iso + "Z"); return new Date(d.getFullYear(), d.getMonth(), d.getDate() - 1, 18).getTime(); };

function renderBets(all) {
  const now = Date.now();
  const up = all.filter(b => b.result == null && new Date(b.kickoff + "Z").getTime() > now - 2 * 3600e3 && now >= shownAt(b.kickoff))
                .sort((a, b) => a.kickoff.localeCompare(b.kickoff));
  if (!up.length) return '<div class="empty">Sem apostas neste momento.<br>As apostas de cada dia aparecem na véspera, às 18h.</div>';
  return Object.entries(groupByDay(up)).map(([d, list]) => `<h2>${dayName(d)}</h2>` + list.map(b => `
    <div class="card"><div class="row"><span class="sub">${time(b.kickoff)} · ${esc(b.country)}</span><span class="pill">${pct(b.p)}</span></div>
      <div class="sub" style="margin:4px 0">${esc(b.home)} – ${esc(b.away)}</div>
      <div class="bet">${esc(betText(b))}</div>
      <div class="sub">${b.isCombo ? "" : `Golos esperados ${odd(b.lam)} · `}aceitar odd ≥ <b>${odd(b.fair_odds)}</b></div></div>`).join("")).join("");
}

const stakeOf = (b, bk) => b.stake || bk.stake;
const profitOf = (b, bk) => b.result ? stakeOf(b, bk) * (b.odds - 1) : -stakeOf(b, bk);
const sign = x => (x >= 0 ? "+" : "") + eur(x);

function renderHist(all, bk) {
  const done = all.filter(b => b.result === 0 || b.result === 1).sort((a, b) => a.kickoff.localeCompare(b.kickoff));
  if (!done.length) return '<div class="empty">Ainda sem apostas terminadas.</div>';
  // fecho mensal com conta corrente: a banca passa de um mês para o seguinte
  const months = []; let bal = bk.start;
  for (const b of done) {
    const k = dayKey(b.kickoff).slice(0, 7);
    let m = months[months.length - 1];
    if (!m || m.key !== k) { m = {key: k, open: bal, bets: [], wins: 0, profit: 0}; months.push(m); }
    const p = profitOf(b, bk); bal += p; m.profit += p; m.wins += b.result; m.bets.push(b); m.close = bal;
  }
  const wins = done.filter(b => b.result === 1).length, thisMonth = dayKey(new Date().toISOString().slice(0, 19)).slice(0, 7);
  let h = `<div class="kpis"><div class="kpi"><b>${wins}/${done.length}</b><span>Apostas certas (total)</span></div>
    <div class="kpi"><b>${pct(wins / done.length)}</b><span>Taxa de acerto</span></div></div>`;
  for (const m of months.reverse()) {
    const name = new Date(m.key + "-15T12:00").toLocaleDateString("pt-PT", {month: "long", year: "numeric"}).replace(/^./, c => c.toUpperCase());
    const live = m.key >= thisMonth;
    h += `<h2 class="month">${name}${live ? " · em curso" : " · fechado"}</h2>
      <div class="card close"><div class="row"><span class="sub">Banca no início</span><b>${eur(m.open)}</b></div>
        <div class="row"><span class="sub">Apostas certas</span><b>${m.wins}/${m.bets.length} (${pct(m.wins / m.bets.length)})</b></div>
        <div class="row"><span class="sub">Resultado do mês</span><b class="${m.profit >= 0 ? "ok" : "bad"}">${sign(m.profit)}</b></div>
        <div class="row"><span class="sub">${live ? "Banca atual" : "Banca no fecho"}</span><b class="${m.close >= m.open ? "ok" : "bad"}">${eur(m.close)}</b></div></div>`;
    for (const [d, list] of Object.entries(groupByDay([...m.bets].reverse()))) {
      const w = list.filter(b => b.result === 1).length;
      h += `<h3>${dayName(d)} · ${w}/${list.length}</h3>` + list.map(b => `
        <div class="card row"><div><div style="font-weight:600">${esc(betText(b))}</div>
          <div class="sub">${esc(b.home)} ${esc(b.score || "")} ${esc(b.away)}${b.extra_time ? " (aos 90 min)" : ""} · ${sign(profitOf(b, bk))}</div></div>
          <div class="res ${b.result ? "ok" : "bad"}">${b.result ? "✔" : "✘"}</div></div>`).join("");
    }
  }
  return h;
}

function chart(curve, start) {
  const v = [start, ...curve.map(c => c.balance)];
  if (v.length < 2) return "";
  const W = 600, H = 180, P = 14, min = Math.min(...v), max = Math.max(...v), r = (max - min) || 1;
  const x = i => P + i * (W - 2 * P) / (v.length - 1), y = val => H - P - (val - min) / r * (H - 2 * P);
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><line x1="${P}" x2="${W - P}" y1="${y(start)}" y2="${y(start)}" stroke="#4b5b7a" stroke-dasharray="4 4"/>
    <polyline fill="none" stroke="#22c55e" stroke-width="3" points="${v.map((val, i) => x(i).toFixed(1) + "," + y(val).toFixed(1)).join(" ")}"/></svg>`;
}

function renderBank(all, bk) {
  const done = all.filter(b => b.result === 0 || b.result === 1).sort((a, b) => b.kickoff.localeCompare(a.kickoff));
  let h = `<div class="kpis"><div class="kpi"><b class="${bk.balance >= bk.start ? "ok" : "bad"}">${eur(bk.balance)}</b><span>Banca atual</span></div>
    <div class="kpi"><b class="${bk.profit >= 0 ? "ok" : "bad"}">${bk.profit >= 0 ? "+" : ""}${eur(bk.profit)}</b><span>Lucro desde ${new Date(bk.start_date).toLocaleDateString("pt-PT")}</span></div></div>
    <div class="card">${chart(bk.curve, bk.start) || '<div class="empty">O gráfico aparece com as primeiras apostas.</div>'}
    <div class="sub" style="margin-top:8px">Começa com ${eur(bk.start)}. Aposta atual: ${eur(bk.stake)} por aposta simples; cada aposta passada mantém o valor que tinha. A odd usada é uma estimativa da casa (odd justa × ${String(bk.odds_factor).replace(".", ",")}).</div></div>`;
  h += done.map(b => {
    const st = stakeOf(b, bk), p = profitOf(b, bk);
    return `<div class="card row"><div><div style="font-weight:600">${esc(betText(b))}</div><div class="sub">${new Date(b.kickoff + "Z").toLocaleDateString("pt-PT")} · ${eur(st)} a ${odd(b.odds)}</div></div>
      <div class="${p >= 0 ? "ok" : "bad"}" style="font-weight:700">${p >= 0 ? "+" : ""}${eur(p)}</div></div>`;
  }).join("");
  return h;
}

async function load() {
  try {
    // dados sempre frescos, gravados pelo GitHub 3x por dia (funciona em qualquer alojamento)
    const urls = ["https://raw.githubusercontent.com/Jf19711/futebol-predictor-2.0/main/docs/data/bets.json?t=" + Date.now(),
                  "data/bets.json?t=" + Date.now()];
    for (const u of urls) {
      try { const r = await fetch(u, {cache: "no-store"}); if (r.ok) { DATA = await r.json(); break; } } catch (e) { /* tenta a seguinte */ }
    }
    if (!DATA) throw new Error("sem dados");
  } catch (e) {
    $("#bets").innerHTML = '<div class="empty">Sem ligação. A mostrar a última versão guardada.</div>';
    return;
  }
  const all = Object.values(DATA.bets || {});
  $("#upd").textContent = "Atualizado " + new Date(DATA.updated_at).toLocaleString("pt-PT", {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"});
  $("#bets").innerHTML = renderBets(all);
  $("#hist").innerHTML = renderHist(all, DATA.bank);
  const all2 = toCombo(all);
  $("#bets2").innerHTML = renderBets(all2);
  $("#hist2").innerHTML = renderHist(all2, DATA.bank) +
    (all2.some(b => b.result === 0 || b.result === 1) ? '<div class="sub note">Simulação à parte: começa com ' + eur(DATA.bank.start) + ", com os mesmos valores por aposta e odds estimadas, e não mexe no separador Banca." +
      (all2.some(b => b.retro) ? " Os jogos até 22/12 foram calculados depois de jogados, só com dados anteriores a cada jogo." : "") + "</div>" : "");
  $("#bank").innerHTML = renderBank(all, DATA.bank);
}
load();
setInterval(() => { if (!document.hidden) load(); }, 5 * 60e3);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");
if (location.hash) document.querySelector(`nav button[data-tab="${location.hash.slice(1)}"]`)?.click();
