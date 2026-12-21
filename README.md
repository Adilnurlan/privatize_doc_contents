# privacy-engine

Local-first engine that detects and removes personal and confidential information
from documents before they are shared with external AI services.

All processing runs on the local machine. No document content, detection result
or mapping is sent over the network.

Status: Phase 1 (text engine) in progress. See `CLAUDE.md` for requirements and
`docs/architecture/` for design decisions.

## Development

```bash
uv sync                      # create .venv with pinned dependencies
uv run pytest                # tests run with networking disabled
uv run ruff check . && uv run mypy
```
