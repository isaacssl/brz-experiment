"""
Braze Canvas cost scan.

Lists every Canvas, sums the messages each one sent per channel in the period
(GET /canvas/data_summary, in windows shorter than 14 days) and estimates the cost.

Usage:
    python scan_canvas.py --start 2026-11-01 --end 2026-11-30

Credentials come from .env or the environment (BRAZE_API_KEY, BRAZE_REST_ENDPOINT).

GENERATED from scan_canvas.ipynb by export_script.py: do not edit by hand.
"""

from __future__ import annotations

import truststore

truststore.inject_into_ssl()

import csv  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402
from collections import defaultdict  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402
from getpass import getpass  # noqa: E402
from typing import Any, Callable  # noqa: E402

import requests  # noqa: E402
from dotenv import find_dotenv, load_dotenv  # noqa: E402


DEFAULT_REST_ENDPOINT: str = "https://rest.iad-01.braze.com"

DEFAULT_COST: float = 1.0
COST_PER_CHANNEL: dict[str, float] = {
    # "sms": 3.0,
    # "email": 1.0,
}

MAX_WINDOW_DAYS: int = 13  # must stay below 14
PAGE_SIZE: int = 100


@dataclass
class Canvas:
    id: str
    name: str


@dataclass
class CanvasResult:
    canvas: Canvas
    messages_per_channel: dict[str, int] = field(default_factory=dict)
    cost: float = 0.0

    @property
    def total_messages(self) -> int:
        return sum(self.messages_per_channel.values())


def load_credentials() -> tuple[str, str]:
    """Return (rest_endpoint, api_key) from the environment / .env, asking for the key if missing."""
    load_dotenv(find_dotenv(usecwd=True))
    endpoint = os.environ.get("BRAZE_REST_ENDPOINT", DEFAULT_REST_ENDPOINT)
    api_key = os.environ.get("BRAZE_API_KEY") or getpass("Braze API key: ")
    return endpoint, api_key


class BrazeClient:
    def __init__(self, endpoint: str, api_key: str, max_attempts: int = 5) -> None:
        self.base_url = endpoint.rstrip("/")
        self.max_attempts = max_attempts
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {api_key}"})

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        for attempt in range(self.max_attempts):
            resp = self.session.get(url, params=params, timeout=30)
            if resp.status_code == 429:
                wait = 2 ** attempt
                print(f"  rate limited (429), waiting {wait}s...")
                time.sleep(wait)
                continue
            if not resp.ok:
                print(f"ERROR {resp.status_code} on {resp.url}")
                print(resp.text[:2000])
                resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
        raise RuntimeError(f"Gave up after {self.max_attempts} attempts: {path}")


def list_canvases(client: BrazeClient, include_archived: bool = False) -> list[Canvas]:
    canvases: list[Canvas] = []
    page = 0
    while True:
        data = client.get("/canvas/list", {"page": page, "include_archived": str(include_archived).lower()})
        batch = data.get("canvases", [])
        canvases.extend(Canvas(id=c["id"], name=c["name"]) for c in batch)
        if len(batch) < PAGE_SIZE:
            return canvases
        page += 1


def split_period(start: datetime, end: datetime, max_days: int = MAX_WINDOW_DAYS) -> list[tuple[datetime, datetime]]:
    """Split [start, end] into consecutive windows of at most `max_days` days (no overlap)."""
    windows: list[tuple[datetime, datetime]] = []
    cursor = start
    while cursor <= end:
        window_end = min(cursor + timedelta(days=max_days) - timedelta(seconds=1), end)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(seconds=1)
    return windows


def canvas_summary(client: BrazeClient, canvas_id: str, start: datetime, end: datetime) -> dict[str, Any]:
    return client.get(
        "/canvas/data_summary",
        {
            "canvas_id": canvas_id,
            "starting_at": start.isoformat(),
            "ending_at": end.isoformat(),
            "include_step_breakdown": "true",
        },
    )


def count_messages(summary: dict[str, Any]) -> dict[str, int]:
    per_channel: dict[str, int] = defaultdict(int)
    steps: dict[str, Any] = summary.get("data", {}).get("step_stats", {}) or {}
    for step in steps.values():
        for channel, stats_list in (step.get("messages") or {}).items():
            for stats in stats_list:
                qty = stats.get("sent", stats.get("impressions", 0)) or 0
                per_channel[channel] += int(qty)
    return dict(per_channel)


