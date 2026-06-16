from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests


API_BASE_URL = "https://api.frankfurter.dev/v2"
PROVIDER = "ECB"
BASE_CURRENCY = "EUR"
TARGET_CURRENCIES = {
	"USD": "US Dollar",
	"AUD": "Australian Dollar",
	"GBP": "British Pound",
}
REQUEST_TIMEOUT_SECONDS = 30
PROJECT_ROOT = Path(os.environ.get("PWD", Path(__file__).parent.parent))
OUTPUT_ROOT = PROJECT_ROOT / "data" / "exchange_rates" / "frankfurter_ecb"


def fetch_json(endpoint: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
	response = requests.get(
		f"{API_BASE_URL}{endpoint}",
		params=params,
		timeout=REQUEST_TIMEOUT_SECONDS,
	)
	response.raise_for_status()
	return response.json()


def ensure_directory(path: Path) -> None:
	path.mkdir(parents=True, exist_ok=True)


def write_json(path: Path, payload: dict[str, Any] | list[dict[str, Any]]) -> None:
	ensure_directory(path.parent)
	path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def fetch_sample_rates(last_n_days: int = 7) -> dict[str, list[dict[str, Any]]]:
	end_date = date.today()
	start_date = end_date - timedelta(days=last_n_days - 1)
	sample_rates: dict[str, list[dict[str, Any]]] = {}

	for currency_code in TARGET_CURRENCIES:
		sample_rates[currency_code] = fetch_json(
			"/rates",
			params={
				"from": start_date.isoformat(),
				"to": end_date.isoformat(),
				"base": BASE_CURRENCY,
				"quotes": currency_code,
				"providers": PROVIDER,
			},
		)

	return sample_rates


def fetch_historical_rates(start_date: str = "2020-01-01") -> dict[str, list[dict[str, Any]]]:
	end_date = date.today().isoformat()
	historical_rates: dict[str, list[dict[str, Any]]] = {}

	for currency_code in TARGET_CURRENCIES:
		historical_rates[currency_code] = fetch_json(
			"/rates",
			params={
				"from": start_date,
				"to": end_date,
				"base": BASE_CURRENCY,
				"quotes": currency_code,
				"providers": PROVIDER,
			},
		)

	return historical_rates


def fetch_currency_catalog() -> list[dict[str, Any]]:
	return fetch_json("/currencies", params={"providers": PROVIDER})


def save_rates_dataset(output_dir: Path, all_rates: dict[str, list[dict[str, Any]]]) -> None:
	for currency_code in TARGET_CURRENCIES:
		write_json(output_dir / f"{currency_code.lower()}.json", all_rates[currency_code])


def save_currency_catalog(currencies: list[dict[str, Any]]) -> None:
	write_json(OUTPUT_ROOT / "currencies" / "currencies.json", currencies)


def main() -> None:
	sample_rates = fetch_sample_rates(last_n_days=7)
	historical_rates = fetch_historical_rates(start_date="2020-01-01")
	currency_catalog = fetch_currency_catalog()

	save_rates_dataset(OUTPUT_ROOT / "sample", sample_rates)
	save_rates_dataset(OUTPUT_ROOT / "historical", historical_rates)
	save_currency_catalog(currency_catalog)

	print(f"Saved ECB exchange-rate files under: {OUTPUT_ROOT}")


if __name__ == "__main__":
	main()
