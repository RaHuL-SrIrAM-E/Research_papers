# Agent Research Lab

Reproducing research papers, validating their findings, then investigating what they leave open.

## Lifecycle

Each paper moves through: **analysis → faithful reproduction → validation → investigation → extensions → report**.
See [docs/research-methodology.md](docs/research-methodology.md).

**The core rule:** a modified implementation is never presented as a reproduction.

## Layout

| Path | Contents |
| --- | --- |
| `papers/` | One isolated directory per paper |
| `shared/` | Paper-agnostic infrastructure |
| `datasets/` | Dataset documentation; the data itself is not committed |
| `scripts/` | Repository tooling |
| `docs/` | Methodology |
| `tests/` | Tests for `shared/` and `scripts/` |

## Setup

Requires Python 3.11 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Common tasks

```bash
python scripts/new_paper.py my-paper-slug --title "Paper title"
python scripts/check_separation.py
pytest
ruff check .
```

## License

MIT, for the code in this repository. Papers and datasets keep their own licenses.
