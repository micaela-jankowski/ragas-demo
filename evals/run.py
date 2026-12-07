"""Run one question set against one corpus version and score every answer.

Usage: python evals/run.py <corpus> <question_set>     (e.g. v1 upgrade_impact)

For each question, Claude Haiku answers from the corpus docs, then each metric in
policy.yaml scores the answer. Writes results/<question_set>@<corpus>/scores.json,
buildkite-tests.json (Test Engine format) and annotation.md, posts the
annotation to the Buildkite build page, and exits
0 (all passed), 1 (a gating metric failed or errored) or 2 (only advisory
metrics failed).

Needs ANTHROPIC_API_KEY in the environment.
"""

import asyncio
import html
import json
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml
from anthropic import AsyncAnthropic
from ragas.llms import llm_factory
from ragas.metrics.collections import FactualCorrectness, Faithfulness, StringPresence

ROOT = Path(__file__).resolve().parent.parent
POLICY = yaml.safe_load((ROOT / "evals" / "policy.yaml").read_text())
JUDGE_MODEL = POLICY["judge"]["llm"]
JUDGE_THINKING = {"type": POLICY["judge"]["thinking"]}
ASSISTANT_MODEL = "claude-haiku-5-5"
# Haiku 5.5 thinks by default, and thinking counts toward max_tokens, so it can
# use up the budget before the answer is complete.
ASSISTANT_THINKING = {"type": "disabled"}
SYSTEM = (
    "You are an upgrade assistant for plant engineers. Answer the question using only "
    'the context below. If the context does not contain the answer, reply exactly "I don\'t know." '
    "and nothing else. Only state what the context says; don't add your own conclusions, "
    "such as why a step exists or what a check will show. Answer directly, starting with the "
    "conclusion. Don't refer to \"the context\" or mention what it doesn't say. "
    "Answer only the question asked; don't add related facts it didn't ask about. "
    "Keep answers under 120 words."
)
IDK = "I don't know."
CONCURRENCY = 3  # questions scored at the same time


def outcome(rule: dict, score: float) -> str:
    if math.isnan(score):
        return "skipped"
    if score >= rule["threshold"]:
        return "passed"
    return "failed" if rule["gate"] else "warned"


async def faithfulness(judge, question: str, answer: str, context: str):
    # The same two judge calls Faithfulness.ascore makes (ragas 0.4.4), run step
    # by step so the statements the judge rejected can be reported.
    metric = Faithfulness(llm=judge)
    statements = await metric._create_statements(question, answer)
    if not statements:
        return float("nan"), None
    verdicts = await metric._create_verdicts(statements, context)
    rejected = [{"statement": v.statement, "reason": v.reason} for v in verdicts.statements if not v.verdict]
    return metric._compute_score(verdicts), rejected or None


async def correctness(judge, question: str, answer: str, reference: str) -> dict:
    # The judge calls FactualCorrectness makes (ragas 0.4.4), run step by step so
    # we can report which facts were missing or extra, with the judge's reasons.
    start = time.monotonic()
    metric = FactualCorrectness(llm=judge)
    answer_claims = await metric._decompose_claims(answer)
    reference_claims = await metric._decompose_claims(reference)
    # Check A: each answer claim against the question and reference. Our change from
    # Ragas, which uses the reference alone: an answer that repeats the question's
    # own context ("after the 8.3 upgrade", gateway names) isn't counted as an extra.
    question_and_reference = f"Question: {question}\n\nReference answer: {reference}"
    in_ref = (await metric._verify_claims(answer_claims, question_and_reference)).statements if answer_claims else []
    # Check B: each reference fact against the answer.
    in_answer = (await metric._verify_claims(reference_claims, answer)).statements if reference_claims else []

    # Precision uses Ragas's formula: supported answer claims / all answer claims.
    supported = sum(1 for v in in_ref if v.verdict)
    precision = supported / len(in_ref) if in_ref else 0.0
    # Recall is our own rule, not Ragas's: reference facts covered / all reference
    # facts, from check B only. Ragas's recall mixes in check A, so a judge slip on
    # the answer's claims could zero recall even when every reference fact is covered.
    covered = sum(1 for v in in_answer if v.verdict)
    recall = covered / len(in_answer) if in_answer else 0.0

    missing = [{"fact": v.statement, "reason": v.reason} for v in in_answer if not v.verdict]
    extra = [{"claim": v.statement, "reason": v.reason} for v in in_ref if not v.verdict]
    return {
        "factual_recall": (round(recall, 2), {"missing_from_answer": missing} if missing else None),
        "factual_precision": (round(precision, 2), {"not_in_reference": extra} if extra else None),
        "seconds": time.monotonic() - start,
    }


