"""Simulador de gestão de banca."""
import numpy as np

METHODS = ("flat", "percent", "kelly")


def _stake(method, bank, initial, p, odds, value, kelly_mult, max_pct):
    if method == "flat":
        s = initial * value
    elif method == "percent":
        s = bank * value
    else:  # kelly fracionado
        b = odds - 1
        f = max(0.0, (b * p - (1 - p)) / b) if b > 0 else 0.0
        s = bank * min(f * kelly_mult, max_pct)
    return min(s, bank)


def replay(picks: list[dict], initial=1000.0, method="flat", value=0.01, kelly_mult=0.25, max_pct=0.05):
    """Reaplica a estratégia de stake aos prognósticos já resolvidos, por ordem cronológica."""
    bank, peak, max_dd = initial, initial, 0.0
    curve = [initial]
    staked = 0.0
    for x in picks:
        s = _stake(method, bank, initial, x["p_final"], x["odds"], value, kelly_mult, max_pct)
        staked += s
        bank += s * (x["odds"] - 1) if x["result"] == 1 else -s
        peak = max(peak, bank)
        max_dd = max(max_dd, (peak - bank) / peak if peak > 0 else 0)
        curve.append(round(bank, 2))
        if bank <= 0.01:
            break
    step = max(1, len(curve) // 400)
    return {"initial": initial, "final": round(bank, 2), "profit": round(bank - initial, 2),
            "growth": round(bank / initial - 1, 4), "n_bets": len(picks), "staked": round(staked, 2),
            "yield": round((bank - initial) / staked, 4) if staked else 0.0,
            "max_drawdown": round(max_dd, 4), "curve": curve[::step] + [curve[-1]]}


def monte_carlo(picks: list[dict], initial=1000.0, method="flat", value=0.01, kelly_mult=0.25,
                max_pct=0.05, n_bets=500, n_sims=2000, mode="bootstrap", seed=42):
    """Simula muitas sequências futuras.

    mode="bootstrap": reamostra apostas reais (odd + resultado) do histórico -> realista.
    mode="model": usa a probabilidade do modelo como verdade -> otimista (mostra o teto teórico).
    """
    if not picks:
        return {"error": "Sem apostas resolvidas para simular."}
    rng = np.random.default_rng(seed)
    odds = np.array([x["odds"] for x in picks])
    pf = np.array([x["p_final"] for x in picks])
    res = np.array([x["result"] for x in picks])
    finals = np.empty(n_sims)
    dds = np.empty(n_sims)
    sample_paths = []
    for k in range(n_sims):
        idx = rng.integers(0, len(picks), n_bets)
        o, p = odds[idx], pf[idx]
        won = res[idx] == 1 if mode == "bootstrap" else rng.random(n_bets) < p
        bank, peak, dd = initial, initial, 0.0
        path = [initial] if k < 30 else None
        for j in range(n_bets):
            s = _stake(method, bank, initial, p[j], o[j], value, kelly_mult, max_pct)
            bank += s * (o[j] - 1) if won[j] else -s
            if bank > peak:
                peak = bank
            dd = max(dd, (peak - bank) / peak)
            if path is not None and j % max(1, n_bets // 100) == 0:
                path.append(round(bank, 2))
            if bank <= 0.01:
                bank = 0.0
                break
        finals[k], dds[k] = bank, dd
        if path is not None:
            sample_paths.append(path)
    pct = lambda a, q: round(float(np.percentile(a, q)), 2)  # noqa: E731
    return {
        "mode": mode, "n_bets": n_bets, "n_sims": n_sims, "initial": initial,
        "final_p5": pct(finals, 5), "final_p25": pct(finals, 25), "final_median": pct(finals, 50),
        "final_p75": pct(finals, 75), "final_p95": pct(finals, 95), "final_mean": round(float(finals.mean()), 2),
        "prob_profit": round(float((finals > initial).mean()), 4),
        "prob_lose_half": round(float((finals < initial * 0.5).mean()), 4),
        "prob_ruin": round(float((finals < initial * 0.05).mean()), 4),
        "drawdown_median": round(float(np.median(dds)), 4), "drawdown_p95": round(float(np.percentile(dds, 95)), 4),
        "sample_paths": sample_paths,
        "source_bets": len(picks),
        "source_hit_rate": round(float((res == 1).mean()), 4),
        "source_roi": round(float(np.mean(np.where(res == 1, odds - 1, -1.0))), 4),
    }
