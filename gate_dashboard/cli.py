"""Command line entry-point for the Gate.io dashboard."""
from __future__ import annotations

import argparse
from typing import Iterable, List, Sequence

from .api import GateApiClient, GateApiError
from .dashboard import (
    TokenListing,
    TokenStats,
    VolumeAlert,
    detect_volume_alerts,
    gather_token_stats,
    identify_recent_listings,
)


def _humanize_number(value: float) -> str:
    magnitude = abs(value)
    suffixes = (
        (1_000_000_000_000, "T"),
        (1_000_000_000, "B"),
        (1_000_000, "M"),
        (1_000, "K"),
    )
    for threshold, suffix in suffixes:
        if magnitude >= threshold:
            return f"{value / threshold:.2f}{suffix}"
    return f"{value:.2f}"


def _format_currency(value: float, currency: str | None) -> str:
    prefix = (currency or "").upper()
    if prefix:
        prefix = f"{prefix} "
    return f"{prefix}{_humanize_number(value)}"


def _format_optional(value, formatter) -> str:
    if value is None:
        return "N/D"
    return formatter(value)


def _render_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [len(header) for header in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    def _format_row(row: Sequence[str]) -> str:
        return " | ".join(cell.ljust(widths[idx]) for idx, cell in enumerate(row))

    divider = "-+-".join("-" * width for width in widths)
    lines = [_format_row(headers), divider]
    lines.extend(_format_row(row) for row in rows)
    return "\n".join(lines)


def _print_panel_a(listings: Sequence[TokenListing], *, days: int) -> None:
    print("=" * 80)
    print(f"Panel A: Tokens listados en los últimos {days} días")
    if not listings:
        print("No se encontraron listados recientes en Gate.io.")
        return
    rows: List[List[str]] = []
    for listing in listings:
        rows.append(
            [
                listing.token,
                listing.first_listed_at.strftime("%Y-%m-%d %H:%M UTC"),
                listing.format_pair_list(),
            ]
        )
    print(_render_table(["Token", "Listado", "Pares disponibles"], rows))


def _print_panel_b(stats: Iterable[TokenStats]) -> None:
    print("=" * 80)
    print("Panel B: Métricas clave de mercado")
    stats = list(stats)
    if not stats:
        print("No hay estadísticas disponibles para mostrar.")
        return
    rows: List[List[str]] = []
    for item in stats:
        rows.append(
            [
                item.token,
                item.primary_pair or "-",
                _format_optional(
                    item.market_cap,
                    lambda value: _format_currency(value, item.market_cap_currency),
                ),
                _format_optional(
                    item.volume_24h,
                    lambda value: _format_currency(value, item.volume_quote_currency),
                ),
                "Futuros" if item.has_futures else "Solo Spot",
            ]
        )
    print(
        _render_table(
            ["Token", "Par principal", "Market Cap", "Volumen 24h", "Mercado"],
            rows,
        )
    )


def _print_panel_c(alerts: Iterable[VolumeAlert], *, interval: str) -> None:
    print("=" * 80)
    print(f"Panel C: Alertas de volumen (intervalo {interval})")
    alerts = list(alerts)
    if not alerts:
        print("No se detectaron incrementos significativos de volumen con subidas de precio.")
        return
    rows: List[List[str]] = []
    for alert in alerts:
        rows.append(
            [
                alert.token,
                alert.pair,
                f"x{alert.volume_ratio:.2f}",
                f"{alert.price_change_pct:.2f}%",
                _humanize_number(alert.current_volume),
            ]
        )
    print(
        _render_table(
            ["Token", "Par", "Multiplicador volumen", "Cambio precio", "Volumen actual"],
            rows,
        )
    )


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Dashboard de listados recientes de Gate.io")
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Ventana de días para considerar un token como recién listado.",
    )
    parser.add_argument(
        "--volume-multiplier",
        type=float,
        default=2.0,
        help="Multiplicador mínimo de volumen para activar una alerta.",
    )
    parser.add_argument(
        "--price-change",
        type=float,
        default=2.0,
        help="Incremento mínimo de precio (en %%) acompañado al volumen para alertas.",
    )
    parser.add_argument(
        "--interval",
        default="1h",
        help="Intervalo de velas para evaluar volumen y precio.",
    )
    parser.add_argument(
        "--base-url",
        default="https://api.gateio.ws/api/v4",
        help="URL base de la API pública de Gate.io.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Tiempo máximo de espera por petición HTTP.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    client = GateApiClient(base_url=args.base_url, timeout=args.timeout)

    try:
        currency_pairs = client.get_currency_pairs()
    except GateApiError as exc:
        print(f"Error al obtener la lista de pares: {exc}")
        return 1

    listings = identify_recent_listings(currency_pairs, days=args.days)
    _print_panel_a(listings, days=args.days)

    stats = gather_token_stats(client, listings)
    _print_panel_b(stats)

    alerts = detect_volume_alerts(
        client,
        listings,
        interval=args.interval,
        minimum_volume_ratio=args.volume_multiplier,
        minimum_price_change=args.price_change,
    )
    _print_panel_c(alerts, interval=args.interval)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
