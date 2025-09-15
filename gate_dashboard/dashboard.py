"""Business logic for Gate.io listing analytics."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Sequence

from .api import CurrencyPair, GateApiClient, GateApiError


@dataclass
class TokenListing:
    token: str
    first_listed_at: datetime
    pairs: List[CurrencyPair] = field(default_factory=list)

    def add_pair(self, pair: CurrencyPair) -> None:
        if pair not in self.pairs:
            self.pairs.append(pair)
        pair_time = pair.first_listed_datetime
        if pair_time and pair_time < self.first_listed_at:
            self.first_listed_at = pair_time

    def sorted_pairs(self) -> List[CurrencyPair]:
        return sorted(
            self.pairs,
            key=lambda pair: pair.first_listed_datetime or datetime.max.replace(tzinfo=timezone.utc),
        )

    def format_pair_list(self) -> str:
        return ", ".join(pair.id for pair in self.sorted_pairs())


@dataclass
class TokenStats:
    token: str
    primary_pair: Optional[str]
    first_listed_at: datetime
    market_cap: Optional[float]
    market_cap_currency: Optional[str]
    volume_24h: Optional[float]
    volume_quote_currency: Optional[str]
    last_price: Optional[float]
    price_change_pct: Optional[float]
    has_futures: bool
    futures_markets: List[str] = field(default_factory=list)


@dataclass
class VolumeAlert:
    token: str
    pair: str
    volume_ratio: float
    price_change_pct: float
    current_volume: float
    previous_volume: float


def identify_recent_listings(
    pairs: Sequence[CurrencyPair],
    *,
    days: int = 30,
    reference_time: Optional[datetime] = None,
) -> List[TokenListing]:
    reference_time = reference_time or datetime.now(timezone.utc)
    cutoff = reference_time - timedelta(days=days)

    listings: Dict[str, TokenListing] = {}
    for pair in pairs:
        listed_at = pair.first_listed_datetime
        if listed_at is None or listed_at < cutoff:
            continue
        entry = listings.get(pair.base)
        if entry is None:
            entry = TokenListing(token=pair.base, first_listed_at=listed_at, pairs=[pair])
            listings[pair.base] = entry
        else:
            entry.add_pair(pair)

    return sorted(listings.values(), key=lambda item: item.first_listed_at)


def _prefer_primary_pair(listing: TokenListing) -> Optional[CurrencyPair]:
    if not listing.pairs:
        return None
    preferred_quotes = ("USDT", "USD", "USDC", "BTC")
    pairs_by_priority = sorted(
        listing.pairs,
        key=lambda pair: (
            preferred_quotes.index(pair.quote)
            if pair.quote in preferred_quotes
            else len(preferred_quotes),
            pair.first_listed_datetime or datetime.max.replace(tzinfo=timezone.utc),
        ),
    )
    return pairs_by_priority[0]


def gather_token_stats(
    client: GateApiClient,
    listings: Iterable[TokenListing],
) -> List[TokenStats]:
    futures_symbols: Dict[str, List[str]] = {}
    for settlement in ("usdt", "usd", "btc"):
        try:
            contracts = client.get_futures_contracts(settlement)
        except GateApiError:
            continue
        for contract in contracts:
            symbol = str(contract.get("name") or contract.get("contract") or "").upper()
            if not symbol:
                continue
            futures_symbols.setdefault(symbol, []).append(settlement.upper())

    stats: List[TokenStats] = []
    for listing in listings:
        primary_pair = _prefer_primary_pair(listing)
        ticker_data: Dict[str, float] = {}
        if primary_pair is not None:
            try:
                ticker_data = client.get_spot_ticker(primary_pair.id)
            except GateApiError:
                ticker_data = {}

        market_cap: Optional[float] = None
        market_cap_currency: Optional[str] = None
        try:
            currency_details = client.get_currency_details(listing.token)
        except GateApiError:
            currency_details = {}
        else:
            raw_market_cap = currency_details.get("market_cap") or currency_details.get("marketcap")
            if raw_market_cap is not None:
                try:
                    market_cap = float(raw_market_cap)
                    market_cap_currency = currency_details.get("market_cap_currency", "USD")
                except (TypeError, ValueError):
                    market_cap = None

        volume_24h: Optional[float] = None
        volume_quote_currency: Optional[str] = None
        last_price: Optional[float] = None
        price_change_pct: Optional[float] = None
        if ticker_data:
            raw_volume = ticker_data.get("quote_volume") or ticker_data.get("base_volume")
            if raw_volume is not None:
                try:
                    volume_24h = float(raw_volume)
                    volume_quote_currency = primary_pair.quote if primary_pair else None
                except (TypeError, ValueError):
                    volume_24h = None
            raw_last = ticker_data.get("last") or ticker_data.get("close")
            if raw_last is not None:
                try:
                    last_price = float(raw_last)
                except (TypeError, ValueError):
                    last_price = None
            raw_change = ticker_data.get("change_percentage") or ticker_data.get("percent_change")
            if raw_change is not None:
                try:
                    price_change_pct = float(raw_change)
                except (TypeError, ValueError):
                    price_change_pct = None

        futures_key = primary_pair.id.upper() if primary_pair else listing.token.upper()
        has_futures = futures_key in futures_symbols
        futures_markets = futures_symbols.get(futures_key, [])

        stats.append(
            TokenStats(
                token=listing.token,
                primary_pair=primary_pair.id if primary_pair else None,
                first_listed_at=listing.first_listed_at,
                market_cap=market_cap,
                market_cap_currency=market_cap_currency,
                volume_24h=volume_24h,
                volume_quote_currency=volume_quote_currency,
                last_price=last_price,
                price_change_pct=price_change_pct,
                has_futures=has_futures,
                futures_markets=futures_markets,
            )
        )
    return stats


def detect_volume_alerts(
    client: GateApiClient,
    listings: Iterable[TokenListing],
    *,
    interval: str = "1h",
    minimum_volume_ratio: float = 2.0,
    minimum_price_change: float = 2.0,
) -> List[VolumeAlert]:
    alerts: List[VolumeAlert] = []
    for listing in listings:
        primary_pair = _prefer_primary_pair(listing)
        if primary_pair is None:
            continue
        try:
            candles = client.get_candlesticks(primary_pair.id, interval=interval, limit=3)
        except GateApiError:
            continue
        if len(candles) < 2:
            continue
        recent, previous = candles[-1], candles[-2]
        if previous.base_volume <= 0:
            continue
        volume_ratio = recent.base_volume / previous.base_volume
        if volume_ratio < minimum_volume_ratio:
            continue
        previous_close = previous.close_price or previous.open_price
        if previous_close <= 0:
            continue
        price_change_pct = ((recent.close_price - previous_close) / previous_close) * 100.0
        if price_change_pct < minimum_price_change:
            continue
        alerts.append(
            VolumeAlert(
                token=listing.token,
                pair=primary_pair.id,
                volume_ratio=volume_ratio,
                price_change_pct=price_change_pct,
                current_volume=recent.base_volume,
                previous_volume=previous.base_volume,
            )
        )
    return alerts


__all__ = [
    "TokenListing",
    "TokenStats",
    "VolumeAlert",
    "identify_recent_listings",
    "gather_token_stats",
    "detect_volume_alerts",
]
