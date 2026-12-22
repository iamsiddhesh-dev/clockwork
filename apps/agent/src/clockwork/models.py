"""Model router.

One agent, four jobs, different models -- because they are not the same
kind of work. Tool-choice reasoning has to hold a long transcript and pick
correctly; client-facing prose has to sound like a person; scoring and
extraction are cheap classification that runs many times per sync. Pricing
them all at the orchestrator's rate would make the daily spend cap
meaningless.

Each role has an ordered list of free providers, and a call goes to the
first that will take it (see llm/router.py). A provider with no key in the
environment is left out.

Every call site goes through `Role`, never a model id: `ledger.invoke_model`
and `get_model` are the only two places a provider is named. That is what
makes the daily cap, the degrade path and the cost ledger possible at all.
"""

from enum import Enum

from .config import settings
from .context import read_email
from .llm.providers import Budget, Candidate, api_key
from .llm.router import Router


class Role(str, Enum):
    ORCHESTRATOR = "orchestrator"  # internal tool-choice reasoning
    WRITER = "writer"  # client-facing prose (pitches, quotes, replies, chases)
    EXTRACTOR = "extractor"  # classification / extraction / scoring
    # Reading a freelancer's GitHub and portfolio, once, at setup. Not the
    # extractor, on purpose: that read is the largest single call in the
    # product (~4.7k tokens) and it happens seconds before onboarding scores
    # a batch of leads. On the same model it spent the scorer's per-minute
    # budget, and eight of ten scores failed on rate limits. On the 120b it
    # draws on its own budget -- and a one-off read of someone's work is
    # the call that most deserves the better model anyway.
    READER = "reader"


# Free-tier limits, measured 2026-12-22 (docs/adr/0011-llm-gateway.md):
#   groq        per model. Its reply headers restate the day's requests and the
#               minute's tokens, and correct these if they change.
#   gemini      per project and per model. Only refusals name a limit: 15 a
#               minute was seen on 3.1 and is assumed for 3.5.
#   openrouter  shared by every ":free" model
# Prices are the paid list price, so the spend cap means the same thing
# whichever provider answers. OpenRouter's free models have none.
def _groq(name: str) -> Budget:
    return Budget(
        name, requests_minute=10, tokens_minute=8_000, requests_day=100, tokens_day=200_000
    )


def _gemini(name: str) -> Budget:
    return Budget(name, requests_minute=15, day_zone="America/Los_Angeles")


OPENROUTER_FREE = Budget("openrouter/free", requests_minute=20, requests_day=50, day_zone="UTC")

GROQ_120B = Candidate(
    "groq", "groq/openai/gpt-oss-120b", (0.15, 0.60), _groq("groq/openai/gpt-oss-120b")
)
GROQ_20B = Candidate(
    "groq", "groq/openai/gpt-oss-20b", (0.075, 0.30), _groq("groq/openai/gpt-oss-20b")
)
GEMINI_LITE = Candidate(
    "gemini", "gemini/gemini-3.5-flash-lite", (0.30, 2.50), _gemini("gemini/gemini-3.5-flash-lite")
)
GEMINI_LITE_OLDER = Candidate(
    "gemini", "gemini/gemini-3.1-flash-lite", (0.25, 1.50), _gemini("gemini/gemini-3.1-flash-lite")
)
OPENROUTER_GLM = Candidate(
    "openrouter", "openrouter/z-ai/glm-5.3:free", (0.0, 0.0), OPENROUTER_FREE
)

# Groq's two models have separate budgets, so the writer and extractor stay
# off the one the orchestrator uses. The extractor runs most often, so it
# starts on the model with the largest daily allowance.
CHAINS: dict[Role, tuple[Candidate, ...]] = {
    Role.ORCHESTRATOR: (GROQ_120B, GEMINI_LITE, GEMINI_LITE_OLDER, OPENROUTER_GLM),
    Role.WRITER: (GROQ_20B, GEMINI_LITE, GEMINI_LITE_OLDER, OPENROUTER_GLM),
    Role.EXTRACTOR: (GEMINI_LITE, GEMINI_LITE_OLDER, GROQ_20B, OPENROUTER_GLM),
    Role.READER: (GROQ_120B, GEMINI_LITE, GEMINI_LITE_OLDER, OPENROUTER_GLM),
}

# Once a client's email has been read (llm/providers.MAY_READ_EMAIL). Without
# Gemini, each role also falls back to the other Groq model, whose day's
# allowance is its own.
EMAIL_CHAINS: dict[Role, tuple[Candidate, ...]] = {
    Role.ORCHESTRATOR: (GROQ_120B, GROQ_20B, OPENROUTER_GLM),
    Role.WRITER: (GROQ_20B, GROQ_120B, OPENROUTER_GLM),
    Role.EXTRACTOR: (GROQ_20B, GROQ_120B, OPENROUTER_GLM),
    Role.READER: (GROQ_120B, GROQ_20B, OPENROUTER_GLM),
}

# How much hidden reasoning gpt-oss spends before answering. Groq counts
# those tokens against the same per-minute budget as the answer. Measured on
# a fit score: ~1,100 output tokens at the default against ~250 at "low",
# with the same verdict -- scoring is classification against a list, not
# open-ended thinking. The writer keeps the default, because a pitch is read
# by a person.
REASONING_EFFORT = {
    Role.EXTRACTOR: "low",
}

# Tokens to set aside for the reply when reserving capacity, from what each
# role's replies have used (docs/perf/llm-fallback.md). A reply that uses more
# is still allowed; the difference is taken afterwards.
EXPECTED_OUTPUT = {
    Role.ORCHESTRATOR: 300,
    Role.WRITER: 900,
    Role.EXTRACTOR: 1_200,
    Role.READER: 1_000,
}


def _keyed(chain: tuple[Candidate, ...]) -> list[Candidate]:
    return [c for c in chain if api_key(c.provider)]


def available(role: Role) -> list[Candidate]:
    """Who would be asked now: the role's chain, without providers that have
    no key."""
    return _keyed((EMAIL_CHAINS if read_email() else CHAINS)[role])


def _params(role: Role, candidate: Candidate, temperature: float) -> dict:
    # Gemini 3 is tuned for its default temperature, and Google warns that
    # lower values degrade it, so it is left alone.
    params: dict = {}
    if candidate.provider != "gemini":
        params["temperature"] = temperature
    if candidate.provider == "openrouter":
        # Only hosts that do not keep or train on what they are sent.
        params["provider"] = {"data_collection": "deny"}
    if candidate.provider == "groq" and role in REASONING_EFFORT:
        params["reasoning_effort"] = REASONING_EFFORT[role]
    return params


def get_model(role: Role, *, temperature: float = 0.3) -> Router:
    """The models for the given role, as one. Callers should prefer going
    through `ledger.invoke_model` rather than using this directly, so the
    daily spend cap and the degrade path are always honoured."""
    candidates = _keyed(CHAINS[role])
    if not candidates:
        raise RuntimeError(
            "no model provider key is set: add GROQ_API_KEY, GEMINI_API_KEY "
            "or OPENROUTER_API_KEY to .env"
        )
    return Router(
        candidates,
        email_candidates=_keyed(EMAIL_CHAINS[role]),
        expected_output=EXPECTED_OUTPUT[role],
        params=lambda candidate: _params(role, candidate, temperature),
        forced_429=frozenset(p.strip() for p in settings.llm_force_429.split(",") if p.strip()),
    )
