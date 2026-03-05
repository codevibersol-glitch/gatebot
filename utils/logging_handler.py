"""
gatebot/utils/logging_handler.py
Custom logging handler that routes records to the GUI queue (thread-safe).
"""

import logging
import queue


class GUILogHandler(logging.Handler):
    """
    Routes stdlib log records to the GUI queue.
    The main thread's _poll_gui_queue() then writes them to the log widget.
    Never blocks — drops silently if the queue is full.
    """

    def __init__(self, gui_queue: queue.Queue) -> None:
        super().__init__()
        self._queue = gui_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self._queue.put_nowait({"type": "log", "data": msg})
        except (queue.Full, Exception):
            pass


def setup_logging(gui_queue: queue.Queue, log_file: str = "trades.log") -> None:
    """
    Configure root 'gatebot' logger with:
      - RotatingFileHandler  → log_file
      - GUILogHandler        → gui_queue (INFO+)
      - StreamHandler        → stdout (WARNING+, for dev)
    """
    from logging.handlers import RotatingFileHandler

    root = logging.getLogger("gatebot")
    if root.handlers:
        return  # already configured
    root.setLevel(logging.DEBUG)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        fh = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3)
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception as exc:
        print(f"WARNING: cannot open log file {log_file!r}: {exc}")

    gh = GUILogHandler(gui_queue)
    gh.setLevel(logging.INFO)
    gh.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    root.addHandler(gh)

    sh = logging.StreamHandler()
    sh.setLevel(logging.WARNING)
    sh.setFormatter(fmt)
    root.addHandler(sh)
