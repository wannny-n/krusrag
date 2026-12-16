"""Download a pinned official E5 ONNX export; runtime stays offline."""
import hashlib,json,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
REPO="intfloat/multilingual-e5-small"
REVISION="614241f622f53c4eeff9890bdc4f31cfecc418b3"
def main():
    out=ROOT/"models/e5-small"; out.mkdir(parents=True,exist_ok=True)
    manifest={"repo":REPO,"revision":REVISION,"files":{}}
    for source,name in [("onnx/model.onnx","model.onnx"),("tokenizer.json","tokenizer.json"),("config.json","config.json")]:
        dest=out/name
        if not dest.exists():
            print("Downloading",source,flush=True)
            temp=dest.with_suffix(dest.suffix+".part")
            urllib.request.urlretrieve(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{source}",temp)
            temp.replace(dest)
        manifest["files"][name]={"bytes":dest.stat().st_size,"sha256":hashlib.sha256(dest.read_bytes()).hexdigest()}
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    print("Embedding files ready",flush=True)
if __name__=="__main__": main()
