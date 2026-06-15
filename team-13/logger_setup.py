"""
MoexTrade AI — Logger Setup
Structured logging: file + console output.
"""

import logging
import os
from datetime import datetime

import config


def _file_logging_enabled() -> bool:
    """Skip file handler during pytest so tests do not pollute logs/moextrade.log."""
    flag = os.environ.get("MOEXTRADE_DISABLE_FILE_LOG", "").strip().lower()
    return flag not in ("1", "true", "yes")


def setup_logger(name: str = "moextrade") -> logging.Logger:
    """Configure and return a logger with file and console handlers."""
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)

    # Prevent duplicate handlers on re-import
    if logger.handlers:
        return logger

    # Console handler — INFO and above
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_fmt = logging.Formatter(
        "%(asctime)s │ %(levelname)-7s │ %(message)s",
        datefmt="%H:%M:%S",
    )
    console_handler.setFormatter(console_fmt)
    logger.addHandler(console_handler)

    if _file_logging_enabled():
        os.makedirs(config.LOG_DIR, exist_ok=True)
        file_handler = logging.FileHandler(config.LOG_FILE, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_fmt = logging.Formatter(
            "%(asctime)s │ %(levelname)-7s │ %(name)s │ %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(file_fmt)
        logger.addHandler(file_handler)

    return logger


# Singleton logger instance
log = setup_logger()
