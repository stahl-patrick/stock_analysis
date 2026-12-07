# Stock Analysis

Local SEC filing analysis and financial research using EdgarTools. See
[docs/architecture.md](docs/architecture.md) for the current pipelines and
[docs/](docs/README.md) for data models, strategy notes, and planned work.

## Development setup

Use Python 3.11 or newer with `venv` and `pip` available. From this repository's root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`. Select the
`.venv` Python interpreter as the notebook kernel in VS Code. The `dev` extra includes
pytest and ipykernel; runtime and development dependencies are declared in
[pyproject.toml](pyproject.toml). EdgarTools is pinned to 6.5.0; the cache-behavior notes
in [.github/copilot-instructions.md](.github/copilot-instructions.md) were rechecked for it.
Upgrades can change extracted values (synonym groups, quarterization), so compare `basics`
before and after bumping the pin. Other dependencies are not locked, so installations
at different times may resolve different versions. The sibling EdgarTools source checkout
is a reference, not the package installed by the command above.

For tests that do not require live SEC access or an existing Edgar data cache:

```bash
.venv/bin/python -m pytest --ignore=tests/test_extraction_integration.py --ignore=tests/test_bulk_company_basics.py
```

The excluded tests and notebooks can access the network, require existing local data, or
write datasets. Read [tests/README.md](tests/README.md) and the notebook before running
them. SEC requests require a valid identity and compliance with SEC access policies.

For unattended refreshes, see [docs/homelab-schedule.md](docs/homelab-schedule.md); the
[Dockerfile](Dockerfile) and [container/README.md](container/README.md) package the same
scripts for the home-lab Docker host.

The read-only Streamlit dashboard needs the `app` extra
(`.venv/bin/python -m pip install -e ".[dev,app]"`) and runs with
`.venv/bin/streamlit run app/Home.py`; see [docs/dashboard.md](docs/dashboard.md).
