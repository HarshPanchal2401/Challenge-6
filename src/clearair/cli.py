"""Developer entry points, exposed as `uv run clearair-dev` and `uv run clearair-css`."""

import os
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
CSS_INPUT = PACKAGE_DIR / "static" / "css" / "input.css"
CSS_OUTPUT = PACKAGE_DIR / "static" / "css" / "app.css"

# Pin the Tailwind binary so builds are reproducible (override with TAILWINDCSS_VERSION).
TAILWIND_VERSION = os.environ.get("TAILWINDCSS_VERSION", "v4.3.5")


def dev() -> None:
    """Run the development server with auto-reload."""
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(
        "clearair.main:app",
        host="127.0.0.1",
        port=port,
        reload=True,
        reload_dirs=[str(PACKAGE_DIR)],
        reload_includes=["*.py", "*.html", "*.json"],
    )


def build_css() -> None:
    """Compile Tailwind CSS with the standalone binary (no Node.js needed).

    Extra CLI arguments are passed through, e.g. `uv run clearair-css --watch`.
    """
    try:
        import pytailwindcss
    except ImportError:  # pragma: no cover - dev dependency
        sys.exit("pytailwindcss is a dev dependency: run `uv sync` first.")

    extra = sys.argv[1:]
    args = ["-i", str(CSS_INPUT), "-o", str(CSS_OUTPUT)]
    if "--watch" not in extra:
        args.append("--minify")
    pytailwindcss.run(
        [*args, *extra], live_output=True, auto_install=True, version=TAILWIND_VERSION
    )
