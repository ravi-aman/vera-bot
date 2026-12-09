import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from dataset_tools import load_expanded, load_seeds  # noqa: E402


@pytest.fixture(scope="session")
def expanded():
    cats, ms, cs, ts, pairs = load_expanded()
    return {"cats": cats, "M": {m["merchant_id"]: m for m in ms}, "C": {c["customer_id"]: c for c in cs},
            "T": {t["id"]: t for t in ts}, "pairs": pairs}


@pytest.fixture(scope="session")
def seeds():
    cats, ms, cs, ts = load_seeds()
    return {"cats": cats, "M": {m["merchant_id"]: m for m in ms}, "C": {c["customer_id"]: c for c in cs},
            "T": {t["id"]: t for t in ts}}


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    import main
    main.store.wipe()
    with TestClient(main.app) as c:
        yield c
    main.store.wipe()


def push(client, scope, cid, payload, version=1):
    return client.post("/v1/context", json={"scope": scope, "context_id": cid, "version": version,
                                            "payload": copy.deepcopy(payload), "delivered_at": "2026-04-26T10:00:00Z"})


@pytest.fixture()
def loaded(client, seeds):
    for slug, c in seeds["cats"].items():
        push(client, "category", slug, c)
    for mid, m in seeds["M"].items():
        push(client, "merchant", mid, m)
    for cid, c in seeds["C"].items():
        push(client, "customer", cid, c)
    for tid, t in seeds["T"].items():
        push(client, "trigger", tid, t)
    return client
