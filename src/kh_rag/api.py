from contextlib import asynccontextmanager
import json,uuid
from pathlib import Path
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse,HTMLResponse
from pydantic import BaseModel,Field
from .settings import ROOT
from .service import Assistant

@asynccontextmanager
async def lifespan(app):
    app.state.assistant=Assistant()
    app.state.documents={d['document_id']:d for d in json.loads((ROOT/'data/documents.json').read_text(encoding='utf-8'))}
    yield

app=FastAPI(title="KRUS-HEAT Local Assistant",lifespan=lifespan)

class Question(BaseModel):
    question:str=Field(min_length=1,max_length=2000)
    session_id:uuid.UUID|None=None
    extractive:bool=False

@app.get("/health")
def health(): return {"status":"ready","chunks":len(app.state.assistant.retriever.chunks),"graph_relations":len(app.state.assistant.graph.edges),"deployment":"single-user localhost"}

@app.post("/ask")
def ask(body:Question):
    return app.state.assistant.ask(body.question,str(body.session_id) if body.session_id else None,body.extractive)

@app.get("/graph")
def graph(question:str): return {"relations":app.state.assistant.graph.query(question)}

@app.get("/history/{session_id}")
def history(session_id:uuid.UUID):
    with app.state.assistant.database() as db:
        return [json.loads(row[0]) for row in db.execute("SELECT response FROM messages WHERE session=? AND role='assistant' ORDER BY id",(str(session_id),))]

@app.get("/documents/{document_id}")
def document(document_id:str):
    # Whitelist source paths; this endpoint never accepts a user-supplied path.
    chunk=app.state.documents.get(document_id)
    if not chunk: raise HTTPException(404,"Unknown indexed source")
    path=Path(chunk["source_path"]).resolve()
    allowed=(ROOT/"inspection").resolve()
    # Preserve stable chunk IDs when the portable folder is moved to another PC.
    relative=chunk['source_path'].replace('\\','/').split('/inspection/',1)
    if len(relative)==2:
        path=(allowed/relative[1]).resolve()
    if not path.is_relative_to(allowed) or not path.is_file(): raise HTTPException(404,"Source unavailable")
    if path.parent == allowed / "kh_guide" and path.suffix == ".html":
        return HTMLResponse(path.read_text(encoding="utf-8"), headers={"Content-Security-Policy":"default-src 'none'; sandbox"})
    return FileResponse(path,filename=path.name,content_disposition_type="inline" if path.suffix.lower() in {".pdf",".png",".jpg",".jpeg"} else "attachment")

@app.get("/",response_class=HTMLResponse)
def home(): return (ROOT/"src/kh_rag/ui.html").read_text(encoding="utf-8")
