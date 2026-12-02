"""Memungkinkan `uv run python -m scraper ...`."""

import sys

from scraper.main import main

sys.exit(main())
