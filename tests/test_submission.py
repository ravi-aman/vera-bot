import json

from generate_submission import main


def test_submission_file(tmp_path):
    out = tmp_path / "s.jsonl"
    assert main(out) == 30
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert [r["test_id"] for r in rows] == [f"T{i:02d}" for i in range(1, 31)]
    for r in rows:
        assert {"test_id", "body", "cta", "send_as", "suppression_key", "rationale"} <= set(r) and r["body"]
    out2 = tmp_path / "s2.jsonl"
    main(out2)
    assert out.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")   # deterministic