async def score_question(q: dict, context: str, client: AsyncAnthropic, judge, skipped: set) -> dict:
    msg = await client.messages.create(
        model=ASSISTANT_MODEL,
        max_tokens=400,
        thinking=ASSISTANT_THINKING,
        system=SYSTEM,
        messages=[{"role": "user", "content": f"Context:\n{context}\n\nQuestion: {q['question']}"}],
    )
    # Normalize curly apostrophes so "I don’t know." matches like "I don't know.".
    answer = "".join(b.text for b in msg.content if b.type == "text").replace("\u2019", "'").strip()
    result = {
        "id": q["id"],
        "question": q["question"],
        "answer": answer,
        "reference": q["reference"],
        "assistant_tokens": {"input": msg.usage.input_tokens, "output": msg.usage.output_tokens},
        "metrics": {},
    }

    corr, corr_error = None, None
    if {"factual_recall", "factual_precision"} - skipped:
        try:
            corr = await correctness(judge, q["question"], answer, q["reference"])
        except Exception as e:
            corr_error = e

    for name, rule in POLICY["metrics"].items():
        start = time.monotonic()
        detail = None
        try:
            if name in skipped or (name == "faithfulness" and answer == IDK):
                score = float("nan")
            elif name == "faithfulness":
                score, detail = await faithfulness(judge, q["question"], answer, context)
            elif name == "must_mention":
                presence = StringPresence()
                missing = [t for t in q["must_mention"]
                           if (await presence.ascore(reference=t, response=answer)).value != 1.0]
                score = 1.0 - len(missing) / len(q["must_mention"])
                detail = {"missing": missing} if missing else None
            elif name in ("factual_recall", "factual_precision"):
                if corr_error:
                    raise corr_error
                score, detail = corr[name]
                start -= corr["seconds"]  # report the time of the shared judge calls
            else:
                raise ValueError(f"Unknown metric in policy.yaml: {name}")
            status = outcome(rule, score)
        except Exception as e:  # a judge error leaves the score unknown, which fails the run
            score, status, detail = float("nan"), "error", {"error": f"{type(e).__name__}: {e}"}
        result["metrics"][name] = {
            "score": None if math.isnan(score) else round(score, 3),
            "threshold": rule["threshold"],
            "status": status,
            "gate": rule["gate"],
            "detail": detail,
            "seconds": round(time.monotonic() - start, 2),
            "start_at": start,
        }
    return result


async def main(corpus: str, set_name: str) -> int:
    qs = yaml.safe_load((ROOT / "evals" / "question_sets" / f"{set_name}.yaml").read_text())
    skipped = set(POLICY.get("skip", {}).get(set_name, []))
    docs = [p.read_text() for p in sorted((ROOT / "corpus" / corpus).glob("*.md"))]
    if not docs:
        print(f"No docs found in corpus/{corpus}", file=sys.stderr)
        return 1
    context = "\n\n".join(docs)

    # Guards: give up on a call after 60s and retry at most once.
    client = AsyncAnthropic(timeout=60, max_retries=1)
    judge = llm_factory(JUDGE_MODEL, provider="anthropic", client=client, thinking=JUDGE_THINKING,
                        max_tokens=POLICY["judge"]["max_tokens"])
    limit = asyncio.Semaphore(CONCURRENCY)

    async def one(q):
        async with limit:
            return await score_question(q, context, client, judge, skipped)

    results = await asyncio.gather(*(one(q) for q in qs["questions"]))

    out = ROOT / "results" / f"{set_name}@{corpus}" / "scores.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "question_set": set_name, "owner": qs["owner"], "corpus": corpus,
        "assistant_model": ASSISTANT_MODEL, "judge_model": JUDGE_MODEL, "results": results,
    }, indent=2))

    print(f"+++ :bar_chart: {set_name}@{corpus} (answers by {ASSISTANT_MODEL}, judged by {JUDGE_MODEL})")
    for r in results:
        problems = [m for m in r["metrics"].values() if m["status"] in ("failed", "warned", "error")]
        print(f"\n{r['id']}")
        for name, m in r["metrics"].items():
            score = " n/a" if m["score"] is None else f"{m['score']:.2f}"
            print(f"  {name:<18} {score}  {m['status'].upper()}")
            if m["status"] in ("failed", "warned") and m["score"] is not None:
                print(f"      {name} {m['score']:.2f} < {m['threshold']:.2f}")
            if m["status"] in ("failed", "warned", "error") and m["detail"]:
                print(f"      {m['detail']}")
        if problems:
            print(f"  answer: {r['answer']}")

    statuses = [m["status"] for r in results for m in r["metrics"].values()]
    tokens = [r["assistant_tokens"] for r in results]
    print(f"\nAssistant calls: {sum(t['input'] for t in tokens)} input / {sum(t['output'] for t in tokens)} "
          "output tokens. Judge usage isn't counted here; see Usage in the Claude Console.")
    code = 1 if ("failed" in statuses or "error" in statuses) else 2 if "warned" in statuses else 0

    tests = buildkite_tests(set_name, corpus, qs["owner"], results)
    (out.parent / "buildkite-tests.json").write_text(json.dumps(tests, indent=2))

    body = annotation(set_name, corpus, qs["owner"], results, code)
    (out.parent / "annotation.md").write_text(body)
    if shutil.which("buildkite-agent"):
        # One annotation per question set and corpus, so matrix jobs don't overwrite each other.
        style = {0: "success", 1: "error", 2: "warning"}[code]
        subprocess.run(["buildkite-agent", "annotate", "--context", f"evals-{set_name}-{corpus}",
                        "--style", style], input=body, text=True, check=False)
    return code


