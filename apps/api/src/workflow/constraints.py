"""Rule checks on draft text, run in the loop and again at the approval gate.

The copy specialist's `check_constraints` tool calls this so a draft arrives
correct; the approval gate calls it again so a draft the agent could not fix is a
visible failure and never a silent pass (docs/agents.md, Copy and letter quality).

Only limits the docs state are enforced. Instagram is 150 characters. Other
channels' limits are not specified, so they are checked for emptiness only rather
than inventing numbers.
"""

from ai import guardrails
from ai.guardrails import Guardrail
from common.constants import ArtifactKind

LIMITS: dict[ArtifactKind, int] = {ArtifactKind.CAPTION_INSTAGRAM: 150}
TEXT_KINDS = frozenset(
    {
        ArtifactKind.LETTER_TEXT,
        ArtifactKind.CAPTION_INSTAGRAM,
        ArtifactKind.MESSAGE_WHATSAPP,
        ArtifactKind.POST_LINKEDIN,
    }
)


def check_text(kind: ArtifactKind, text: str) -> list[str]:
    """Problems with this text for this kind; empty means it passes."""
    if not guardrails.current().enabled(Guardrail.SCHEMA_VALIDATION):
        return []  # eval-only: the length and content checks are switched off
    problems = []
    if not text.strip():
        problems.append("The text is empty.")
    limit = LIMITS.get(kind)
    if limit is not None and len(text) > limit:
        problems.append(f"{len(text)} characters; the limit is {limit}.")
    return problems
