# Predictor — apostas de golos da equipa menos favorita

App simples (instalável no telemóvel) com 5 separadores:

- **Apostas**: jogos de hoje e dos próximos 2 dias, com uma aposta simples por jogo na equipa menos favorita.
- **Histórico**: apostas terminadas, por dia, com ✔/✘.
- **Apostas II**: os mesmos jogos do separador Apostas, com "favorito ganha ou empata (1X/X2) + ambas marcam".
- **Histórico II**: resultados das Apostas II, com simulação própria de 100 € (não mexe na Banca).
- **Banca**: começa com 100 € a 21/12/2026, 5 € por aposta.

## Regra
Para a equipa com menos golos esperados (modelo Poisson/Dixon-Coles por liga), escolhe-se a linha de golos
**mais próxima** (0.5, 1.5 ou 2.5). Golos esperados acima da linha → **Mais**; abaixo → **Menos**.
Fica de fora se a distância for menor que 0.1. Ex.: 0.71 → mais de 0.5; 1.29 → menos de 1.5; 1.61 → mais de 1.5.

A odd mostrada ("aceitar odd ≥") é a odd justa = 1 / probabilidade. A banca usa uma odd estimada da casa
(odd justa × 0.93).

## Como funciona (tudo automático e grátis)
- **GitHub Actions** (`.github/workflows/update.yml`) corre às 06:00, 12:00 e 18:00 UTC:
  descarrega resultados (football-data.co.uk) e jogos (ESPN), calcula as apostas, resolve as terminadas
  e grava tudo em `docs/data/bets.json` (o histórico fica guardado no próprio repositório).
- **GitHub Pages** serve a app a partir da pasta `docs/` — sem servidor, sem adormecer, publica sozinho.

Ativar uma vez: *Settings → Pages → Branch: `main` / pasta `/docs` → Save*.
Endereço: `https://jf19711.github.io/futebol-predictor-2.0/`

Para correr à mão: *Actions → Atualizar apostas → Run workflow*.

## Desenvolvimento
```bash
pip install -r requirements.txt pytest
python scripts/update.py      # atualiza docs/data/bets.json
pytest -q
python -m http.server -d docs # http://localhost:8000
```
