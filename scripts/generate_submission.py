"""Write submission.jsonl: one line per canonical test pair (T01..T30).

The pairs are selected exactly like the official generator's write_test_pairs()
(same SEED, same expansion), computed in memory. Messages come from bot.compose —
nothing is hardcoded.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from bot import compose  # noqa: E402
from dataset_tools import load_expanded  # noqa: E402


def main(out_path: Path = ROOT / "submission.jsonl") -> int:
    cats, merchants, customers, triggers, pairs = load_expanded()
    M = {m["merchant_id"]: m for m in merchants}
    C = {c["customer_id"]: c for c in customers}
    T = {t["id"]: t for t in triggers}
    lines = []
    for p in pairs:
        trg, mer = T[p["trigger_id"]], M[p["merchant_id"]]
        cust = C.get(p["customer_id"]) if p.get("customer_id") else None
        out = compose(cats[mer["category_slug"]], mer, trg, cust)
        lines.append({"test_id": p["test_id"], "body": out["body"], "cta": out["cta"], "send_as": out["send_as"],
                      "suppression_key": out["suppression_key"], "rationale": out["rationale"],
                      "trigger_id": p["trigger_id"], "merchant_id": p["merchant_id"],
                      "customer_id": out["customer_id"]})
    out_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    (ROOT / "test_pairs.json").write_text(json.dumps({"pairs": pairs}, indent=2), encoding="utf-8")
    print(f"wrote {len(lines)} lines -> {out_path.name}")
    return len(lines)


if __name__ == "__main__":
    main()
