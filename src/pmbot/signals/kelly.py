"""Position sizing via simplified Kelly criterion."""

from pmbot.config import settings


class PositionSizer:
    """Calculates suggested position size based on edge and confidence."""

    def calculate(
        self,
        edge: float,
        confidence_score: float,
        bankroll: float | None = None,
    ) -> float:
        """Calculate position size in USD.

        Args:
            edge: Estimated edge as a fraction (e.g., 0.10 for 10%).
            confidence_score: 0-100 confidence score.
            bankroll: Current bankroll. Defaults to settings.initial_bankroll.

        Returns:
            Suggested position size in USD, rounded to nearest $10.
        """
        if bankroll is None:
            bankroll = settings.initial_bankroll

        # Simplified half-Kelly: f = (edge * confidence) / 2
        # Divide by 2 for safety (half-Kelly is standard practice)
        kelly_fraction = abs(edge) * (confidence_score / 100) / 2

        # Cap at max_position_pct
        kelly_fraction = min(kelly_fraction, settings.max_position_pct)

        size = kelly_fraction * bankroll

        # Minimum $1, round to nearest $1
        size = max(1.0, round(size))

        # Hard cap at max_position_pct of bankroll
        size = min(size, bankroll * settings.max_position_pct)

        return size
