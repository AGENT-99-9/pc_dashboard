"""
DiskInsight AI - Logger

Centralized logging configuration for the entire application.
Logs to both console and a rotating file.
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from datetime import datetime


def setup_logger(name: str = "diskinsight", log_dir: str = None) -> logging.Logger:
    """
    Configure and return the application logger.
    
    Args:
        name: Logger name
        log_dir: Directory for log files. Defaults to app data directory.
    
    Returns:
        Configured logger instance
    """
    logger = logging.getLogger(name)

    if logger.handlers:
        return logger

    logger.setLevel(logging.DEBUG)

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_format = logging.Formatter(
        '%(asctime)s │ %(levelname)-7s │ %(name)s │ %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_format)
    logger.addHandler(console_handler)

    # File handler
    if log_dir is None:
        log_dir = os.path.join(os.path.expanduser("~"), ".diskinsight", "logs")
    os.makedirs(log_dir, exist_ok=True)

    log_file = os.path.join(log_dir, f"diskinsight_{datetime.now().strftime('%Y%m%d')}.log")
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,  # 5 MB
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    file_format = logging.Formatter(
        '%(asctime)s │ %(levelname)-7s │ %(name)s.%(funcName)s:%(lineno)d │ %(message)s'
    )
    file_handler.setFormatter(file_format)
    logger.addHandler(file_handler)

    return logger


# Singleton application logger
log = setup_logger()
