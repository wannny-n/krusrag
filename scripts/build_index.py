import os,sys
from pathlib import Path
os.environ.setdefault("OPENBLAS_NUM_THREADS","2")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--threads',type=int,default=4)
    parser.add_argument('--directml',action='store_true',help='Optional build-only GPU acceleration; requires runtime/onnx-dml')
    args=parser.parse_args()
    if args.directml:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime/onnx-dml'))
        os.environ['KH_EMBEDDING_PROVIDER']='DmlExecutionProvider'
    from kh_rag.retrieval import index_corpus
    print(index_corpus(threads=args.threads),flush=True)
