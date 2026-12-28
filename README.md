# Research Papers

Reproducing research papers, validating their findings, then investigating what they leave open.

## Lifecycle

Each paper moves through: **analysis → faithful reproduction → validation → investigation → extensions → report**.
- [Research methodology](docs/research-methodology.md): the stages and when each is done
- [Reproduction guidelines](docs/reproduction-guidelines.md): staying faithful to a paper
- [Experiment standards](docs/experiment-standards.md): run records and reporting

**The core rule:** a modified implementation is never presented as a reproduction.

## Layout

| Path | Contents |
| --- | --- |
| `papers/` | One isolated directory per paper |
| `shared/` | Paper-agnostic infrastructure |
| `datasets/` | Dataset documentation; the data itself is not committed |
| `scripts/` | Repository tooling |
| `docs/` | Methodology and standards |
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

[Apache License 2.0](LICENSE), for this repository's own work; see [NOTICE](NOTICE).
Papers, datasets and third-party code keep their own licenses.
