"""Load the official dataset (seeds + deterministic expansion) fully in memory.

The official generate_dataset.py writes one file per entity; on Windows some of
those paths exceed MAX_PATH. We import its pure functions and run them with the
same fixed seed instead, so the result is identical to the official expansion.
"""
from __future__ import annotations

import importlib.util
import json
import random
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _load_generator():
    spec = importlib.util.spec_from_file_location("generate_dataset", DATA_DIR / "generate_dataset.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def load_seeds(data_dir: Path = DATA_DIR):
    cats = {}
    for f in sorted((data_dir / "categories").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        cats[d["slug"]] = d
    m = json.loads((data_dir / "merchants_seed.json").read_text(encoding="utf-8"))["merchants"]
    c = json.loads((data_dir / "customers_seed.json").read_text(encoding="utf-8"))["customers"]
    t = json.loads((data_dir / "triggers_seed.json").read_text(encoding="utf-8"))["triggers"]
    return cats, m, c, t


def load_expanded(data_dir: Path = DATA_DIR):
    """Return (categories, merchants, customers, triggers, test_pairs) exactly as the
    official generator would produce them (same SEED, same call order)."""
    gen = _load_generator()
    cats, m_seeds, c_seeds, t_seeds = load_seeds(data_dir)
    rnd = random.Random(gen.SEED)
    merchants = gen.expand_merchants(m_seeds, rnd)
    customers = gen.expand_customers(c_seeds, merchants, rnd)
    triggers = gen.expand_triggers(t_seeds, merchants, customers, rnd)
    # replicate write_test_pairs selection without writing a file
    by_kind: dict[str, list] = {}
    for t in triggers:
        by_kind.setdefault(t["kind"], []).append(t)
    pairs = []
    for kind, ts in sorted(by_kind.items()):
        for t in ts[:2]:
            pairs.append({"test_id": f"T{len(pairs) + 1:02d}", "trigger_id": t["id"],
                          "merchant_id": t["merchant_id"], "customer_id": t.get("customer_id")})
            if len(pairs) >= 30:
                break
        if len(pairs) >= 30:
            break
    return cats, merchants, customers, triggers, pairs[:30]


if __name__ == "__main__":
    cats, ms, cs, ts, pairs = load_expanded()
    print(len(cats), len(ms), len(cs), len(ts), len(pairs))
    for p in pairs:
        print(p)
