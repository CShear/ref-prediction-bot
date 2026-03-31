"""Confidence scoring for trading signals."""


class ConfidenceScorer:
    """Scores signals 0-100 based on whale consensus + AI divergence + liquidity."""

    def score(
        self,
        whale_consensus_pct: float,
        whale_count: int,
        ai_divergence_pct: float,
        ai_confidence: float,
        market_liquidity: float,
    ) -> float:
        """Calculate overall confidence score (0-100).

        Components:
        - Whale consensus strength: 0-30 pts
        - AI divergence magnitude: 0-30 pts
        - Market liquidity: 0-20 pts
        - Whale count / AI agreement: 0-20 pts
        """
        # Whale consensus: 60% → 0 pts, 100% → 30 pts
        whale_score = max(0.0, (whale_consensus_pct - 0.60) / 0.40) * 30

        # AI divergence: 2% → 0 pts, 20%+ → 30 pts
        ai_div_score = min(max(0.0, (ai_divergence_pct - 2) / 18) * 30, 30)

        # Market liquidity: $0 → 0 pts, $50k+ → 20 pts
        liq_score = min(market_liquidity / 50_000 * 20, 20)

        # Whale count + AI confidence: more whales and higher AI agreement = better
        count_score = min(whale_count / 10 * 10, 10)  # Max 10 pts for 10+ whales
        ai_conf_score = ai_confidence * 10  # 0-10 pts

        total = whale_score + ai_div_score + liq_score + count_score + ai_conf_score
        return min(round(total, 1), 100.0)
