"""Corre no GitHub Actions: atualiza docs/data/bets.json."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from predictor.competitions import load_extra  # noqa: E402
from predictor.engine import load, save, update  # noqa: E402

PATH = Path(__file__).resolve().parent.parent / "docs" / "data" / "bets.json"

if __name__ == "__main__":
    state = update(load(PATH), extra_fn=load_extra)
    save(state, PATH)
    b = state["bank"]
    print(f"Apostas: {len(state['bets'])} | resolvidas {b['bets']} | acertos {b['wins']} | banca {b['balance']} €")
