import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dataset_tools import load_expanded
from vera.composer import compose
cats, ms, cs, ts, pairs = load_expanded()
M = {m["merchant_id"]: m for m in ms}; C = {c["customer_id"]: c for c in cs}; T = {t["id"]: t for t in ts}
sel = sys.argv[1:] 
for p in pairs:
    if sel and p["test_id"] not in sel: continue
    t = T[p["trigger_id"]]; m = M[p["merchant_id"]]; c = C.get(p["customer_id"]) if p["customer_id"] else None
    out = compose(cats[m["category_slug"]], m, t, c, use_llm=False)
    print(f"--- {p['test_id']} {t['kind']} [{out['send_as']}] cta={out['cta']}")
    print(out["body"])
