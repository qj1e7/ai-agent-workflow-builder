"""Words the platform wrote before ADR 0066 retired "sandbox" and "test run", which it still reads
back as written. They sit in saved notes, in saved use case words and in saved test rows, so code
that compares against them has to keep knowing them. Nothing says them to a person: what the
platform writes now uses today's words, and tests/test_retired_words.py leaves this one module out
for that reason, and for no other."""

from typing import Final

BUILT_IN_N8N_BEFORE: Final = "Built in the sandbox."
"""The words a workflow built from nothing in n8n kept as its use case's instruction."""
BUILT_BY_HAND_BEFORE: Final = "Built by hand in the sandbox."
"""The maker line a person's workflow had on its note."""
BUILT_BY_A_PERSON_BEFORE: Final = "Built in the sandbox editor by a person."
"""The maker line a note had before 6 Dec 2026."""
MADE_BY_A_PERSON_BEFORE: Final = (BUILT_BY_HAND_BEFORE, BUILT_BY_A_PERSON_BEFORE)
DRAFT_CHECK_PASSED_BEFORE: Final = "Its test run passed."
"""Why a draft's check ended, as a saved row says it."""
