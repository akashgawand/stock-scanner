"""Write the OpenAPI document to a file.

The generated schema is the API contract the frontend is typed against, so CI
exports it and diffs it: a pull request that renames a field or drops a route
shows up as a change to this file instead of as a broken page three weeks later.

Usage::

    python tools/export_openapi.py openapi.json
    python tools/export_openapi.py openapi.json --indent 2

Exits non-zero (without writing) if the document cannot be generated.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent.parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))


def build_document() -> dict[str, object]:
    """Return the OpenAPI document for the application."""
    from app.main import app  # imported late so sys.path is already patched

    return app.openapi()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export the scanner's OpenAPI schema.")
    parser.add_argument("output", type=Path, help="File to write the JSON document to.")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation (default: 2).")
    args = parser.parse_args(argv)

    document = build_document()
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(document, indent=args.indent, sort_keys=True) + "\n", encoding="utf-8"
    )
    paths = len(document.get("paths", {}) or {})  # type: ignore[union-attr]
    print(f"Wrote {output} ({paths} paths)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
