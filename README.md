# Predictor — análise quantitativa de futebol

Aplicação web instalável (PWA) para telemóvel e computador que, todos os dias:

1. **Recolhe jogos reais**: API-Football (com chave) e/ou `fixtures.csv` do football-data.co.uk (grátis, sem chave).
2. **Mantém uma base histórica** de resultados e odds de mercado (football-data.co.uk, 3 épocas, 11 ligas por omissão).
3. **Estima probabilidades** com um modelo **Poisson + correção Dixon-Coles**, com decaimento temporal e *shrinkage* por liga.
4. **Calcula odds justas e valor esperado (EV)** para 1X2, Mais/Menos 2.5 golos, Ambas Marcam, **cantos** (+/- 8.5, 9.5, 10.5) e **cartões** (+/- 3.5, 4.5, 5.5).
5. **Sinaliza oportunidades** só quando o EV supera uma margem mínima, com stake por Kelly fracionado (¼, máx. 3%).
6. **Aprende com o histórico**: resolve os seus próprios prognósticos e ajusta calibração, peso modelo/mercado e margem mínima.
7. **Testa a rentabilidade histórica** (backtest *walk-forward*, fora-da-amostra) e inclui um **simulador de gestão de banca** (reaplicação + Monte Carlo).

> Não é uma máquina de apostas vencedoras. O mercado de apostas é muito eficiente; o sistema mostra a evidência (backtest, calibração, ROI real) para decidir se — e onde — há vantagem. Se a evidência disser que não há, a app deixa de sinalizar oportunidades nesse mercado.

## Publicar no Render (≈10 minutos)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Jf19711/futebol-predictor-2.0)

Se deixar `DATABASE_URL` vazio, a app funciona com SQLite temporário (os dados perdem-se quando o Render reinicia).

1. **Base de dados persistente (recomendado)**: crie uma base PostgreSQL grátis em [neon.tech](https://neon.tech) e copie o *connection string* (`postgresql://...`).
   (As bases grátis do próprio Render expiram após 30 dias.)
2. **Chave API-Football (opcional)**: registe-se em [dashboard.api-football.com](https://dashboard.api-football.com) e copie a chave. O plano grátis tem 100 pedidos/dia; a app usa ~15–30 por execução. Sem chave, a app usa o football-data.co.uk.
3. No Render: **New → Blueprint** → escolha este repositório. O `render.yaml` cria o serviço web.
   Preencha `DATABASE_URL` e `API_FOOTBALL_KEY` quando pedido. O `ADMIN_TOKEN` é gerado automaticamente (veja-o em *Environment*).
4. Abra o endereço `https://<nome>.onrender.com`. A primeira análise (download do histórico + backtest) arranca sozinha e demora 1–3 minutos.
5. **Instalar no telemóvel**: abra o endereço no Chrome (Android) → menu → *Instalar aplicação*; no iPhone, Safari → Partilhar → *Adicionar ao ecrã principal*. No computador, ícone de instalar na barra de endereço.

### Análise diária automática
O plano grátis do Render adormece após 15 min sem visitas. O workflow `.github/workflows/daily.yml` acorda o servidor às 07:00 e 15:00 UTC e lança a análise. Configure em *GitHub → Settings → Secrets and variables → Actions*:
- `APP_URL` = `https://<nome>.onrender.com`
- `ADMIN_TOKEN` = o mesmo valor do Render

Além disso, sempre que o servidor está acordado, faz uma análise se a última tiver mais de 20 h.

## Variáveis de ambiente

| Variável | Omissão | Descrição |
|---|---|---|
| `DATABASE_URL` | SQLite local | PostgreSQL para guardar o histórico |
| `API_FOOTBALL_KEY` | — | chave do API-Football |
| `ADMIN_TOKEN` | — | protege "Analisar agora" / "Refazer backtest" |
| `LEAGUES` | `P1,E0,E1,SP1,I1,D1,F1,N1,B1,T1,SC0` | códigos football-data.co.uk |
| `MIN_EDGE` | `0.05` | EV mínimo inicial (depois é aprendido) |
| `DAYS_AHEAD` | `3` | dias de jogos futuros a analisar |
| `API_FOOTBALL_MAX_CALLS` | `40` | limite de pedidos por execução |

## Como funciona o modelo

- **Poisson por liga**: `log λ_casa = μ + vantagem_casa + ataque_casa + defesa_fora` (e simétrico para fora), estimado por máxima verosimilhança ponderada (meia-vida de 240 dias) com *shrinkage* para a média.
- **Dixon-Coles**: corrige a dependência nos resultados baixos (0-0, 1-0, 0-1, 1-1), com ρ estimado por liga.
- **Cantos e cartões**: mesmo modelo de taxas por equipa (ataque/defesa, casa/fora) aplicado aos cantos e aos amarelos; o total usa Binomial Negativa quando a liga mostra sobredispersão. EV só quando o API-Football fornece odds para essas linhas; sem odds ficam como probabilidade/odd justa e servem para calibração. Margem inicial mais exigente (8%).
- **Odds justas** = 1 / probabilidade. **EV** = probabilidade × odd − 1, usando a odd **média** de mercado (conservador; a odd máxima também é guardada).
- **Aprendizagem** (`app/learning.py`):
  - calibração Platt por mercado (≥300 previsões resolvidas);
  - peso entre modelo e mercado escolhido por *log-loss* (≥300 previsões com odds);
  - margem mínima de EV escolhida pelo **limite inferior** (ROI − 1 erro-padrão) do histórico, com ≥60 apostas.
  - Os prognósticos reais valem 3× mais que os do backtest.
- **Backtest**: para cada semana das duas últimas épocas, treina só com jogos anteriores e aposta com as regras por omissão (sem parâmetros aprendidos) — resultado fora-da-amostra.

## Desenvolvimento local

```bash
pip install -r requirements.txt pytest
uvicorn app.main:app --reload       # http://localhost:8000
pytest -q
```

Para testar sem internet: `python -m tests.fake_data /tmp/fake`, servir `/tmp/fake` com `python -m http.server 8765` e arrancar com `DATA_BASE_URL=http://127.0.0.1:8765`.

## Próximas etapas
- Motor avançado (xG, lesões, forma, mercado como *prior* bayesiano).
- Registo das apostas efetivamente feitas pelo utilizador e odds obtidas.
- Notificações push quando surgem oportunidades.

Aposte com responsabilidade. 18+.
