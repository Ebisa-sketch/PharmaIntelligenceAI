"""Structured JSON and Markdown evaluation report generator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional


def generate_evaluation_report(
    metrics_payload: Dict[str, Any],
    json_path: Optional[Path] = None,
    markdown_path: Optional[Path] = None,
) -> str:
    """Formats evaluation metrics into a markdown summary and optionally writes JSON & MD files."""
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(metrics_payload, indent=2), encoding="utf-8")

    lines = ["# PharmaIntelligence AI - Model Evaluation Report", ""]
    for section, content in metrics_payload.items():
        lines.append(f"## {section.replace('_', ' ').title()}")
        if isinstance(content, dict):
            for k, v in content.items():
                lines.append(f"- **{k}**: `{v}`")
        else:
            lines.append(f"- `{content}`")
        lines.append("")

    markdown = "\n".join(lines)
    if markdown_path:
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(markdown, encoding="utf-8")
    return markdown
