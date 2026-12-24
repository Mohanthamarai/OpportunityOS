# OpportunityOS API

FastAPI modular monolith backend managed with `uv` (Python 3.12).

```powershell
uv sync --python 3.12
uv run pytest
uv run ruff check src tests
uv run uvicorn opportunityos.main:app --reload --port 8000
```
