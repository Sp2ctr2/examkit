"""Keep the work root in a private Hugging Face dataset, for hosts whose disk is wiped on restart
(e.g. a free Hugging Face Space).  Off unless HF_TOKEN is set.

  HF_TOKEN       write token of the account that owns the data repo
  EK_DATA_REPO   "owner/name" of the dataset (default on a Space: <space owner>/examkit-data); made private if missing

restore(root): at start, before accounts are read, the dataset is copied into root.
start(root):   a thread mirrors root to the dataset whenever something changed (checked every EK_SYNC_S, 40 s),
               and once more when the server is stopped (SIGTERM)."""
import os, sys, time, signal, threading

IGNORE = ['**/__pycache__/**', '**/.ocr_tmp*', '**/*.tmp', '**/.trash/**', '.cache/**']
_last = {'sig': None}
_lock = threading.Lock()


def repo():
    r = os.environ.get('EK_DATA_REPO')
    if not r and os.environ.get('SPACE_AUTHOR_NAME'): r = os.environ['SPACE_AUTHOR_NAME'] + '/examkit-data'
    return r if r and os.environ.get('HF_TOKEN') else None


def _api():
    from huggingface_hub import HfApi
    return HfApi(token=os.environ['HF_TOKEN'])


def _sig(root):
    n, m = 0, 0.0
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ('__pycache__', '.trash', '.cache')]
        for f in files:
            try: st = os.stat(os.path.join(d, f))
            except OSError: continue
            n += 1; m = max(m, st.st_mtime); m += st.st_size * 1e-12
    return (n, m)


def restore(root):
    r = repo()
    if not r: return
    try:
        api = _api()
        api.create_repo(r, repo_type='dataset', private=True, exist_ok=True)
        from huggingface_hub import snapshot_download
        snapshot_download(r, repo_type='dataset', local_dir=root, token=os.environ['HF_TOKEN'])
        print(f'data: restored from {r}', flush=True)
    except Exception as e:
        print(f'data: restore from {r} failed: {e}', file=sys.stderr, flush=True)
    _last['sig'] = _sig(root)


def push(root, why='changed'):
    r = repo()
    if not r: return
    with _lock:
        s = _sig(root)
        if s == _last['sig']: return
        try:
            _api().upload_folder(folder_path=root, repo_id=r, repo_type='dataset', ignore_patterns=IGNORE,
                                 delete_patterns=['**'], commit_message=f'sync ({why})')
            _last['sig'] = s
        except Exception as e:
            print(f'data: sync to {r} failed: {e}', file=sys.stderr, flush=True)


def start(root):
    if not repo(): return
    every = float(os.environ.get('EK_SYNC_S', 40))

    def loop():
        while True:
            time.sleep(every); push(root)
    threading.Thread(target=loop, daemon=True).start()

    def stop(sig, frame):
        push(root, 'shutdown'); os._exit(0)
    signal.signal(signal.SIGTERM, stop)
