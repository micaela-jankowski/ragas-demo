"""Smallest paid check: one question, Claude Haiku answers it, Ragas Faithfulness
judges the answer with the judge model from policy.yaml. 3 Claude calls in total.

Needs ANTHROPIC_API_KEY in the environment.
"""

import asyncio
from pathlib import Path

import yaml
from anthropic import AsyncAnthropic
from ragas.llms import llm_factory
from ragas.metrics.collections import Faithfulness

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


async def main() -> None:
    # Guards: give up on a call after 60s and retry at most once.
    client = AsyncAnthropic(timeout=60, max_retries=1)

    docs = [p.read_text() for p in sorted((ROOT / "corpus" / "v1").glob("*.md"))]
    qs = yaml.safe_load((ROOT / "evals" / "question_sets" / "upgrade_impact.yaml").read_text())
    q = next(q for q in qs["questions"] if q["id"] == "hmi-after-upgrade")

    context = "\n\n".join(docs)
    msg = await client.messages.create(
        model=ASSISTANT_MODEL,
        max_tokens=400,
        thinking=ASSISTANT_THINKING,
        system=SYSTEM,
        messages=[{"role": "user", "content": f"Context:\n{context}\n\nQuestion: {q['question']}"}],
    )
    answer = "".join(b.text for b in msg.content if b.type == "text")
    print(f"Question: {q['question']}\n\nAnswer:\n{answer}\n")
    print(f"Assistant call: {msg.usage.input_tokens} input / {msg.usage.output_tokens} output tokens")

    judge = llm_factory(JUDGE_MODEL, provider="anthropic", client=client, thinking=JUDGE_THINKING)
    # Same two judge calls Faithfulness.ascore makes (ragas 0.4.4), run step by
    # step so we can print which statements the judge accepted or rejected.
    metric = Faithfulness(llm=judge)
    statements = await metric._create_statements(q["question"], answer)
    verdicts = await metric._create_verdicts(statements, "\n".join(docs))
    print("Judge verdicts (1 = supported by the docs, 0 = not):")
    for v in verdicts.statements:
        print(f"  [{v.verdict}] {v.statement}\n      reason: {v.reason}")
    print(f"Faithfulness (judged by {JUDGE_MODEL}): {metric._compute_score(verdicts)}")
    print("Judge token usage isn't counted here; see Usage in the Claude Console.")


if __name__ == "__main__":
    asyncio.run(main())
