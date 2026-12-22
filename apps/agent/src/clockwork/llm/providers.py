"""The providers, and what each one's free tier allows."""

from dataclasses import dataclass

from ..config import settings

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
}


#: Providers whose terms for the free tier say what is sent is not used to
#: train models, so they may be sent a client's email. Gemini's unpaid tier
#: says the opposite. A provider added here has had its terms read.
#: openrouter is asked for hosts that keep no data (models.py).
MAY_READ_EMAIL = frozenset({"groq", "openrouter"})


@dataclass(frozen=True)
class Budget:
    """One allowance. Models that share an allowance share a budget."""

    name: str
    #: None: the provider does not publish it. It is learned from the refusal
    #: that names it (client.py), and until then only that refusal stops us.
    requests_minute: int | None = None
    tokens_minute: int | None = None
    requests_day: int | None = None
    tokens_day: int | None = None
    #: Where midnight starts a new day's allowance. None: the day's allowance
    #: comes back continuously, a request at a time.
    day_zone: str | None = None

    def limits(self) -> dict[str, int | None]:
        return {
            "requests_minute": self.requests_minute,
            "tokens_minute": self.tokens_minute,
            "requests_day": self.requests_day,
            "tokens_day": self.tokens_day,
        }


@dataclass(frozen=True)
class Candidate:
    provider: str  # a key of BASE_URLS
    model_id: str  # provider/model, as the ledger and the trace show it
    price: tuple[float, float]  # USD per million tokens: (input, output)
    budget: Budget

    @property
    def model(self) -> str:
        """The provider's own name for it."""
        return self.model_id.removeprefix(f"{self.provider}/")


def api_key(provider: str) -> str | None:
    return {
        "groq": settings.groq_api_key,
        "gemini": settings.gemini_api_key,
        "openrouter": settings.openrouter_api_key,
    }[provider]