TEST_ENGINE_RESULT = {"passed": "passed", "warned": "passed", "failed": "failed",
                      "skipped": "skipped", "error": "unknown"}


def buildkite_tests(set_name: str, corpus: str, owner: str, results: list) -> list:
    """Buildkite Test Engine JSON: one test per question × metric.

    Advisory warnings are reported as passed with an `advisory: warned` tag, since
    Test Engine has no warning result and they don't fail the build.
    """
    tests = []
    for r in results:
        for name, m in r["metrics"].items():
            score = "n/a" if m["score"] is None else f"{m['score']:.2f}"
            test = {
                # The corpus is in the scope so v1 and v2 results are separate tests.
                "scope": f"{set_name}@{corpus} › {r['id']}",
                "name": name,
                "location": f"evals/question_sets/{set_name}.yaml",
                "file_name": f"evals/question_sets/{set_name}.yaml",
                "result": TEST_ENGINE_RESULT[m["status"]],
                "history": {"start_at": m["start_at"], "end_at": m["start_at"] + m["seconds"],
                            "duration": m["seconds"]},
                "tags": {
                    "metric": name, "gate": "gating" if m["gate"] else "advisory",
                    "question_set": set_name, "corpus": corpus, "owner": owner,
                    "judge_model": JUDGE_MODEL, "assistant_model": ASSISTANT_MODEL, "score": score,
                    **({"advisory": "warned"} if m["status"] == "warned" else {}),
                },
            }
            if m["status"] in ("failed", "error"):
                test["failure_reason"] = (f"{name}: judge error" if m["status"] == "error"
                                          else f"{name} {m['score']:.2f} < {m['threshold']:.2f}")
                lines = [f"Question: {r['question']}", f"Answer: {r['answer']}", f"Reference: {r['reference']}"]
                lines += detail_lines(name, m)
                test["failure_expanded"] = [{"expanded": lines, "backtrace": []}]
            tests.append(test)
    return tests


def detail_lines(name: str, m: dict) -> list:
    """The judging behind a failed or warned metric, as plain-text lines."""
    if m["status"] == "error":
        return [f"Judge error: {m['detail']['error']}"]
    detail = m["detail"] or {}
    if name == "faithfulness":
        return [f"Not supported by the docs: {v['statement']} (judge: {v['reason']})" for v in detail]
    if name == "factual_recall":
        return [f"Missing from the answer: {v['fact']} (judge: {v['reason']})"
                for v in detail.get("missing_from_answer", [])]
    if name == "factual_precision":
        return [f"Not in the reference: {v['claim']} (judge: {v['reason']})"
                for v in detail.get("not_in_reference", [])]
    if name == "must_mention":
        return [f"Missing words: {', '.join(detail.get('missing', []))}"]
    return []


ICONS = {"passed": "✅", "warned": "⚠️", "failed": "❌", "skipped": "➖", "error": "💥"}


def annotation(set_name: str, corpus: str, owner: str, results: list, code: int) -> str:
    """Markdown for the build page: a score table, then the judging behind each problem."""
    esc = html.escape  # answers and judge reasons are model output; render them as text
    verdict = {0: "✅ passed", 1: "❌ failed", 2: "⚠️ passed with warnings"}[code]
    names = list(POLICY["metrics"])
    lines = [
        f"### {set_name} on corpus `{corpus}`: {verdict}",
        "",
        f"Owner: `{owner}` · answers by `{ASSISTANT_MODEL}` · judged by `{JUDGE_MODEL}` via Ragas · "
        "❌ fails the build, ⚠️ advisory only (see `evals/policy.yaml`)",
        "",
        "| Question | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for r in results:
        cells = []
        for name in names:
            m = r["metrics"][name]
            score = "n/a" if m["score"] is None else f"{m['score']:.2f}"
            cells.append(f"{ICONS[m['status']]} {score}")
        lines.append(f"| `{r['id']}` | " + " | ".join(cells) + " |")

    for r in results:
        problems = {n: m for n, m in r["metrics"].items() if m["status"] in ("failed", "warned", "error")}
        if not problems:
            continue
        summary = ", ".join(f"{ICONS[m['status']]} {n}" for n, m in problems.items())
        lines += ["", f"<details><summary><code>{esc(r['id'])}</code>: {summary}</summary>", "",
                  f"**Question:** {esc(r['question'])}", "",
                  f"**Answer:** {esc(r['answer'])}", "",
                  f"**Reference:** {esc(r['reference'])}", ""]
        for name, m in problems.items():
            head = "judge error" if m["status"] == "error" else f"{m['score']:.2f} < {m['threshold']:.2f}"
            lines.append(f"- **{name}** {head}")
            lines += [f"  - {esc(line)}" for line in detail_lines(name, m)]
        lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: python evals/run.py <corpus> <question_set>")
    raise SystemExit(asyncio.run(main(sys.argv[1], sys.argv[2])))
