"""Gate.io API client utilities for the dashboard."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import json
import logging
import urllib.error
import urllib.parse
import urllib.request


LOGGER = logging.getLogger(__name__)


class GateApiError(RuntimeError):
    """Raised when the Gate.io API returns an error."""


def _parse_timestamp(value: Any) -> Optional[int]:
    """Convert a timestamp value to an ``int`` seconds representation."""
    if value in (None, "", 0, "0"):
        return None
    try:
        # Some endpoints return floats as strings, e.g. "1638334800" or "1638334800.0"
        return int(float(value))
    except (TypeError, ValueError):
        LOGGER.debug("Unable to parse timestamp value %r", value)
        return None


@dataclass
class CurrencyPair:
    """Representation of a Gate.io spot currency pair."""

    id: str
    base: str
    quote: str
    buy_start: Optional[int] = None
    sell_start: Optional[int] = None
    trade_start: Optional[int] = None

    @property
    def first_listed_timestamp(self) -> Optional[int]:
        """Best effort estimation of when the pair became tradable."""
        timestamps: List[int] = []
        for candidate in (self.trade_start, self.buy_start, self.sell_start):
            if isinstance(candidate, int):
                timestamps.append(candidate)
        if not timestamps:
            return None
        return max(timestamps)

    @property
    def first_listed_datetime(self) -> Optional[datetime]:
        ts = self.first_listed_timestamp
        if ts is None:
            return None
        return datetime.fromtimestamp(ts, tz=timezone.utc)


@dataclass
class Candlestick:
    """Simple container for candlestick data."""

    timestamp: int
    open_price: float
    close_price: float
    high_price: float
    low_price: float
    base_volume: float
    quote_volume: float

    @property
    def timestamp_dt(self) -> datetime:
        return datetime.fromtimestamp(self.timestamp, tz=timezone.utc)


class GateApiClient:
    """Minimal Gate.io API client focused on public market data."""

    def __init__(
        self,
        base_url: str = "https://api.gateio.ws/api/v4",
        *,
        timeout: float = 10.0,
        user_agent: str = "CodexGateDashboard/1.0",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.headers = {
            "Accept": "application/json",
            "User-Agent": user_agent,
        }
        self._currency_cache: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------
    def _build_url(self, path: str, params: Optional[Dict[str, Any]]) -> str:
        url = f"{self.base_url}{path}"
        if params:
            encoded = urllib.parse.urlencode(params, doseq=True)
            url = f"{url}?{encoded}"
        return url

    def _request_json(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        url = self._build_url(path, params)
        request = urllib.request.Request(url, headers=self.headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                if response.status != 200:
                    raise GateApiError(f"Non-success status code {response.status} for {url}")
                payload = response.read()
        except urllib.error.HTTPError as exc:  # pragma: no cover - network failures
            raise GateApiError(f"HTTP error when calling {url}: {exc}") from exc
        except urllib.error.URLError as exc:  # pragma: no cover - network failures
            raise GateApiError(f"Network error when calling {url}: {exc}") from exc

        try:
            return json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise GateApiError(f"Failed to decode JSON response from {url}") from exc

    # ------------------------------------------------------------------
    def get_currency_pairs(self) -> List[CurrencyPair]:
        raw_pairs = self._request_json("/spot/currency_pairs")
        pairs: List[CurrencyPair] = []
        for item in raw_pairs:
            pair = CurrencyPair(
                id=item.get("id", ""),
                base=item.get("base", ""),
                quote=item.get("quote", ""),
                buy_start=_parse_timestamp(item.get("buy_start")),
                sell_start=_parse_timestamp(item.get("sell_start")),
                trade_start=_parse_timestamp(item.get("trade_start")),
            )
            pairs.append(pair)
        return pairs

    def get_spot_ticker(self, pair_id: str) -> Dict[str, Any]:
        payload = self._request_json("/spot/tickers", params={"currency_pair": pair_id})
        if isinstance(payload, list) and payload:
            return payload[0]
        raise GateApiError(f"Ticker data not found for pair {pair_id}")

    def get_currency_details(self, currency: str) -> Dict[str, Any]:
        key = currency.upper()
        if key not in self._currency_cache:
            self._currency_cache[key] = self._request_json(f"/spot/currencies/{key}")
        return self._currency_cache[key]

    def get_futures_contracts(self, settlement: str) -> List[Dict[str, Any]]:
        return self._request_json(f"/futures/{settlement}/contracts")

    def get_candlesticks(
        self,
        pair_id: str,
        *,
        interval: str = "1h",
        limit: int = 2,
    ) -> List[Candlestick]:
        payload = self._request_json(
            "/spot/candlesticks",
            params={
                "currency_pair": pair_id,
                "interval": interval,
                "limit": str(limit),
            },
        )
        candles: List[Candlestick] = []
        for item in payload:
            try:
                timestamp = _parse_timestamp(item[0])
                if timestamp is None:
                    continue
                candle = Candlestick(
                    timestamp=timestamp,
                    open_price=float(item[1]),
                    close_price=float(item[2]),
                    high_price=float(item[3]),
                    low_price=float(item[4]),
                    base_volume=float(item[5]),
                    quote_volume=float(item[6]) if len(item) > 6 else 0.0,
                )
                candles.append(candle)
            except (IndexError, ValueError, TypeError):
                LOGGER.debug("Skipping malformed candlestick entry: %r", item)
        candles.sort(key=lambda c: c.timestamp)
        return candles


__all__ = [
    "Candlestick",
    "CurrencyPair",
    "GateApiClient",
    "GateApiError",
]
