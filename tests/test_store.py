from vera.store import Store


def test_version_rules():
    s = Store()
    assert s.put("merchant", "m1", 1, {"a": 1})[0]
    ok, cur, _ = s.put("merchant", "m1", 1, {"a": 2})
    assert not ok and cur == 1 and s.get("merchant", "m1") == {"a": 1}   # same version: no overwrite
    ok, cur, _ = s.put("merchant", "m1", 0, {"a": 3})
    assert not ok and cur == 1                                            # stale version rejected
    assert s.put("merchant", "m1", 2, {"a": 4})[0] and s.get("merchant", "m1") == {"a": 4}
    assert s.counts() == {"category": 0, "merchant": 1, "customer": 0, "trigger": 0}


def test_wipe_and_sqlite(tmp_path):
    db = tmp_path / "s.db"
    s = Store(str(db))
    s.put("category", "dentists", 3, {"slug": "dentists"})
    s.sent_suppression.add("k1")
    s.persist_runtime()
    s2 = Store(str(db))                       # survives restart
    assert s2.version("category", "dentists") == 3 and "k1" in s2.sent_suppression
    s2.wipe()
    assert Store(str(db)).counts()["category"] == 0
