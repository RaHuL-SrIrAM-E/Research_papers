"""Create a paper directory from papers/_template."""

import argparse
import re
import shutil
from pathlib import Path

PAPERS = Path(__file__).resolve().parents[1] / "papers"


def new_paper(slug: str, title: str, papers: Path = PAPERS) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise ValueError(f"slug must be lowercase words joined by hyphens, got {slug!r}")
    target = papers / slug
    shutil.copytree(papers / "_template", target)  # raises if the paper exists
    readme = target / "README.md"
    readme.write_text(readme.read_text().replace("{{TITLE}}", title))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("--title", required=True)
    args = parser.parse_args()
    print(new_paper(args.slug, args.title))
