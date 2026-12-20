"""Model router.

One agent, four jobs, different models -- because they are not the same
kind of work. Tool-choice reasoning has to hold a long transcript and pick
correctly; client-facing prose has to sound like a person; scoring and
extraction are cheap classification that runs many times per sync. Pricing
them all at the orchestrator's rate would make the daily spend cap
meaningless.

Each role has an ordered list of free providers, and a call goes to the
first that will take it (see fallback.py). A provider with no key in the
environment is left out.

Every call site goes through `Role`, never a model id: `ledger.invoke_model`
and `get_model` are the only two places a provider is named. That is what
makes the daily cap, the degrade path and the cost ledger possible at all.
"""

from enum import Enum

from .config import settings
from .fallback import Candidate, FallbackModel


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


# Free-tier limits as of December 2026 (docs/adr/0002-provider-fallback.md):
#   groq        10 requests/min, 100/day, 8k tokens/min, per model
#   gemini      per project and per model
#   openrouter  20 requests/min, 50/day, shared by every ":free" model
# Prices are the paid list price, so the spend cap means the same thing
# whichever provider answers. OpenRouter's free models have none.
GROQ_120B = Candidate("groq", "groq/openai/gpt-oss-120b", (0.15, 0.60))
GROQ_20B = Candidate("groq", "groq/openai/gpt-oss-20b", (0.075, 0.30))
GEMINI_LITE = Candidate("gemini", "gemini/gemini-3.5-flash-lite", (0.30, 2.50))
GEMINI_LITE_OLDER = Candidate("gemini", "gemini/gemini-3.1-flash-lite", (0.25, 1.50))
OPENROUTER_GLM = Candidate("openrouter", "openrouter/z-ai/glm-5.3:free", (0.0, 0.0))

# Groq's two models have separate budgets, so the writer and extractor stay
# off the one the orchestrator uses. The extractor runs most often, so it
# starts on the model with the largest daily allowance.
CHAINS: dict[Role, tuple[Candidate, ...]] = {
    Role.ORCHESTRATOR: (GROQ_120B, GEMINI_LITE, GEMINI_LITE_OLDER, OPENROUTER_GLM),
    Role.WRITER: (GROQ_20B, GEMINI_LITE, GEMINI_LITE_OLDER, OPENROUTER_GLM),
    Role.EXTRACTOR: (GEMINI_LITE, GEMINI_LITE_OLDER, GROQ_20B, OPENROUTER_GLM),
    Role.READER: (GROQ_120B, GEMINI_LITE, GEMINI_LITE_OLDER, OPENROUTER_GLM),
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

REQUEST_TIMEOUT_SECONDS = 90


def _api_key(provider: str) -> str | None:
    return {
        "groq": settings.groq_api_key,
        "gemini": settings.gemini_api_key,
        "openrouter": settings.openrouter_api_key,
    }[provider]


def available(role: Role) -> list[Candidate]:
    """The role's chain, without providers that have no key."""
    return [c for c in CHAINS[role] if _api_key(c.provider)]


def _params(role: Role, candidate: Candidate, temperature: float) -> dict:
    # Gemini 3 is tuned for its default temperature, and Google warns that
    # lower values degrade it, so it is left alone.
    params: dict = {}
    if candidate.provider != "gemini":
        params["temperature"] = temperature
    if candidate.provider == "groq" and role in REASONING_EFFORT:
        params["reasoning_effort"] = REASONING_EFFORT[role]
    return params


def get_model(role: Role, *, temperature: float = 0.3) -> FallbackModel:
    """Build a model for the given role. Callers should prefer going
    through `ledger.invoke_model` rather than using this directly, so the
    daily spend cap and the degrade path are always honoured."""
    candidates = available(role)
    if not candidates:
        raise RuntimeError(
            "no model provider key is set: add GROQ_API_KEY, GEMINI_API_KEY "
            "or OPENROUTER_API_KEY to .env"
        )
    # Imported here, not at the top of the module. LiteLLM takes about
    # twelve seconds to import, and importing it at module level meant
    # every cold start of the API paid that before answering anything --
    # including the dashboard, which never calls a model. On Vercel that
    # was long enough for the first visitor after a quiet spell to get
    # "Can't reach the agent". Now only a request that genuinely calls a
    # model pays it, once per instance.
    from strands.models.litellm import LiteLLMModel

    # The key is passed in rather than left for LiteLLM to find: settings
    # reads .env but does not export it, so an environment lookup works
    # where real variables are set (Vercel) and fails locally. Retries are
    # off because moving to the next provider beats retrying this one.
    entries = [
        (
            c,
            LiteLLMModel(
                client_args={
                    "api_key": _api_key(c.provider),
                    "max_retries": 0,
                    "num_retries": 0,
                    "timeout": REQUEST_TIMEOUT_SECONDS,
                },
                model_id=c.model_id,
                params=_params(role, c, temperature),
            ),
        )
        for c in candidates
    ]
    forced = frozenset(p.strip() for p in settings.llm_force_429.split(",") if p.strip())
    return FallbackModel(entries, forced_429=forced)
