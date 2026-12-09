"""Run the OFFICIAL judge_simulator.py (unmodified copy in judge/) against a running bot.

    python scripts/run_judge.py [scenario ...]      # default: all 7 scenarios
Env: BOT_URL (default http://localhost:8080), JUDGE_LLM_PROVIDER, JUDGE_LLM_API_KEY, JUDGE_LLM_MODEL.

With no API key the simulator's own fallback heuristic scorer is used (it is what the
simulator does whenever its LLM call fails). Those numbers are NOT LLM-judge scores.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

JUDGE_DIR = Path(__file__).resolve().parent.parent / "judge"
sys.path.insert(0, str(JUDGE_DIR))
import judge_simulator as js  # noqa: E402

SCENARIOS = ["warmup", "phase2_short", "auto_reply_hell", "intent_transition", "hostile", "all", "full_evaluation"]


class OfflineLLM(js.LLMProvider):
    def complete(self, prompt, system=None):
        raise RuntimeError("no judge LLM key configured — using simulator fallback scorer")

    def name(self):
        return "offline (simulator fallback heuristic scorer)"


def main(argv: list[str]) -> int:
    js.BOT_URL = os.environ.get("BOT_URL", "http://127.0.0.1:8080")
    key = os.environ.get("JUDGE_LLM_API_KEY", "")
    if key:
        js.LLM_PROVIDER = os.environ.get("JUDGE_LLM_PROVIDER", "openai")
        js.LLM_API_KEY = key
        js.LLM_MODEL = os.environ.get("JUDGE_LLM_MODEL", "")
        llm = js.create_provider()
    else:
        llm = OfflineLLM()
    results = {}
    for sc in (argv or SCENARIOS):
        judge = js.JudgeSimulator(llm)
        try:
            results[sc] = judge.run(sc)
        except Exception as e:  # report, keep going
            print(f"[CRASH] {sc}: {e}")
            results[sc] = False
    print("\n==== SCENARIO RESULTS ====")
    for sc, ok in results.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {sc}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
