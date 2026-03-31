"""Data models for market data and opportunities."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Literal


class MarketType(str, Enum):
    """Type of prediction market."""
    BINARY = "binary"           # Single YES/NO condition
    NEGRISK = "negrisk"         # Multi-condition (mutually exclusive)
    SCALAR = "scalar"           # Numeric range


class OpportunityType(str, Enum):
    """Type of detected opportunity."""
    SINGLE_CONDITION_ARB = "single_condition_arb"  # YES + NO < 1
    NEGRISK_REBALANCE = "negrisk_rebalance"        # Sum != 1
    SPREAD_ANOMALY = "spread_anomaly"              # Unusual spread
    NEW_MARKET = "new_market"                      # Recently launched
    BOT_PATTERN = "bot_pattern"                    # Detected bot behavior
    PRICE_MOVEMENT = "price_movement"              # Significant move


@dataclass
class Token:
    """A tradeable token (YES or NO outcome)."""
    token_id: str
    outcome: Literal["YES", "NO"]
    price: float              # Current best price (0-1)
    best_bid: float | None    # Best bid price
    best_ask: float | None    # Best ask price
    bid_depth: float          # Total $ depth on bid side
    ask_depth: float          # Total $ depth on ask side


@dataclass
class Market:
    """A prediction market."""
    market_id: str
    condition_id: str
    question: str
    market_type: MarketType
    tokens: list[Token]

    # Metadata
    end_date: datetime | None
    created_at: datetime | None
    volume_24h: float
    liquidity: float

    # For NegRisk markets - which event this belongs to
    event_id: str | None = None

    # Computed at capture time
    captured_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def yes_price(self) -> float | None:
        """Get YES token price."""
        for token in self.tokens:
            if token.outcome == "YES":
                return token.price
        return None

    @property
    def no_price(self) -> float | None:
        """Get NO token price."""
        for token in self.tokens:
            if token.outcome == "NO":
                return token.price
        return None

    @property
    def price_sum(self) -> float:
        """Sum of all token prices (should be ~1.0 for efficient market)."""
        return sum(t.price for t in self.tokens)

    @property
    def spread_from_unity(self) -> float:
        """How far the price sum is from 1.0."""
        return abs(1.0 - self.price_sum)

    @property
    def min_depth(self) -> float:
        """Minimum depth across all tokens (limiting factor for arb)."""
        return min(min(t.bid_depth, t.ask_depth) for t in self.tokens)

    @property
    def days_to_resolution(self) -> float | None:
        """Days until market resolves."""
        if self.end_date is None:
            return None
        delta = self.end_date - datetime.utcnow()
        return delta.total_seconds() / 86400


@dataclass
class NegRiskEvent:
    """A NegRisk event containing multiple mutually exclusive markets."""
    event_id: str
    title: str
    markets: list[Market]
    captured_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def price_sum(self) -> float:
        """Sum of YES prices across all conditions (should be ~1.0)."""
        return sum(m.yes_price or 0 for m in self.markets)

    @property
    def spread_from_unity(self) -> float:
        """How far the total probability is from 1.0."""
        return abs(1.0 - self.price_sum)

    @property
    def min_depth(self) -> float:
        """Minimum depth across all conditions."""
        return min(m.min_depth for m in self.markets)


@dataclass
class Opportunity:
    """A detected trading opportunity."""
    opportunity_id: str
    opportunity_type: OpportunityType

    # What we found
    market_id: str
    event_id: str | None           # For NegRisk
    spread: float                   # Deviation from fair value
    spread_pct: float              # As percentage

    # Context
    depth_available: float          # How much we could deploy
    estimated_profit: float         # Expected profit at this depth
    estimated_profit_pct: float    # As percentage

    # Timing
    detected_at: datetime
    last_seen_at: datetime

    # Status
    is_actionable: bool             # Meets our thresholds

    # Fields with defaults must come last
    duration_seconds: float = 0.0   # How long it persisted
    rejection_reason: str | None = None

    # Raw data for analysis
    market_snapshot: Market | None = None
    event_snapshot: NegRiskEvent | None = None


@dataclass
class TradePattern:
    """Detected trading pattern (for bot detection)."""
    pattern_id: str
    market_id: str

    # Pattern characteristics
    trade_count: int
    avg_trade_size: float
    trade_frequency_per_minute: float
    size_consistency: float         # 0-1, higher = more consistent sizes
    timing_consistency: float       # 0-1, higher = more regular timing

    # Assessment
    is_bot_like: bool
    confidence: float               # 0-1

    detected_at: datetime


@dataclass
class PriceMovement:
    """Significant price movement event."""
    market_id: str

    # Movement details
    direction: Literal["up", "down"]
    start_price: float
    end_price: float
    change_pct: float

    # Timing
    started_at: datetime
    ended_at: datetime
    duration_seconds: float

    # Context
    volume_during: float
    trades_during: int

    # Analysis
    trigger: str | None = None      # News, bot activity, etc.
    reversion_observed: bool = False
    reversion_pct: float | None = None


# ---------------------------------------------------------------------------
# Hybrid trading system models
# ---------------------------------------------------------------------------


@dataclass
class WhaleWallet:
    """A tracked top-trader wallet."""
    wallet_address: str
    username: str | None
    rank: int
    category: str  # OVERALL, POLITICS, SPORTS, CRYPTO
    time_period: str  # WEEK, MONTH, ALL
    total_pnl: float
    volume: float
    last_updated: datetime


@dataclass
class WhaleTrade:
    """A trade made by a tracked whale wallet."""
    trade_id: str
    wallet_address: str
    market_id: str  # condition_id
    market_question: str
    side: Literal["BUY", "SELL"]
    outcome: Literal["YES", "NO"]
    size: float
    price: float
    timestamp: datetime


@dataclass
class ConsensusSignal:
    """Signal emitted when whale wallets agree on a market direction."""
    market_id: str
    market_question: str
    direction: Literal["YES", "NO"]
    whale_count: int
    total_whales_in_market: int
    consensus_pct: float
    total_volume: float
    avg_entry_price: float
    whale_wallets: list[str]
    market_slug: str = ""
    token_id: str = ""
    detected_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class ProbabilityEstimate:
    """AI-generated probability estimate for a market."""
    market_id: str
    market_question: str
    estimated_probability: float
    market_price: float
    divergence: float  # ai_prob - market_price (signed)
    divergence_pct: float  # abs(divergence) as percentage points
    reasoning: str
    confidence: float  # 0-1 based on agreement between ensemble runs
    individual_estimates: list[float] = field(default_factory=list)
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class TradingSignal:
    """Combined signal from whale consensus + AI analysis."""
    signal_id: str
    market_id: str
    market_question: str
    market_slug: str
    token_id: str  # CLOB token_id from whale trade data (avoids Gamma lookup)

    # Current state
    current_price: float
    recommended_side: Literal["YES", "NO"]

    # AI analysis
    ai_probability: float
    ai_reasoning: str
    ai_confidence: float

    # Whale consensus
    whale_consensus_pct: float
    whale_count: int
    whale_wallets: list[str]

    # Combined analysis
    confidence_score: float  # 0-100
    suggested_position_size: float
    expected_edge: float  # ai_prob - market_price (directional)

    # Status
    status: Literal["pending", "approved", "skipped", "expired", "executed"] = "pending"
    created_at: datetime = field(default_factory=datetime.utcnow)
    expires_at: datetime | None = None


@dataclass
class ExecutedTrade:
    """A trade that was executed (or paper-traded)."""
    trade_id: str
    signal_id: str
    market_id: str
    market_question: str
    side: Literal["YES", "NO"]
    size: float
    limit_price: float
    executed_price: float | None
    status: Literal["pending", "filled", "cancelled", "paper"]
    order_id: str | None
    paper_trade: bool
    executed_at: datetime = field(default_factory=datetime.utcnow)
    filled_at: datetime | None = None
    resolved_at: datetime | None = None
    outcome: Literal["won", "lost", "open"] | None = None
    pnl: float | None = None


@dataclass
class DailyReport:
    """Daily performance summary."""
    date: str  # YYYY-MM-DD
    signals_generated: int
    signals_approved: int
    signals_skipped: int
    trades_executed: int
    total_pnl: float
    total_volume: float
    win_rate: float | None
    current_bankroll: float
    brier_score: float | None
    open_positions: int
