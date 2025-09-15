from datetime import datetime, timedelta, timezone

import pytest

from gate_dashboard.api import Candlestick, CurrencyPair
from gate_dashboard.dashboard import (
    TokenListing,
    detect_volume_alerts,
    gather_token_stats,
    identify_recent_listings,
)


class DummyClient:
    def __init__(self, *, tickers=None, currencies=None, futures=None, candles=None):
        self.tickers = tickers or {}
        self.currencies = currencies or {}
        self.futures = futures or {}
        self.candles = candles or {}

    def get_currency_pairs(self):  # pragma: no cover - not used in tests
        raise NotImplementedError

    def get_spot_ticker(self, pair_id):
        return self.tickers[pair_id]

    def get_currency_details(self, currency):
        return self.currencies[currency]

    def get_futures_contracts(self, settlement):
        return self.futures.get(settlement, [])

    def get_candlesticks(self, pair_id, *, interval, limit):
        return self.candles[(pair_id, interval, limit)]


@pytest.fixture
def reference_time():
    return datetime(2025, 9, 15, tzinfo=timezone.utc)


def make_pair(pair_id: str, *, base: str, quote: str, days_ago: int, reference: datetime) -> CurrencyPair:
    ts = int((reference - timedelta(days=days_ago)).timestamp())
    return CurrencyPair(id=pair_id, base=base, quote=quote, trade_start=ts)


def test_identify_recent_listings_groups_by_base(reference_time):
    pairs = [
        make_pair("AAA_USDT", base="AAA", quote="USDT", days_ago=5, reference=reference_time),
        make_pair("AAA_ETH", base="AAA", quote="ETH", days_ago=4, reference=reference_time),
        make_pair("BBB_USDT", base="BBB", quote="USDT", days_ago=40, reference=reference_time),
        make_pair("CCC_USDT", base="CCC", quote="USDT", days_ago=1, reference=reference_time),
    ]
    listings = identify_recent_listings(pairs, days=30, reference_time=reference_time)
    assert [listing.token for listing in listings] == ["AAA", "CCC"]
    assert listings[0].first_listed_at == pairs[0].first_listed_datetime
    assert listings[0].format_pair_list() == "AAA_USDT, AAA_ETH"


def test_gather_token_stats_aggregates_market_data(reference_time):
    listing = TokenListing(
        token="AAA",
        first_listed_at=reference_time - timedelta(days=3),
        pairs=[make_pair("AAA_USDT", base="AAA", quote="USDT", days_ago=3, reference=reference_time)],
    )
    client = DummyClient(
        tickers={
            "AAA_USDT": {
                "quote_volume": "123456.78",
                "last": "0.45",
                "change_percentage": "5.5",
            }
        },
        currencies={
            "AAA": {"market_cap": "1000000", "market_cap_currency": "USD"}
        },
        futures={
            "usdt": [{"name": "AAA_USDT"}],
            "usd": [],
            "btc": [],
        },
    )
    stats = gather_token_stats(client, [listing])
    assert len(stats) == 1
    result = stats[0]
    assert result.market_cap == pytest.approx(1_000_000)
    assert result.volume_24h == pytest.approx(123_456.78)
    assert result.has_futures is True
    assert result.primary_pair == "AAA_USDT"
    assert result.price_change_pct == pytest.approx(5.5)


def test_detect_volume_alerts_flags_significant_moves(reference_time):
    pair = make_pair("AAA_USDT", base="AAA", quote="USDT", days_ago=3, reference=reference_time)
    listing = TokenListing(token="AAA", first_listed_at=reference_time, pairs=[pair])
    client = DummyClient(
        futures={},
        tickers={},
        currencies={},
        candles={
            ("AAA_USDT", "1h", 3): [
                Candlestick(
                    timestamp=int((reference_time - timedelta(hours=2)).timestamp()),
                    open_price=1.0,
                    close_price=1.0,
                    high_price=1.0,
                    low_price=1.0,
                    base_volume=100.0,
                    quote_volume=100.0,
                ),
                Candlestick(
                    timestamp=int((reference_time - timedelta(hours=1)).timestamp()),
                    open_price=1.0,
                    close_price=1.1,
                    high_price=1.2,
                    low_price=0.9,
                    base_volume=250.0,
                    quote_volume=275.0,
                ),
            ]
        },
    )
    alerts = detect_volume_alerts(
        client,
        [listing],
        interval="1h",
        minimum_volume_ratio=2.0,
        minimum_price_change=2.0,
    )
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.pair == "AAA_USDT"
    assert alert.volume_ratio == pytest.approx(2.5)
    assert alert.price_change_pct == pytest.approx(10.0)
