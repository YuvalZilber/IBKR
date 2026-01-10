"""Configuration schema and validation using Pydantic."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class IBKRConnectionConfig(BaseModel):
    """IBKR connection configuration."""

    host: str = "127.0.0.1"
    port: int
    client_id: int = 1
    timeout: int = 30
    readonly: bool = False
    ssl: bool = False


class IBKRConfig(BaseModel):
    """IBKR configuration with paper and/or live connections."""

    paper: IBKRConnectionConfig | None = None
    live: IBKRConnectionConfig | None = None

    @model_validator(mode="after")
    def validate_at_least_one_connection(self) -> "IBKRConfig":
        if self.paper is None and self.live is None:
            raise ValueError("At least one of 'paper' or 'live' must be configured")
        return self

    @field_validator("paper", mode="after")
    @classmethod
    def validate_paper_port(cls, v: IBKRConnectionConfig | None) -> IBKRConnectionConfig | None:
        if v is not None and v.port not in (7497, 4002):
            raise ValueError(f"Paper port must be 7497 (TWS) or 4002 (Gateway), got {v.port}")
        return v

    @field_validator("live", mode="after")
    @classmethod
    def validate_live_port(cls, v: IBKRConnectionConfig | None) -> IBKRConnectionConfig | None:
        if v is not None and v.port not in (7496, 4001):
            raise ValueError(f"Live port must be 7496 (TWS) or 4001 (Gateway), got {v.port}")
        return v


class RiskConfig(BaseModel):
    """Per-strategy risk configuration."""

    max_position_pct: float = Field(default=0.20, ge=0, le=1)
    max_loss_per_trade_pct: float = Field(default=0.02, ge=0, le=1)
    max_daily_loss_pct: float = Field(default=0.05, ge=0, le=1)
    max_open_positions: int = Field(default=3, ge=1)
    require_stop_loss: bool = True


class StrategyConfig(BaseModel):
    """Individual strategy configuration."""

    id: str
    type: str
    mode: str = Field(pattern="^(paper|live)$")
    budget: float = Field(gt=0)
    enabled: bool = True
    symbols: list[str]
    params: dict[str, Any] = Field(default_factory=dict)
    risk: RiskConfig = Field(default_factory=RiskConfig)


class NotificationsConfig(BaseModel):
    """Notification configuration."""

    enabled: bool = False
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None


class Config(BaseModel):
    """Main configuration model."""

    ibkr: IBKRConfig
    strategies: list[StrategyConfig]
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    db_path: str = "data/trading.db"
    log_level: str = "INFO"
    log_file: str = "logs/trading.log"
    require_confirmation_for_live: bool = True
    global_max_loss_pct: float = Field(default=0.10, ge=0, le=1)

    @model_validator(mode="after")
    def validate_strategies(self) -> "Config":
        # Check unique strategy IDs
        ids = [s.id for s in self.strategies]
        if len(ids) != len(set(ids)):
            raise ValueError("Strategy IDs must be unique")

        # Check that paper connection exists if any strategy uses paper mode
        paper_strategies = [s for s in self.strategies if s.mode == "paper"]
        if paper_strategies and self.ibkr.paper is None:
            raise ValueError(
                f"Strategy '{paper_strategies[0].id}' uses paper mode but ibkr.paper is not configured"
            )

        # Check that live connection exists if any strategy uses live mode
        live_strategies = [s for s in self.strategies if s.mode == "live"]
        if live_strategies and self.ibkr.live is None:
            raise ValueError(
                f"Strategy '{live_strategies[0].id}' uses live mode but ibkr.live is not configured"
            )

        return self


def load_config(config_path: str | Path) -> Config:
    """Load and validate configuration from YAML file."""
    config_path = Path(config_path)

    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    with open(config_path) as f:
        raw_config = yaml.safe_load(f)

    return Config(**raw_config)
