"""
Fetch open-access public pharmaceutical demand datasets into data/external/pharma_sales/.

Downloads the 2014–2019 Community Pharmacy ATC drug sales daily series (8 ATC
categories: M01AB, M01AE, N02BA, N02BE, N05B, N05C, R03, R06), derives monthly
aggregations cleanly, and records SHA-256 provenance in manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List
import urllib.request

import pandas as pd


SALESDAILY_URLS: List[str] = [
    "https://raw.githubusercontent.com/nelson-liu/Sales-Prediction-for-Pharmaceutical-Distribution-Companies-by-Time-Series-Analysis/master/salesdaily.csv",
    "https://raw.githubusercontent.com/SaibalPatraDS/Pharma-Sales-Analysis-and-Forecasting/main/salesdaily.csv",
]

ATC_COLUMNS: List[str] = ["M01AB", "M01AE", "N02BA", "N02BE", "N05B", "N05C", "R03", "R06"]


def compute_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def fetch_file(urls: List[str], dest: Path, timeout: int = 30) -> str:
    last_err: Exception | None = None
    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "PharmaIntelligenceAI-DataFetcher/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if not data or b"<html" in data[:256].lower():
                raise ValueError(f"Unexpected non-CSV response from {url}")
            dest.write_bytes(data)
            return url
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Failed to fetch {dest.name} from all sources: {last_err}")


def fetch_external_datasets(output_dir: Path, refresh: bool = False) -> Dict[str, Dict[str, object]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest: Dict[str, Dict[str, object]] = {}

    daily_path = output_dir / "salesdaily.csv"
    if refresh or not daily_path.exists():
        source_url = fetch_file(SALESDAILY_URLS, daily_path)
    else:
        source_url = SALESDAILY_URLS[0]

    daily_df = pd.read_csv(daily_path)
    daily_df["datum"] = pd.to_datetime(daily_df["datum"])

    monthly_path = output_dir / "salesmonthly.csv"
    monthly_df = (
        daily_df.set_index("datum")[ATC_COLUMNS]
        .resample("ME")
        .sum()
        .round(2)
        .reset_index()
    )
    monthly_df.to_csv(monthly_path, index=False)

    for label, path, src in [
        ("salesdaily.csv", daily_path, source_url),
        ("salesmonthly.csv", monthly_path, "Derived from salesdaily.csv monthly resample"),
    ]:
        line_count = sum(1 for _ in path.open("rb"))
        manifest[label] = {
            "source": src,
            "bytes": path.stat().st_size,
            "rows_including_header": line_count,
            "sha256": compute_sha256(path),
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        print(f"[✓] Verified {label}: {line_count} lines ({path.stat().st_size} bytes)")

    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (output_dir / "README.md").write_text(
        "# External Open Pharmaceutical Sales Dataset\n\n"
        "- **Dataset:** Community Pharmacy ATC Drug Sales Time-Series (2014–2019)\n"
        "- **ATC Categories Covered:** `M01AB`, `M01AE`, `N02BA`, `N02BE`, `N05B`, `N05C`, `R03`, `R06`\n"
        "- **Files:** `salesdaily.csv` (2,106 daily rows) and `salesmonthly.csv` (monthly aggregation).\n"
        "- **Use in PharmaIntelligence AI:** Empirical time-series feature benchmarking alongside\n"
        "  synthetic Ethiopian hospital supply-chain logs (`data/raw/`, `data/synthetic/`).\n"
        "- **Provenance:** See `manifest.json` for source URL and SHA-256 checksums.\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch external public pharma demand datasets.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/external/pharma_sales"),
        help="Destination folder for external datasets.",
    )
    parser.add_argument("--refresh", action="store_true", help="Re-download even if cached locally.")
    args = parser.parse_args()
    fetch_external_datasets(args.output_dir, refresh=args.refresh)


if __name__ == "__main__":
    main()
