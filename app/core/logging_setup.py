"""Log files for ATLAS. Everything goes to ``logs/``."""

import logging
from logging.handlers import RotatingFileHandler

from app.core.config import LOG_DIR


def setup_logging(verbose: bool = False) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()

    if any(getattr(h, "_atlas", False) for h in root.handlers):
        return

    handler = RotatingFileHandler(
        LOG_DIR / "atlas.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler._atlas = True
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    )
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    logging.getLogger("app").setLevel(logging.DEBUG if verbose else logging.INFO)

    # One line per HTTP request is noise at this level.
    for noisy in ("httpx2", "httpcore2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
