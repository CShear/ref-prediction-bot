"""Prompt templates for the AI probability engine."""

SUPERFORECASTER_SYSTEM = (
    "You are a superforecaster — a probability estimator with a strong track record "
    "of well-calibrated predictions. Your goal is to maximize accuracy by minimizing "
    "Brier scores. You are precise, evidence-based, and resistant to narrative bias."
)

FORECAST_TEMPLATE = """\
Estimate the probability that the following prediction market question resolves YES.

**Market Question**: {question}

**Description / Resolution Criteria**:
{description}

**Current Market Price**: {current_price:.1%} (this is the market's implied probability)

**Recent Relevant News**:
{news_summary}

**Whale Trader Activity**:
{whale_activity}

**Instructions**:
1. Consider base rates and reference classes for similar events.
2. Weigh the recent news and whale activity as additional evidence.
3. Be careful not to anchor too heavily on the current market price.
4. If you have no strong evidence, stay close to the market price.

You MUST begin your response with exactly these two lines (no preamble):
PROBABILITY: 0.XX
REASONING: <your 1-3 sentence justification>
"""


def build_forecast_prompt(
    question: str,
    description: str,
    current_price: float,
    news_summary: str,
    whale_activity: str,
) -> str:
    """Fill in the forecast prompt template."""
    return FORECAST_TEMPLATE.format(
        question=question,
        description=description or "No additional description provided.",
        current_price=current_price,
        news_summary=news_summary or "No recent news found.",
        whale_activity=whale_activity or "No whale activity detected.",
    )
