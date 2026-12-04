"""Lightweight standard-library PDF-1.4 document generator for executive reports (FR-11.1)."""

from __future__ import annotations

from typing import List


def _pdf_escape(text: str) -> str:
    ascii_text = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_executive_pdf(title: str, lines: List[str]) -> bytes:
    """Renders a valid single- or multi-page PDF-1.4 document using Helvetica."""
    max_lines_per_page = 46
    all_lines = [title, "=" * min(72, max(24, len(title))), ""] + lines
    pages_lines: List[List[str]] = [
        all_lines[i : i + max_lines_per_page]
        for i in range(0, max(1, len(all_lines)), max_lines_per_page)
    ]

    objects: List[bytes] = []
    # Object 1: Catalog, Object 2: Pages (placeholder, updated once page IDs known)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(b"")  # placeholder for /Pages
    # Object 3: Helvetica Font
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )

    page_obj_ids: List[int] = []
    next_id = 4

    for page_idx, chunk in enumerate(pages_lines):
        content_ops = ["BT", "/F1 11 Tf", "50 760 Td", "14 TL"]
        for line_idx, raw_line in enumerate(chunk):
            escaped = _pdf_escape(str(raw_line)[:105])
            if page_idx == 0 and line_idx == 0:
                content_ops.append(f"/F1 14 Tf ({escaped}) Tj /F1 10 Tf T*")
            else:
                content_ops.append(f"({escaped}) Tj T*")
        content_ops.append("ET")
        stream_bytes = "\n".join(content_ops).encode("latin-1")

        content_id = next_id
        page_id = next_id + 1
        next_id += 2
        page_obj_ids.append(page_id)

        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )
        objects.append(
            (
                f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R "
                f"/MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                f"/Contents {content_id} 0 R >>\nendobj\n"
            ).encode("latin-1")
        )

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[1] = f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>\nendobj\n".encode(
        "latin-1"
    )

    buffer = bytearray(b"%PDF-1.4\n")
    offsets: List[int] = [0]
    for obj in objects:
        offsets.append(len(buffer))
        buffer.extend(obj)

    xref_pos = len(buffer)
    buffer.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buffer.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buffer.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    buffer.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(buffer)
