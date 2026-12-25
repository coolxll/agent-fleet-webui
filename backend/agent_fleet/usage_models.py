"""SQLite domain models for multi-host Magpie usage aggregation."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from agent_fleet.db import Base
from agent_fleet.models import new_id, utcnow


class UsageDaily(Base):
    """Pre-aggregated daily Magpie usage bucket per runtime/provider/model/agent."""

    __tablename__ = "magpie_usage_daily"
    __table_args__ = (
        UniqueConstraint(
            "runtime_id",
            "day",
            "provider",
            "model",
            "agent",
            name="uq_magpie_usage_daily_key",
        ),
        Index("ix_magpie_usage_daily_day_rt", "day", "runtime_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    runtime_id: Mapped[str] = mapped_column(
        String, ForeignKey("runtimes.id", ondelete="CASCADE"), index=True
    )
    day: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD
    provider: Mapped[str] = mapped_column(String, default="")
    model: Mapped[str] = mapped_column(String, default="")
    agent: Mapped[str] = mapped_column(String, default="")

    requests: Mapped[int] = mapped_column(Integer, default=0)
    ok_requests: Mapped[int] = mapped_column(Integer, default=0)
    error_requests: Mapped[int] = mapped_column(Integer, default=0)

    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(BigInteger, default=0)

    total_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    latency_count: Mapped[int] = mapped_column(Integer, default=0)
    total_ttft_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    ttft_count: Mapped[int] = mapped_column(Integer, default=0)

    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UsageSyncState(Base):
    """Per-runtime Magpie usage collection status."""

    __tablename__ = "magpie_usage_sync_state"

    runtime_id: Mapped[str] = mapped_column(
        String, ForeignKey("runtimes.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String, default="never")  # ok | missing | error | never
    computer_id: Mapped[str | None] = mapped_column(String, nullable=True)
    source_path: Mapped[str | None] = mapped_column(String, nullable=True)
    records_scanned: Mapped[int] = mapped_column(Integer, default=0)
    days_window: Mapped[int] = mapped_column(Integer, default=30)
    last_record_at: Mapped[str | None] = mapped_column(String, nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
