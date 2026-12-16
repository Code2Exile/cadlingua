# Contributing

Thanks for taking the time. Bug reports, sample drawings that break the engine and small focused
pull requests are the most useful contributions.

## Before you open a pull request

1. Run the offline suite. It needs no DeepL key and no network:

   ```bash
   pip install -r requirements-dev.txt     # once: the runtime requirements plus pytest
   python run_tests.py                     # every test file must pass: "N/N test files passed"
   ```

2. Add a test next to the code you change (`engine/tests/`, `backend/tests/`, `trust/tests/`).
   Write plain `test_*` functions that `assert`; pytest collects them (`python -m pytest path/to/test_file.py`
   runs one file) and `run_tests.py` runs pytest plus the whole-run checks.
   Continuous integration (`.github/workflows/ci.yml`) runs that suite on Python 3.12 and 3.13, `scrub_check.py` and gitleaks on every pull request.
3. Keep one change per pull request and explain what it fixes and how you checked it.

## Drawings

Never attach real customer drawings to an issue or a pull request. Reproduce the problem with a
synthetic DXF (see `engine/make_demo_corpus.py`) or one of the files in `public_corpus/`.

## Company-specific vocabulary

Brand names, drawing-code formats and sector words belong in a domain pack
(`engine/domains/private_<name>.json`, ignored by git), not in the engine.

## License

By contributing you agree that your contribution is licensed under the Apache License 2.0.
