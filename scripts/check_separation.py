"""Fail if any reproduction code imports from extensions.

Catches import statements only, not dynamic imports or copied code.
"""

import ast
import sys
from pathlib import Path

PAPERS = Path(__file__).resolve().parents[1] / "papers"


def _imports_extensions(node: ast.AST) -> bool:
    """True for `extensions...` or a relative path through it, not e.g. `markdown.extensions`."""
    if isinstance(node, ast.Import):
        return any(a.name.split(".")[0] == "extensions" for a in node.names)
    if not isinstance(node, ast.ImportFrom):
        return False
    module = node.module.split(".") if node.module else []
    if node.level == 0:
        return module[:1] == ["extensions"]
    return "extensions" in module or any(a.name == "extensions" for a in node.names)


def violations(papers: Path = PAPERS) -> list[str]:
    found = []
    for file in sorted(papers.glob("*/reproduction/**/*.py")):
        for node in ast.walk(ast.parse(file.read_text(), filename=str(file))):
            if _imports_extensions(node):
                found.append(f"{file}:{node.lineno}: reproduction imports from extensions")
    return found


if __name__ == "__main__":
    problems = violations()
    print("\n".join(problems) or "Reproduction code imports nothing from extensions.")
    sys.exit(1 if problems else 0)
