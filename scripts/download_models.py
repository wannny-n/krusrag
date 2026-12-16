"""Download pinned llama.cpp binaries and GGUF models; verify publisher SHA256."""
import argparse
import hashlib
import json
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'models' / 'llm_manifest.json'
RELEASE = 'b13004'
REPOS = {
    'qwen35-2b': ('bartowski/Qwen_Qwen3.5-2B-GGUF', '7d26695454df6de5fbcce2e58681e62dae06ce43'),
    'qwen3-4b': ('bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF', 'ae44f08e1392f39c0e474af10c3ff8355c8b6688'),
    'qwen3-1.7b': ('bartowski/Qwen_Qwen3-1.7B-GGUF', 'dcb19155b962dbb6389f4691a982043a8e651022'),
}

def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent':'KH-RAG-installer/1.0'}), timeout=60) as response:
        return json.load(response)

def sha256(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def download(url, path, expected, size=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and sha256(path) == expected:
        return
    partial = path.with_suffix(path.suffix + '.partial')
    # Bounded HTTP ranges work with proxies that buffer a whole response before
    # forwarding it. Six network workers do not run inference concurrently.
    if size and size > 100 * 1024 * 1024:
        parts = path.parent / (path.name + '.parts')
        parts.mkdir(exist_ok=True)
        chunk_size = 8 * 1024 * 1024
        def part(start):
            end = min(start + chunk_size, size) - 1
            target = parts / str(start)
            if target.exists() and target.stat().st_size == end-start+1:
                return
            for attempt in range(5):
                try:
                    req = urllib.request.Request(url, headers={'User-Agent':'KH-RAG-installer/1.0','Range':f'bytes={start}-{end}'})
                    with urllib.request.urlopen(req,timeout=60) as response:
                        if response.status != 206 or not response.headers.get('Content-Range','').startswith(f'bytes {start}-{end}/'):
                            raise ValueError('Server did not honor requested byte range')
                        data = response.read()
                    if len(data) != end-start+1: raise ValueError('Incomplete byte range')
                    target.write_bytes(data)
                    return
                except Exception:
                    if attempt == 4: raise
                    time.sleep(2)
        starts = list(range(0,size,chunk_size))
        with ThreadPoolExecutor(max_workers=6) as pool:
            for count, future in enumerate(as_completed([pool.submit(part,s) for s in starts]),1):
                future.result()
                if count % 16 == 0: print(f'{path.name}: {count}/{len(starts)} parts',flush=True)
        with partial.open('wb') as output:
            for start in starts:
                output.write((parts/str(start)).read_bytes())
        actual = sha256(partial)
        if actual != expected: raise ValueError(f'SHA256 mismatch {path.name}: {actual}')
        partial.replace(path)
        for start in starts: (parts/str(start)).unlink()
        parts.rmdir()
        return
    for attempt in range(5):
        try:
            start = partial.stat().st_size if partial.exists() else 0
            req = urllib.request.Request(url, headers={'User-Agent':'KH-RAG-installer/1.0', 'Range':f'bytes={start}-'})
            with urllib.request.urlopen(req, timeout=60) as response:
                append = start > 0 and response.status == 206
                with partial.open('ab' if append else 'wb') as f:
                    while block := response.read(4 * 1024 * 1024):
                        f.write(block)
            actual = sha256(partial)
            if actual != expected:
                raise ValueError(f'SHA256 mismatch {path.name}: {actual} != {expected}')
            partial.replace(path)
            return
        except Exception as exc:
            print(f'Retry {attempt + 1}: {exc}', flush=True)
            if attempt == 4:
                raise
            time.sleep(2)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--models', nargs='*', default=list(REPOS))
    parser.add_argument('--skip-runtime', action='store_true')
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text('utf-8')) if MANIFEST.exists() else {'models':{}, 'runtime':{}}
    def save():
        MANIFEST.parent.mkdir(exist_ok=True)
        MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    if not args.skip_runtime:
        release = get_json(f'https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{RELEASE}')
        for backend in ('cpu', 'vulkan'):
            asset = next(a for a in release['assets'] if a['name'] == f'llama-{RELEASE}-bin-win-{backend}-x64.zip')
            expected = asset['digest'].removeprefix('sha256:')
            archive = ROOT / 'runtime' / asset['name']
            print('Downloading', asset['name'], flush=True)
            download(asset['browser_download_url'], archive, expected)
            destination = ROOT / 'runtime' / f'llama-{backend}'
            destination.mkdir(exist_ok=True)
            with zipfile.ZipFile(archive) as z:
                for member in z.infolist():
                    if not (destination / member.filename).resolve().is_relative_to(destination.resolve()):
                        raise ValueError('Unsafe archive member')
                z.extractall(destination)
            manifest['runtime'][backend] = {'release':RELEASE, 'sha256':expected, 'url':asset['browser_download_url'], 'path':str(destination.relative_to(ROOT))}
            save()
    for model in args.models:
        repo, revision = REPOS[model]
        revision = manifest['models'].get(model, {}).get('revision') or revision or get_json(f'https://huggingface.co/api/models/{repo}')['sha']
        files = get_json(f'https://huggingface.co/api/models/{repo}/tree/{revision}?recursive=true')
        item = next(f for f in files if f['path'].endswith('-Q4_K_M.gguf'))
        expected = item['lfs']['oid']
        path = ROOT / 'models' / 'llm' / item['path']
        url = f'https://huggingface.co/{repo}/resolve/{revision}/{item["path"]}?download=true'
        print('Downloading', model, item['size'], flush=True)
        download(url, path, expected, item['size'])
        manifest['models'][model] = {'repo':repo, 'revision':revision, 'file':item['path'], 'path':str(path.relative_to(ROOT)), 'sha256':expected, 'bytes':item['size'], 'quantization':'Q4_K_M', 'url':url}
        save()
        print('Verified', model, expected, flush=True)

if __name__ == '__main__':
    main()
