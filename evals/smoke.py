"""Smoke check that needs no API keys and makes no network calls.

Loads every question set, treats each reference answer as the response, and
checks its must_mention terms with Ragas StringPresence. This proves the
dependencies install, Ragas imports, and the question sets parse, and that
each reference answer contains its own must_mention terms.
"""

import asyncio
import json
from importlib.metadata import version
from pathlib import Path

import yaml
from ragas.metrics.collections import StringPresence

ROOT = Path(__file__).resolve().parent.parent


async def main() -> int:
    metric = StringPresence()
    results = []
    for path in sorted((ROOT / "evals" / "question_sets").glob("*.yaml")):
        qs = yaml.safe_load(path.read_text())
        for q in qs["questions"]:
            for term in q["must_mention"]:
                score = (await metric.ascore(reference=term, response=q["reference"])).value
                results.append({"question_set": qs["name"], "id": q["id"], "term": term, "score": score})

    failed = [r for r in results if r["score"] != 1.0]
    out = ROOT / "results" / "smoke.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"ragas_version": version("ragas"), "results": results}, indent=2))

    print(f"ragas {version('ragas')}: {len(results) - len(failed)}/{len(results)} must_mention checks passed")
    for r in failed:
        print(f"  FAILED {r['question_set']} › {r['id']}: '{r['term']}' not in reference")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
