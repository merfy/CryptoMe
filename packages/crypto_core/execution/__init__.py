"""Paper & live trading execution abstractions and risk guardrails."""

from crypto_core.execution.broker import (
    AccountSummary,
    Broker,
    EquityPoint,
    OrderIntent,
    OrderResult,
    Position,
    TradeRecord,
)
from crypto_core.execution.guardrails import RiskConfig, RiskGuardrails
from crypto_core.execution.paper_broker import (
    LiveBrokerNotConfiguredError,
    PaperBroker,
)

__all__ = [
    "AccountSummary",
    "Broker",
    "EquityPoint",
    "LiveBrokerNotConfiguredError",
    "OrderIntent",
    "OrderResult",
    "PaperBroker",
    "Position",
    "RiskConfig",
    "RiskGuardrails",
    "TradeRecord",
]
