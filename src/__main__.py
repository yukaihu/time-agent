"""Entry point for ``python -m life_agent``."""

import sys
from pathlib import Path

# Ensure the project root (parent of src/) is on sys.path.
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from app import app  # noqa: E402


def main() -> None:
    """Run the FastAPI server via uvicorn."""
    import uvicorn
    from config import get_settings

    settings = get_settings()
    uvicorn.run(
        "app:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    main()
