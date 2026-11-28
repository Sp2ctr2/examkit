"""Small parallel helpers (standard library only; Linux, macOS, Windows).

workers(cap)          worker count: $EK_JOBS, else the CPU count, at most cap
prefetch(fn, items)   call fn(item) for every item in a thread pool and wait.  Used to fill per-page
                      caches (scan / render decoding and filtering); OpenCV releases the GIL, so pages are
                      read in parallel.  Errors are swallowed: the caller computes the value again lazily,
                      where the real error surfaces.
pmap(fn, items, cap)  fn(*item) for each item in worker processes, yielded in order (serial when one worker
                      or no process pool).  fn must be a module-level function; the module must keep its
                      script code under `if __name__ == '__main__':` (macOS / Windows start workers by
                      importing it).
gate()                with $EK_GO set (engine/fit.js starts the next step early): wait until the step before
                      has finished — one line "go" on stdin; anything else (end of input) stops quietly."""
import os, sys


def gate():
    if os.environ.get('EK_GO'):
        if sys.stdin.readline().strip() != 'go': sys.exit(0)


def workers(cap=8):
    try: n = int(os.environ.get('EK_JOBS', 0)) or (os.cpu_count() or 1)
    except ValueError: n = os.cpu_count() or 1
    return max(1, min(n, cap))


def prefetch(fn, items):
    items = list(dict.fromkeys(items))
    if len(items) < 2 or workers() < 2: return
    from concurrent.futures import ThreadPoolExecutor

    def safe(x):
        try: fn(x)
        except Exception: pass
    with ThreadPoolExecutor(min(len(items), workers())) as ex: list(ex.map(safe, items))


def _call(a):
    fn, item = a
    return fn(*item)


def pmap(fn, items, cap=8):
    """generator: fn(*item) for each item, in order, each yielded as soon as it (and those before it) is done"""
    items = [tuple(i) for i in items]
    nw = min(len(items), workers(cap)); done = 0
    if nw > 1:
        ex = None
        try:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            from concurrent.futures.process import BrokenProcessPool
            ctx = mp.get_context('fork') if sys.platform.startswith('linux') else None    # spawn on macOS / Windows
            ex = ProcessPoolExecutor(nw, mp_context=ctx)
        except (OSError, ImportError, NotImplementedError, ValueError) as e:            # no process pool here
            print(f'(parallel run unavailable: {e} - one at a time)', file=sys.stderr)
        if ex is not None:
            try:
                with ex:
                    for r in ex.map(_call, [(fn, i) for i in items]):
                        done += 1; yield r
                return
            except BrokenProcessPool as e:                                  # a worker died (e.g. out of memory)
                print(f'(parallel run failed: {e} - one at a time)', file=sys.stderr)
    for i in items[done:]: yield fn(*i)
