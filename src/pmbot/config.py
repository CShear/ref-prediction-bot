"""Configuration management using pydantic-settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from typing import Literal


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Environment
    environment: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Database
    database_url: str = "sqlite+aiosqlite:///data/pmbot.db"
    database_path: str = "data/pmbot.db"

    # Polymarket API
    polymarket_api_key: str | None = None
    polymarket_api_secret: str | None = None

    # Polygon wallet
    polygon_private_key: str | None = None
    polygon_proxy_wallet: str | None = None  # Polymarket proxy wallet address (funder)
    polygon_rpc_url: str = "https://polygon.drpc.org"  # Public Polygon RPC

    # Telegram alerts
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    # Claude API
    claude_api_key: str | None = None

    # NewsData.io
    newsdata_api_key: str | None = None

    # Phase 0 Settings
    phase0_log_interval_seconds: int = Field(default=60, ge=10)
    phase0_min_spread_threshold: float = Field(default=0.01, ge=0.001)

    # Polymarket endpoints
    polymarket_clob_url: str = "https://clob.polymarket.com"
    polymarket_gamma_url: str = "https://gamma-api.polymarket.com"
    polymarket_data_api_url: str = "https://data-api.polymarket.com"
    polymarket_ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

    # Trading configuration
    initial_bankroll: float = 5000.0
    max_position_pct: float = Field(default=0.05, ge=0.01, le=0.20)
    max_exposure_pct: float = Field(default=0.60, ge=0.10, le=1.0)
    daily_loss_limit_pct: float = Field(default=0.05, ge=0.01, le=0.20)

    # Whale tracking
    whale_watchlist_size: int = Field(default=50, ge=10, le=200)
    whale_min_volume: float = Field(default=10000.0, ge=0.0)
    whale_consensus_threshold: float = Field(default=0.60, ge=0.40, le=0.95)
    whale_min_count: int = Field(default=7, ge=2, le=50)
    whale_poll_interval_sec: int = Field(default=30, ge=10, le=120)
    leaderboard_refresh_interval_min: int = Field(default=15, ge=5, le=60)
    whale_trade_lookback_hours: int = Field(default=24, ge=1, le=72)

    # AI engine
    ai_model: str = "claude-haiku-4-5-20251001"
    ai_divergence_threshold: float = Field(default=0.10, ge=0.02, le=0.30)
    ai_temperature_low: float = 0.3
    ai_temperature_mid: float = 0.5
    ai_temperature_high: float = 0.7

    # Signal generation
    signal_timeout_minutes: int = Field(default=30, ge=5, le=120)
    signal_min_confidence: float = Field(default=30.0, ge=0.0, le=100.0)

    # Risk management
    enable_paper_trading: bool = True
    auto_execute: bool = True  # Auto-execute trades without Telegram approval

    # Scheduler
    scheduler_timezone: str = "America/New_York"


# Global settings instance
settings = Settings()