def count_messages_for_period(
    client: BrazeClient, canvas_id: str, windows: list[tuple[datetime, datetime]]
) -> dict[str, int]:
    total: dict[str, int] = defaultdict(int)
    for ws, we in windows:
        for channel, qty in count_messages(canvas_summary(client, canvas_id, ws, we)).items():
            total[channel] += qty
    return dict(total)


def compute_cost(
    per_channel: dict[str, int],
    cost_per_channel: dict[str, float] = COST_PER_CHANNEL,
    default_cost: float = DEFAULT_COST,
) -> float:
    return sum(qty * cost_per_channel.get(channel, default_cost) for channel, qty in per_channel.items())


def scan_canvases(
    client: BrazeClient, canvases: list[Canvas], windows: list[tuple[datetime, datetime]],
    on_progress: Callable[[int, int, Canvas], None] | None = None,
) -> tuple[list[CanvasResult], list[tuple[Canvas, str]]]:
    """Return (results sorted by cost, highest first; errors)."""
    results: list[CanvasResult] = []
    errors: list[tuple[Canvas, str]] = []
    for i, canvas in enumerate(canvases, start=1):
        if on_progress:
            on_progress(i, len(canvases), canvas)
        prefix = f"[{i}/{len(canvases)}] {canvas.name}"
        try:
            per_channel = count_messages_for_period(client, canvas.id, windows)
        except Exception as e:  # noqa: BLE001 - keep going with the next one
            errors.append((canvas, repr(e)))
            print(f"{prefix}: ERROR {e}")
            continue
        r = CanvasResult(canvas=canvas, messages_per_channel=per_channel, cost=compute_cost(per_channel))
        results.append(r)
        print(f"{prefix}: {r.total_messages} msgs, cost {r.cost:,.2f}")
    results.sort(key=lambda r: r.cost, reverse=True)
    return results, errors


def print_report(
    results: list[CanvasResult], errors: list[tuple[Canvas, str]], start: datetime, end: datetime, top: int = 10
) -> None:
    print(f"Period: {start.date()} to {end.date()}")
    print(f"Canvases analyzed: {len(results)}")
    print(f"Total messages: {sum(r.total_messages for r in results):,}")
    print(f"Estimated total cost: {sum(r.cost for r in results):,.2f}\n")

    print(f"Top {top} by cost:")
    for r in results[:top]:
        print(f"  {r.cost:>12,.2f}  {r.total_messages:>10,}  {r.canvas.name}")

    if errors:
        print("\nCanvases with errors:")
        for c, e in errors:
            print(f"  {c.name}: {e}")


def write_csv(results: list[CanvasResult], path: str) -> str:
    """Write one row per Canvas and return the absolute path."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["canvas_id", "canvas_name", "total_messages", "per_channel", "cost"])
        for r in results:
            per_channel = "; ".join(f"{c}={q}" for c, q in sorted(r.messages_per_channel.items()))
            w.writerow([r.canvas.id, r.canvas.name, r.total_messages, per_channel, f"{r.cost:.2f}"])
    return os.path.abspath(path)


def main(start: datetime, end: datetime, csv_path: str = "canvas_costs.csv") -> None:
    endpoint, api_key = load_credentials()
    client = BrazeClient(endpoint, api_key)

    print("Listing canvases...")
    canvases = list_canvases(client)
    windows = split_period(start, end)
    print(f"{len(canvases)} canvases, {len(windows)} windows\n")

    results, errors = scan_canvases(client, canvases, windows)

    print("\n" + "=" * 60)
    print_report(results, errors, start, end)
    print("\nCSV saved to:", write_csv(results, csv_path))


def parse_day(value: str) -> datetime:
    """YYYY-MM-DD -> midnight UTC."""
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def cli(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Estimate Braze Canvas message cost for a period.")
    parser.add_argument("--start", required=True, help="First day, YYYY-MM-DD (UTC)")
    parser.add_argument("--end", required=True, help="Last day, YYYY-MM-DD (UTC, inclusive)")
    parser.add_argument("--csv", default="canvas_costs.csv", help="Output CSV file")
    args = parser.parse_args(argv)

    start = parse_day(args.start)
    end = parse_day(args.end).replace(hour=23, minute=59, second=59)
    main(start, end, args.csv)


if __name__ == "__main__":
    cli()
