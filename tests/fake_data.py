"""Gera CSVs sintéticos no formato do football-data.co.uk para testes offline."""
import csv
import os
import sys
from datetime import date, timedelta

import numpy as np

from app.model import market_probs, score_matrix

COLS = ["Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR", "HC", "AC", "HY", "AY",
        "AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5"]


def make(out_dir: str, leagues=("P1", "E0"), today: date = date.today(), seed=1):
    rng = np.random.default_rng(seed)
    start_year = today.year if today.month >= 7 else today.year - 1
    os.makedirs(out_dir, exist_ok=True)
    fixtures = []
    for lg in leagues:
        teams = [f"{lg} Team {i:02d}" for i in range(18)]
        att = rng.normal(0, 0.25, 18)
        dfn = rng.normal(0, 0.2, 18)
        for y in range(start_year - 2, start_year + 1):
            code = f"{y % 100:02d}{(y + 1) % 100:02d}"
            d0 = date(y, 8, 10)
            d0 += timedelta(days=(today + timedelta(days=1) - d0).days % 7)
            rows = []
            pairs = [(h, a) for h in range(18) for a in range(18) if h != a]
            rng.shuffle(pairs)
            for k, (h, a) in enumerate(pairs):
                d = d0 + timedelta(days=7 * (k // 9))
                lh = np.exp(0.25 + 0.2 + att[h] + dfn[a])
                la = np.exp(0.25 + att[a] + dfn[h])
                pr = market_probs(score_matrix(lh, la, -0.05))
                noise = lambda p: min(max(p * rng.normal(1, 0.05), 0.02), 0.97)  # noqa: E731
                ph, pd, pa = noise(pr[("1X2", "H")]), noise(pr[("1X2", "D")]), noise(pr[("1X2", "A")])
                t = (ph + pd + pa) / 1.05
                po = noise(pr[("OU25", "O")]); pu = 1 - po
                row = {"Div": lg, "Date": d.strftime("%d/%m/%Y"), "Time": "20:00",
                       "HomeTeam": teams[h], "AwayTeam": teams[a],
                       "AvgH": round(t / ph, 2), "AvgD": round(t / pd, 2), "AvgA": round(t / pa, 2),
                       "Avg>2.5": round(1 / (po * 1.05), 2), "Avg<2.5": round(1 / (pu * 1.05), 2)}
                if d < today:
                    hg, ag = rng.poisson(lh), rng.poisson(la)
                    row.update(FTHG=hg, FTAG=ag, FTR="H" if hg > ag else "D" if hg == ag else "A",
                               HC=rng.poisson(5.5 + att[h] * 4), AC=rng.poisson(4.5 + att[a] * 4),
                               HY=rng.poisson(1.8), AY=rng.poisson(2.1))
                    rows.append(row)
                elif d <= today + timedelta(days=3):
                    fixtures.append(row)
            os.makedirs(f"{out_dir}/mmz4281/{code}", exist_ok=True)
            with open(f"{out_dir}/mmz4281/{code}/{lg}.csv", "w", newline="") as f:
                w = csv.DictWriter(f, COLS)
                w.writeheader()
                w.writerows(rows)
    with open(f"{out_dir}/fixtures.csv", "w", newline="") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(fixtures)
    return len(fixtures)


if __name__ == "__main__":
    print(make(sys.argv[1]))
