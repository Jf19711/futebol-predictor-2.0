# Predictor — apostas de golos da equipa menos favorita

App simples (instalável no telemóvel) com 5 separadores:

- **Apostas**: jogos de hoje e, a partir das 18h, os de amanhã, com uma aposta simples por jogo na equipa menos favorita.
- **Histórico**: apostas terminadas, por dia, com ✔/✘.
- **Apostas II**: os mesmos jogos do separador Apostas, com "favorito ganha ou empata (1X/X2) + ambas marcam".
- **Histórico II**: resultados das Apostas II, com simulação própria de 100 € (não mexe na Banca).
- **Banca**: começa com 100 € a 21/12/2026, 5 € por aposta (10 € só a 22/12/2026).

## Regra (desde 23/12/2026)
Equipa com menos golos esperados (modelo Poisson/Dixon-Coles por liga): **mais de 0.5 golos**, só se os golos
esperados dessa equipa estiverem entre **0.80 e 1.30**. Não há apostas de "menos". O histórico anterior mantém-se.
No máximo 10 apostas por dia, as de maior probabilidade; aparecem na app às 18h da véspera e a partir daí mantêm prioridade.

A odd mostrada ("aceitar odd ≥") é a odd justa = 1 / probabilidade. A banca usa uma odd estimada da casa
(odd justa × 0.93).

## Como funciona (tudo automático e grátis)
- **GitHub Actions** (`.github/workflows/update.yml`) corre várias vezes por dia:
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

## Competições
- 11 campeonatos com modelo próprio (`predictor/sources.py`).
- 2.as divisões de Espanha, Itália, Alemanha e França, taças, provas da UEFA e seleções (`predictor/competitions.py`),
  com um modelo conjunto que põe os campeonatos na mesma escala (`predictor/pool.py`).
- Só há aposta se as duas equipas tiverem jogos suficientes (10 nos clubes, 8 nas seleções).
- Contam os 90 minutos. Se não for possível apurar os golos aos 90 minutos, a aposta é anulada.
