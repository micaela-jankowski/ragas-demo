"""Small paid check: one question on corpus v1 and v2. Claude Haiku answers it,
then three checks score the answer against the bars in policy.yaml:
  faithfulness        sticks to the docs (2 judge calls)
  factual_correctness matches the reference answer (4 judge calls)
  must_mention        contains the required words (no AI)
About 14 Claude calls in total.

Needs ANTHROPIC_API_KEY in the environment.
"""

import asyncio
import math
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
    "such as why a step exists or what a check will show. Keep answers under 120 words."
)


def verdict(metric: str, score: float) -> str:
    if math.isnan(score):
        return "n/a"
    return "PASS" if score >= POLICY["metrics"][metric]["threshold"] else "FAIL"


async def check(corpus: str, q: dict, client: AsyncAnthropic, judge) -> None:
    print(f"+++ :mag: Corpus {corpus}")
    docs = [p.read_text() for p in sorted((ROOT / "corpus" / corpus).glob("*.md"))]
    context = "\n\n".join(docs)
    msg = await client.messages.create(
        model=ASSISTANT_MODEL,
        max_tokens=400,
        thinking=ASSISTANT_THINKING,
        system=SYSTEM,
        messages=[{"role": "user", "content": f"Context:\n{context}\n\nQuestion: {q['question']}"}],
    )
    answer = "".join(b.text for b in msg.content if b.type == "text")
    print(f"Answer:\n{answer}\n")
    print(f"Assistant call: {msg.usage.input_tokens} input / {msg.usage.output_tokens} output tokens\n")

    # Faithfulness: the same two judge calls Faithfulness.ascore makes (ragas 0.4.4),
    # run step by step so we can print which statements the judge rejected.
    metric = Faithfulness(llm=judge)
    statements = await metric._create_statements(q["question"], answer)
    faithfulness = float("nan")
    if statements:
        verdicts = await metric._create_verdicts(statements, context)
        print("Faithfulness verdicts (1 = supported by the docs, 0 = not):")
        for v in verdicts.statements:
            print(f"  [{v.verdict}] {v.statement}\n      reason: {v.reason}")
        faithfulness = metric._compute_score(verdicts)

    correctness = (await FactualCorrectness(llm=judge).ascore(response=answer, reference=q["reference"])).value

    presence = StringPresence()
    missing = [t for t in q["must_mention"] if (await presence.ascore(reference=t, response=answer)).value != 1.0]
    must_mention = 1.0 - len(missing) / len(q["must_mention"])

    print(f"\nScores (judged by {JUDGE_MODEL}):")
    print(f"  faithfulness        {faithfulness:.2f}  {verdict('faithfulness', faithfulness)}")
    print(f"  factual_correctness {correctness:.2f}  {verdict('factual_correctness', correctness)}")
    print(f"  must_mention        {must_mention:.2f}  {verdict('must_mention', must_mention)}"
          + (f"  missing: {', '.join(missing)}" if missing else ""))


async def main() -> None:
    # Guards: give up on a call after 60s and retry at most once.
    client = AsyncAnthropic(timeout=60, max_retries=1)
    judge = llm_factory(JUDGE_MODEL, provider="anthropic", client=client, thinking=JUDGE_THINKING)

    qs = yaml.safe_load((ROOT / "evals" / "question_sets" / "upgrade_impact.yaml").read_text())
    q = next(q for q in qs["questions"] if q["id"] == "hmi-after-upgrade")
    print(f"Question: {q['question']}\n")
    for corpus in ("v1", "v2"):
        await check(corpus, q, client, judge)
    print("\nJudge token usage isn't counted here; see Usage in the Claude Console.")


if __name__ == "__main__":
    asyncio.run(main())
