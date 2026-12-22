"""Run heavy pure-Python workbook reads in a helper process, so they never slow the web server down.

Re-reading an edited workbook for the dashboards (parse_customer / parse_processing) and for the RM register
(template.detect) is CPU-bound Python: run in a thread of the server it competes for the GIL with every request,
so the Excel editor stutters for a second or two after each save. A single long-lived worker process does that
work instead. If the worker cannot start or dies, the same function simply runs in-process (old behaviour).
"""
from __future__ import annotations

import logging
import multiprocessing as mp
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool

log = logging.getLogger("navnidhi.offload")

_pool: ProcessPoolExecutor | None = None
_lock = threading.Lock()
_disabled = False


# ------------------------------------------------------------------ jobs (module-level so they can be pickled)
def parse_file(path: str, processing: bool) -> dict:
    from .parsers import parse_customer, parse_processing
    with open(path, "rb") as fh:
        content = fh.read()
    return parse_processing(content) if processing else parse_customer(content)


def detect_rows(path: str, code: str) -> list[dict]:
    from .rm.template import detect
    return detect(path, code)["rows"]


def _warm() -> bool:
    import openpyxl  # noqa: F401  (pre-import in the worker so the first real job is quick)
    from . import parsers  # noqa: F401
    from .rm import template  # noqa: F401
    return True


# ------------------------------------------------------------------ runner
def _get_pool() -> ProcessPoolExecutor | None:
    global _pool
    with _lock:
        if _disabled:
            return None
        if _pool is None:
            _pool = ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn"))
            _pool.submit(_warm)
        return _pool


def _reset(exc: BaseException):
    global _pool, _disabled
    log.warning("workbook helper process failed (%s) — running in the server process instead", exc)
    with _lock:
        if _pool is not None:
            try:
                _pool.shutdown(wait=False, cancel_futures=True)
            except Exception:  # noqa: BLE001
                pass
        _pool = None
        _disabled = True                      # don't keep re-spawning a worker that cannot run here


def run(fn, *args, timeout: float = 600):
    """fn(*args) in the helper process; exceptions raised by fn itself propagate unchanged."""
    pool = _get_pool()
    if pool is None:
        return fn(*args)
    try:
        fut = pool.submit(fn, *args)
    except (BrokenProcessPool, RuntimeError, OSError) as exc:
        _reset(exc)
        return fn(*args)
    try:
        return fut.result(timeout=timeout)
    except (BrokenProcessPool, FutureTimeout, TimeoutError, OSError) as exc:
        _reset(exc)
        return fn(*args)


def warm_up():
    """Start the helper process early (at server start-up), in the background."""
    def go():
        try:
            run(_warm, timeout=120)
        except Exception as exc:  # noqa: BLE001
            log.debug("helper warm-up failed: %s", exc)
    threading.Thread(target=go, name="offload-warmup", daemon=True).start()


def shutdown():
    with _lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
