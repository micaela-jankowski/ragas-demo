"""Smallest paid check: one question, Claude answers it, Ragas Faithfulness
judges the answer with Claude. About 3 Claude calls in total.

Needs ANTHROPIC_API_KEY in the environment.
"""

import asyncio
from pathlib import Path

import yaml
from anthropic import AsyncAnthropic
from ragas.llms import llm_factory
from ragas.metrics.collections import Faithfulness

MODEL = "claude-haiku-5-5"
# Haiku 5.5 thinks by default, and thinking counts toward max_tokens, so it can
# use up the budget before the answer or the judge's JSON is complete.
NO_THINKING = {"type": "disabled"}
ROOT = Path(__file__).resolve().parent.parent
SYSTEM = (
    "You are an upgrade assistant for plant engineers. Answer the question using only "
    'the context below. If the context does not contain the answer, reply exactly "I don\'t know." '
    "and nothing else. Keep answers under 120 words."
)


async def main() -> None:
    # Guards: give up on a call after 60s and retry at most once.
    client = AsyncAnthropic(timeout=60, max_retries=1)

    docs = [p.read_text() for p in sorted((ROOT / "corpus" / "v1").glob("*.md"))]
    qs = yaml.safe_load((ROOT / "evals" / "question_sets" / "upgrade_impact.yaml").read_text())
    q = next(q for q in qs["questions"] if q["id"] == "hmi-after-upgrade")

    context = "\n\n".join(docs)
    msg = await client.messages.create(
        model=MODEL,
        max_tokens=400,
        thinking=NO_THINKING,
        system=SYSTEM,
        messages=[{"role": "user", "content": f"Context:\n{context}\n\nQuestion: {q['question']}"}],
    )
    answer = "".join(b.text for b in msg.content if b.type == "text")
    print(f"Question: {q['question']}\n\nAnswer:\n{answer}\n")
    print(f"Assistant call: {msg.usage.input_tokens} input / {msg.usage.output_tokens} output tokens")

    judge = llm_factory(MODEL, provider="anthropic", client=client, thinking=NO_THINKING)
    result = await Faithfulness(llm=judge).ascore(
        user_input=q["question"], response=answer, retrieved_contexts=docs
    )
    print(f"Faithfulness (judged by {MODEL}): {result.value}")
    print("Judge token usage isn't counted here; see Usage in the Claude Console.")


if __name__ == "__main__":
    asyncio.run(main())
