"""Fail if any reproduction code imports from extensions.

Catches import statements only, not dynamic imports or copied code.
"""

import ast
import sys
from pathlib import Path

PAPERS = Path(__file__).resolve().parents[1] / "papers"


def violations(papers: Path = PAPERS) -> list[str]:
    found = []
    for file in sorted(papers.glob("*/reproduction/**/*.py")):
        for node in ast.walk(ast.parse(file.read_text(), filename=str(file))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or "", *(a.name for a in node.names)]
            else:
                continue
            if any("extensions" in name.split(".") for name in names):
                found.append(f"{file}:{node.lineno}: reproduction imports from extensions")
    return found


if __name__ == "__main__":
    problems = violations()
    print("\n".join(problems) or "Reproduction code imports nothing from extensions.")
    sys.exit(1 if problems else 0)
