import os,sys
from pathlib import Path
os.environ.setdefault("OPENBLAS_NUM_THREADS","2")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import uvicorn
if __name__=="__main__": uvicorn.run("kh_rag.api:app",host="127.0.0.1",port=8080,workers=1)
