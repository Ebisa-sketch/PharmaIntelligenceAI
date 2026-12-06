"""Compiles empirical ML & optimization stress-test outputs from research/results/ into a unified report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


def _read_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def build_executive_research_report(
    results_dir: Path | None = None,
    output_path: Path | None = None,
) -> str:
    research_dir = Path(__file__).resolve().parent.parent
    res_dir = results_dir or (research_dir / "results")
    out_file = output_path or (research_dir / "reports" / "executive_research_report.md")

    eval_summary = _read_json(res_dir / "forecasting" / "evaluation_summary.json")
    expiry_bench = _read_json(res_dir / "expiry" / "expiry_scenarios_benchmark.json")
    stockout_bench = _read_json(res_dir / "stockout" / "shortage_scenarios_benchmark.json")
    transport_bench = _read_json(res_dir / "redistribution" / "transport_scenarios_benchmark.json")

    lines: List[str] = [
        "# PharmaIntelligence AI — Consolidated Research & Benchmark Report",
        "",
        "Generated directly from measured experiment artifacts under `research/results/`.",
        "",
        "## 1. Empirical ML Evaluation (`forecasting/evaluation_summary.json`)",
        "",
    ]

    if "forecasting" in eval_summary:
        fc = eval_summary["forecasting"]
        fm = fc.get("metrics", {})
        lines.extend([
            f"- **7-Day ATC Demand Forecaster** (`holdout_samples={fc.get('holdout_samples')}`): "
            f"`RMSE={fm.get('rmse')}`, `MAE={fm.get('mae')}`, `WAPE={fm.get('wape')}`, `R²={fm.get('r2_score')}` (`{fc.get('status')}`).",
        ])

    if "stockout_classifier" in eval_summary:
        sc = eval_summary["stockout_classifier"]
        sm = sc.get("metrics", {})
        lines.extend([
            f"- **Stockout Risk Classifier** (`holdout_samples={sc.get('holdout_samples')}`): "
            f"`Precision={sm.get('precision')}`, `Recall={sm.get('recall')}`, `F1={sm.get('f1_score')}`, "
            f"`ROC-AUC={sm.get('roc_auc')}`, `Brier={sm.get('brier_score')}` (`{sc.get('status')}`).",
        ])

    lines.extend([
        "",
        "## 2. Optimization Stress Benchmarks",
        "",
        "| Stress Scenario | Metric | Heuristic Baseline | Optimized MILP | Improvement (%) |",
        "|---|---|---:|---:|---:|",
    ])

    for label, payload in (
        ("Cold-Chain Excursion (Expiry)", expiry_bench),
        ("Epidemic Demand Surge (Stockout)", stockout_bench),
        ("Corridor Shutdown (Redistribution)", transport_bench),
    ):
        for row in payload.get("comparison", []):
            lines.append(
                f"| {label} | `{row['Metric']}` | {row['Heuristic_Baseline']} | {row['Optimized_MILP']} | {row['Improvement_Pct']}% |"
            )

    lines.append("")
    markdown = "\n".join(lines)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(markdown, encoding="utf-8")
    return markdown


if __name__ == "__main__":
    report = build_executive_research_report()
    print(f"[✓] Generated research/reports/executive_research_report.md ({len(report)} chars)")
