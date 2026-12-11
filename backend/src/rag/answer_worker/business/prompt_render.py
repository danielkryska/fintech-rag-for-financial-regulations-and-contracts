"""Render the model-visible user message from the structured answer prompt.

The system instructions (including the ``<passages>`` delimiters) come from the
context builder; this module only lays out the question and the numbered
passages. It never receives the resolved PII values.
"""

from __future__ import annotations

from rag.answer_worker.business.answer_schema import structured_output_instruction
from rag.contracts.dtos import AnswerPrompt


def render_user_message(prompt: AnswerPrompt) -> str:
    blocks = [
        f"[{passage.n}] {passage.title} (pages {passage.pageStart}-{passage.pageEnd})\n"
        f"{passage.text}"
        for passage in prompt.passages
    ]
    return (
        f"{prompt.question}\n\n<passages>\n"
        + "\n\n".join(blocks)
        + "\n</passages>\n\n"
        + structured_output_instruction(prompt.allowedKeys)
    )
