#!/usr/bin/env python3
#
# app/utils/log.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import asyncio
import logging

from gillbates_logging import DroppingQueueHandler

from app.utils.common import LINE_LOG, LOG_SOURCE, do_error_exit

# Log levels accepted by setup_logging() and the --log-level option.
valid_log_levels = ["DEBUG", "INFO", "WARNING", "ERROR"]


def _speedtest_log_filter(record):
    if record.levelno == logging.INFO and record.msg == "SPEEDTEST cmd=%s":
        record.levelno = logging.DEBUG
        record.levelname = logging.getLevelName(logging.DEBUG)
        return get_logger().isEnabledFor(logging.DEBUG)
    return True


def get_logger():
    """
    Return the shared project logger, for use in every module

    Returns
    -------
    logging.Logger
    """

    return logging.getLogger(LOG_SOURCE)


def setup_logging(log_level=None, log_queue=None):
    """
    Set up logging for the whole program and return the project logger

    Parameters
    ----------
    log_level: str
        valid log level to set logging to
    log_queue: asyncio.Queue
        queue object to write logs to which should be sent to the database
        (InfluxDB or QuestDB)

    Returns
    -------
    logging.Logger
        the configured project logger
    """

    if log_level is None or log_level == "":
        do_error_exit("log level undefined or empty. Check config please.")

    if log_level.upper() not in valid_log_levels:
        do_error_exit(f"Invalid log level: {log_level}")

    numeric_log_level = getattr(logging, log_level.upper(), None)

    # Console output is a root handler installed once by the package; the project logger propagates to it.
    LINE_LOG.setup(log_level)

    logger = get_logger()
    logger.handlers.clear()
    logger.setLevel(numeric_log_level)
    logger.propagate = True
    logging.getLogger("gillbates_speedtest.tester").addFilter(_speedtest_log_filter)

    if log_queue is not None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        queue_handler = DroppingQueueHandler(log_queue, loop)
        queue_handler.setLevel(logging.INFO)
        logger.addHandler(queue_handler)

    return logger
