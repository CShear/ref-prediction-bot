"""AI probability engine — estimate market probabilities via Claude."""

import json
import re
import statistics
from datetime import datetime

import anthropic
import httpx
import structlog

from pmbot.config import settings
from pmbot.data import database as db
from pmbot.data.models import ProbabilityEstimate
from pmbot.ai.news_fetcher import NewsFetcher
from pmbot.ai.prompts import SUPERFORECASTER_SYSTEM, build_forecast_prompt

logger = structlog.get_logger()


class AIEngine:
    """Uses Claude to estimate true probabilities for Polymarket markets."""

    def __init__(self):
        if not settings.claude_api_key:
            raise ValueError("CLAUDE_API_KEY must be set")
        self._client = anthropic.Anthropic(api_key=settings.claude_api_key)
        self._news = NewsFetcher()

    async def estimate_probability(
        self,
        market_id: str,
        market_question: str,
        market_description: str,
        current_price: float,
        whale_activity: str = "",
    ) -> ProbabilityEstimate:
        """Run an ensemble of 3 predictions and return the median estimate."""
        # Gather news context
        news_summary = await self._news.build_news_summary(market_question)

        # Build prompt
        prompt = build_forecast_prompt(
            question=market_question,
            description=market_description,
            current_price=current_price,
            news_summary=news_summary,
            whale_activity=whale_activity,
        )

        # Run ensemble with temperature variation
        temperatures = [
            settings.ai_temperature_low,
            settings.ai_temperature_mid,
            settings.ai_temperature_high,
        ]
        estimates: list[float] = []
        reasoning = ""

        for temp in temperatures:
            prob, reason = self._run_single_prediction(prompt, temp)
            if prob is not None:
                estimates.append(prob)
                if not reasoning:
                    reasoning = reason  # Keep first reasoning

        if not estimates:
            logger.warning("ai_all_predictions_failed", market_id=market_id)
            # Fall back to market price
            estimates = [current_price]
            reasoning = "AI prediction failed; falling back to market price."

        # Take median
        median_prob = statistics.median(estimates)

        # Calculate divergence (signed: positive means AI thinks YES is underpriced)
        divergence = median_prob - current_price
        divergence_pct = abs(divergence) * 100  # in percentage points

        # Confidence: based on agreement between runs (low variance = high confidence)
        if len(estimates) > 1:
            variance = statistics.variance(estimates)
            confidence = max(0.0, min(1.0, 1.0 - (variance * 20)))  # Scale variance to 0-1
        else:
            confidence = 0.5

        estimate = ProbabilityEstimate(
            market_id=market_id,
            market_question=market_question,
            estimated_probability=median_prob,
            market_price=current_price,
            divergence=divergence,
            divergence_pct=divergence_pct,
            reasoning=reasoning,
            confidence=confidence,
            individual_estimates=estimates,
        )

        # Store in database
        await db.insert_ai_prediction(
            market_id=market_id,
            market_question=market_question,
            estimated_probability=median_prob,
            market_price=current_price,
            divergence=divergence,
            divergence_pct=divergence_pct,
            reasoning=reasoning,
            confidence=confidence,
            individual_estimates=json.dumps(estimates),
            timestamp=datetime.utcnow().isoformat(),
        )

        logger.info(
            "ai_prediction",
            market_id=market_id[:12],
            ai_prob=f"{median_prob:.3f}",
            market_price=f"{current_price:.3f}",
            divergence=f"{divergence:+.3f}",
            confidence=f"{confidence:.2f}",
            estimates=estimates,
        )

        return estimate

    def _run_single_prediction(
        self, prompt: str, temperature: float
    ) -> tuple[float | None, str]:
        """Run a single Claude API call and parse the response.

        Returns (probability, reasoning) or (None, "") on failure.
        """
        try:
            response = self._client.messages.create(
                model=settings.ai_model,
                max_tokens=500,
                temperature=temperature,
                system=SUPERFORECASTER_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )

            text = response.content[0].text if response.content else ""
            return self._parse_response(text)

        except Exception as e:
            logger.warning("ai_prediction_failed", error=str(e), temperature=temperature)
            return None, ""

    @staticmethod
    def _parse_response(text: str) -> tuple[float | None, str]:
        """Parse PROBABILITY: 0.XX and REASONING: from response text."""
        prob = None
        reasoning = ""

        # Extract probability
        prob_match = re.search(r"PROBABILITY:\s*(0\.\d+|1\.0+|0|1)", text)
        if prob_match:
            prob = float(prob_match.group(1))
            prob = max(0.01, min(0.99, prob))  # Clamp to avoid extremes

        # Extract reasoning
        reason_match = re.search(r"REASONING:\s*(.+)", text, re.DOTALL)
        if reason_match:
            reasoning = reason_match.group(1).strip()[:500]

        return prob, reasoning

    async def get_market_description(self, market_id: str) -> tuple[str, str, str]:
        """Fetch market question, description, and slug from Gamma API.

        Returns (question, description, slug).
        """
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{settings.polymarket_gamma_url}/markets",
                    params={"condition_id": market_id, "limit": 1},
                )
                response.raise_for_status()
                markets = response.json()
                if markets and isinstance(markets, list):
                    m = markets[0]
                    return (
                        m.get("question", ""),
                        m.get("description", ""),
                        m.get("slug", ""),
                    )
        except Exception as e:
            logger.warning("gamma_market_fetch_failed", market_id=market_id, error=str(e))
        return ("", "", "")
