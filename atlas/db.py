import os
from functools import lru_cache
from pathlib import Path

from sqlalchemy import ForeignKey, Index, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    signature: Mapped[str] = mapped_column(unique=True)
    exchange: Mapped[str]
    kind: Mapped[str]
    day: Mapped[str]
    filename: Mapped[str]
    imported_at: Mapped[str]
    accepted: Mapped[int] = mapped_column(default=0)


class MasterDownload(Base):
    __tablename__ = "master_downloads"
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)
    downloaded_on: Mapped[str]
    time_zone: Mapped[str]


class OfficialMaster(Base):
    __tablename__ = "official_masters"
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)
    files: Mapped[str]


class Listing(Base):
    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("exchange", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    exchange: Mapped[str]
    key: Mapped[str]
    isin: Mapped[str | None] = mapped_column(index=True)


class Member(Base):
    __tablename__ = "members"
    __table_args__ = (Index("member_listing", "listing_id", "source_id"),)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), primary_key=True)
    company: Mapped[str]
    symbol: Mapped[str]
    segment: Mapped[str]


class Coverage(Base):
    __tablename__ = "coverage"
    exchange: Mapped[str] = mapped_column(primary_key=True)
    day: Mapped[str] = mapped_column(primary_key=True)
    master_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class Quote(Base):
    __tablename__ = "quotes"
    __table_args__ = (Index("quote_day", "day"),)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), primary_key=True)
    day: Mapped[str] = mapped_column(primary_key=True)
    open: Mapped[str]
    high: Mapped[str]
    low: Mapped[str]
    close: Mapped[str]
    volume: Mapped[int]
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class IntradayBar(Base):
    __tablename__ = "intraday_bars"
    __table_args__ = (Index("intraday_bar_day", "day"),)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), primary_key=True)
    timestamp: Mapped[str] = mapped_column(primary_key=True)
    day: Mapped[str]
    interval: Mapped[int]
    open: Mapped[str]
    high: Mapped[str]
    low: Mapped[str]
    close: Mapped[str]
    volume: Mapped[int]


class Rejection(Base):
    __tablename__ = "rejections"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    row_number: Mapped[int]
    key: Mapped[str]
    reason: Mapped[str]


@lru_cache
def engine(dataset: str):
    if dataset not in {"demo", "real"}:
        raise ValueError("Unknown dataset")
    root = Path(os.environ.get("ATLAS_DATA_DIR", "data")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    db = create_engine(f"sqlite:///{(root / (dataset + '.sqlite3')).as_posix()}")

    @event.listens_for(db, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")

    Base.metadata.create_all(db)
    return db
