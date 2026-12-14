"""
Write the `[script]` cells of scan_canvas.ipynb to scan_canvas.py.

The notebook is the source of truth: edit it, then run

    python export_script.py

Cells tagged `script` (first line `# [script]`) are copied in order; `[sandbox]` cells are skipped.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
NOTEBOOK = HERE / "scan_canvas.ipynb"
SCRIPT = HERE / "scan_canvas.py"

HEADER = '''"""
Braze Canvas cost scan.

Lists every Canvas, sums the messages each one sent per channel in the period
(GET /canvas/data_summary, in windows shorter than 14 days) and estimates the cost.

Usage:
    python scan_canvas.py --start 2026-11-01 --end 2026-11-30

Credentials come from .env or the environment (BRAZE_API_KEY, BRAZE_REST_ENDPOINT).

GENERATED from scan_canvas.ipynb by export_script.py: do not edit by hand.
"""

'''

FOOTER = '''

if __name__ == "__main__":
    cli()
'''


def script_cells(notebook: Path) -> list[str]:
    nb = json.loads(notebook.read_text(encoding="utf-8"))
    sources: list[str] = []
    for cell in nb["cells"]:
        if cell["cell_type"] != "code" or "script" not in cell.get("metadata", {}).get("tags", []):
            continue
        lines = "".join(cell["source"]).splitlines()
        if lines and lines[0].strip() == "# [script]":
            lines = lines[1:]
        sources.append("\n".join(lines).strip("\n"))
    return sources


def main() -> None:
    cells = script_cells(NOTEBOOK)
    if not cells:
        sys.exit(f"No [script] cells found in {NOTEBOOK.name}")
    SCRIPT.write_text(HEADER + "\n\n\n".join(cells) + "\n" + FOOTER, encoding="utf-8", newline="\n")
    print(f"{SCRIPT.name}: {len(cells)} cells written")


if __name__ == "__main__":
    main()
