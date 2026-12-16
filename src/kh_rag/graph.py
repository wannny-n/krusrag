"""Evidence-backed entity graph, not inferred factual relationships."""
import json,re
from collections import defaultdict,deque
from .settings import ROOT

def canonical(text):
    text=re.sub(r"[‐‑–—−]","-",text.upper()).replace("Ё","Е")
    text=re.sub(r"\b[СC][КK]([-.])",r"CK\1",text)
    # Accept separator variants within the FS designation, not approximate numbers.
    # Keep suffixes intact: CK-FS 2500 must never become CK-FS.250.
    text=re.sub(r'\b[СC][КK]\s*[-. ]\s*FS\s*[.\- ]\s*(\d+)(?=\b|/)',r'CK-FS.\1',text)
    steel_map=str.maketrans({'X':'Х','H':'Н','C':'С','M':'М','T':'Т','A':'А','B':'В','G':'Г','F':'Ф'})
    text=re.sub(r'\b\d{2}[ХXНHСCГGМMТTАAВBФFЮДРБ][А-ЯA-Z0-9]{2,20}\b',lambda m:m.group().translate(steel_map),text)
    return re.sub(r"\s+"," ",text).strip()

def entities(text):
    text=canonical(text)
    patterns=[r"\bCK[-.][A-ZА-Я0-9]+(?:[-.][A-ZА-Я0-9]+)*(?:/[A-ZА-Я0-9_]+)*(?:-[A-ZА-Я0-9]+)?",r"ГОСТ\s+(?:Р\s+)?(?:IEC\s+|МЭК\s+)?\d+(?:[.-]\d+)*",r"\b\d{2}[ХHСCГGНHМMТTАAВBФФЮДРБ][А-ЯA-Z0-9]{2,20}\b"]
    return sorted(set(m.group() for p in patterns for m in re.finditer(p,text)))

def identifier_matches(requested,candidates):
    if requested in candidates:return True
    if requested.startswith('CK'):
        return any(c.startswith(requested+'/') for c in candidates)
    if requested.startswith('ГОСТ'):
        number=re.sub(r'^ГОСТ\s+(?:Р\s+)?','',requested)
        return any(re.sub(r'^ГОСТ\s+(?:Р\s+)?','',c)==number or re.sub(r'^ГОСТ\s+(?:Р\s+)?','',c).startswith(number+'-') for c in candidates if c.startswith('ГОСТ'))
    return False

class EvidenceGraph:
    def __init__(self):
        path=ROOT/"data/curated_relations.json"
        raw=json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else []
        corpus=ROOT/"data/corpus.jsonl"
        chunks={c["id"]:c for c in (json.loads(l) for l in corpus.read_text(encoding="utf-8").splitlines() if l.strip())} if corpus.exists() else {}
        self.edges=[]
        for edge in raw:
            chunk=chunks.get(edge.get("chunk_id"))
            quote=edge.get("quote","")
            if chunk and chunk["status"]=="active" and len(quote)>=12 and quote in chunk["text"]:
                self.edges.append(edge | {"document_id":chunk["document_id"],"title":chunk["title"],"page":chunk.get("page"),"section":chunk.get("section","")})

    def query(self,question,max_depth=2):
        question=canonical(question)
        found=[]; visited=set()
        frontier={canonical(e[k]) for e in self.edges for k in ("subject","object") if canonical(e[k]) in question}
        for depth in range(min(max_depth,2)):
            following=set()
            for i,e in enumerate(self.edges):
                a,b=canonical(e["subject"]),canonical(e["object"])
                if i not in visited and (a in frontier or b in frontier):
                    visited.add(i); found.append(e | {"depth":depth+1}); following.update([a,b])
            frontier=following
        return found[:32]
