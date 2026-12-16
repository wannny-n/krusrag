import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
import numpy as np
from .settings import ROOT, settings
from .embedding import Embedder
from .graph import entities, canonical, EvidenceGraph,identifier_matches

STOP = set("и в во на для по как что это с со из у а о об или ли при до от за мне мой моя мы вы где какой какая какие сколько чем зачем почему можно нужно пожалуйста расскажи объясни".split())
SUFFIX = re.compile(r"(иями|ями|ами|ого|ему|ому|ыми|ими|ения|ение|ений|овать|ировать|ется|ются|ость|ости|ий|ый|ой|ая|яя|ое|ее|ые|ие|ов|ев|ам|ям|ах|ях|ом|ем|ы|и|а|я|у|ю|е|о)$")

def terms(text):
    words = re.findall(r"[\w]+", text.lower().replace("ё", "е"))
    return [SUFFIX.sub("", w) if len(w)>5 and re.fullmatch("[а-я]+",w) else w for w in words if w not in STOP and len(w)>1]

def focus_patterns(question):
    q=question.lower()
    for pattern,required in (
        (r'наслед\w* питани|локальн.*номинал',[r'наследован',r'напряжен',r'автомат']),
        (r'(?:изменить|поменять).*диаметр.*труб|сегмент.*диаметр',[r'сегмент',r'редактир']),
        (r'режим минимальн.*стоимост',[r'себестоимост',r'склад']),
        (r'нулевом возврате.*запас',[r'запас',r'разделк',r'длин']),
        (r'рассчита\w* разогрев',[r'разогрев',r'продукт',r'пуск',r'врем']),
    ):
        if re.search(pattern,q): return required
    if 'разогрев' in q and re.search(r'данны|указа|ввод|ввести|заполн|зада[тн]|поля',q):
        return [r'разогрев',r'продукт',r'пуск',r'врем']
    if re.search(r'для чего|назначен|назначение|(?:где|куда).*примен|област.*примен',q):
        return [r'предназнач|применя|использу|служит|защит[аы] от']
    if 'толщин' in q and re.search(r'изоляц|теплопотер',q):
        return [r'толщин',r'изоляц|теплопотер',r'уменьш|сниж|увелич|завис|критич']
    if 'саморегулир' in q and re.search(r'что такое|принцип|работ',q):
        return [r'саморегулир',r'сопротивлен',r'при нагрев|при.*температур|эффект саморегулир']
    if 'оболоч' in q:return [r'оболоч|фторполимер|термопласт|силикон']
    if 'заказ' in q:return [r'заказ|артикул|маркировк']
    if re.search(r'принцип.*работ',q):return [r'нагрева|нагрев|сопротивлен|матриц|мощност']
    return []

def index_corpus(progress=lambda message:print(message,flush=True), threads=4):
    path = ROOT / "data/corpus.jsonl"
    raw_corpus=path.read_bytes()
    corpus = [json.loads(line) for line in raw_corpus.decode('utf-8').splitlines() if line.strip()]
    # Keep historical/reference content in corpus for audit, never silently serve it as current guidance.
    corpus = [c for c in corpus if c["status"] == "active" and c.get("quality",1)>=0.5]
    unique = {}
    for c in corpus:
        key = (c["document_id"], c.get("page"), c["text"])
        unique.setdefault(key,c)
    corpus = list(unique.values())
    progress(f"Preparing {len(corpus)} active chunks")
    embedder = Embedder(threads)
    # Split using E5's tokenizer so no silent 512-token truncation, preserve metadata.
    expanded = []
    for c in corpus:
        text = c["text"]
        pending = [text]
        while pending:
            part = pending.pop(0)
            if len(part)>1000:
                cut = part.rfind(" ", 0, 900)
                cut = cut if cut>400 else 900
                pending[:0] = [part[:cut], part[cut:].lstrip()]
                continue
            item = dict(c)
            item["text"] = part
            item["id"] = c["id"] + "_" + hashlib.sha256(part.encode()).hexdigest()[:8]
            expanded.append(item)
    corpus = expanded
    # Verify exact token count without truncation; split pathological token-dense content.
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(str(ROOT / "models/e5-small/tokenizer.json"))
    ready = []
    for c in corpus:
        queue = [c["text"]]
        while queue:
            part = queue.pop(0)
            if len(tok.encode("passage: " + c["title"][:100] + "\n" + part).ids)>500:
                mid=len(part)//2
                queue[:0]=[part[:mid],part[mid:]]
            else:
                ready.append(c | {"text":part,"id":c["id"]+hashlib.sha256(part.encode()).hexdigest()[:6]})
    corpus = ready
    if not corpus:
        raise ValueError("No eligible chunks. Inspect ingestion report.")
    model_path=ROOT/'models/e5-small/model.int8.onnx'
    if not model_path.exists():model_path=ROOT/'models/e5-small/model.onnx'
    model_hash=hashlib.sha256(model_path.read_bytes()).hexdigest()
    cache={}
    previous=ROOT/'data/index.json'
    if previous.exists() and json.loads(previous.read_text(encoding='utf-8')).get('embedding_model_sha256')==model_hash:
        with closing(sqlite3.connect(ROOT/'data/search.sqlite')) as old:
            old_chunks=[json.loads(r[0]) for r in old.execute('SELECT payload FROM chunks ORDER BY rowid')]
        old_vectors=np.load(ROOT/'data/vectors.npy')
        if len(old_chunks)==len(old_vectors):
            cache={(c['id'],c['title'][:100],c['text']):old_vectors[i] for i,c in enumerate(old_chunks)}
    vectors=np.empty((len(corpus),384),dtype=np.float32)
    disk=sqlite3.connect(ROOT/'data/embedding_cache.sqlite')
    disk.execute('CREATE TABLE IF NOT EXISTS embeddings (model TEXT, content TEXT, vector BLOB, PRIMARY KEY(model,content))')
    saved={r[0]:r[1] for r in disk.execute('SELECT content,vector FROM embeddings WHERE model=?',(model_hash,))}
    keys=[hashlib.sha256((c['title'][:100]+'\n'+c['text']).encode()).hexdigest() for c in corpus]
    missing=[]
    for i,c in enumerate(corpus):
        cached=cache.get((c['id'],c['title'][:100],c['text']))
        if cached is None and keys[i] in saved:cached=np.frombuffer(saved[keys[i]],dtype=np.float32)
        if cached is None:missing.append(i)
        else:vectors[i]=cached
    progress(f"Reused {len(corpus)-len(missing)}; encode {len(missing)} chunks")
    for start in range(0,len(missing),48):
        group=missing[start:start+48]
        vectors[group]=embedder.encode([corpus[i]['title'][:100]+'\n'+corpus[i]['text'] for i in group])
        disk.executemany('INSERT OR REPLACE INTO embeddings VALUES (?,?,?)',[(model_hash,keys[i],vectors[i].tobytes()) for i in group])
        disk.commit()
        progress(f"Embedding {min(start+48,len(missing))}/{len(missing)}")
    disk.close()
    # Build side-by-side; replace only after a complete, verified build.
    tmp = ROOT / "data/search.build.sqlite"
    if tmp.exists(): tmp.unlink()
    db=sqlite3.connect(tmp)
    db.execute("CREATE TABLE chunks (rowid INTEGER PRIMARY KEY, id TEXT UNIQUE, payload TEXT)")
    db.execute("CREATE VIRTUAL TABLE search USING fts5(text, tokenize='unicode61')")
    for i,c in enumerate(corpus):
        db.execute("INSERT INTO chunks VALUES (?,?,?)",(i+1,c["id"],json.dumps(c,ensure_ascii=False)))
        db.execute("INSERT INTO search(rowid,text) VALUES (?,?)",(i+1," ".join(terms(c["title"]+" "+c["text"]))))
    db.commit(); db.close()
    with (ROOT / "data/vectors.build.npy").open("wb") as f:
        np.save(f,vectors)
    tmp.replace(ROOT / "data/search.sqlite")
    (ROOT / "data/vectors.build.npy").replace(ROOT / "data/vectors.npy")
    manifest={"chunks":len(corpus),"embedding":"intfloat/multilingual-e5-small","embedding_model_sha256":model_hash,"corpus_sha256":hashlib.sha256(raw_corpus).hexdigest(),"dimensions":384}
    (ROOT / "data/index.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    return manifest

class Retriever:
    def __init__(self):
        self.config=settings()
        self.embedder=Embedder(self.config["embedding_threads"])
        with closing(sqlite3.connect(ROOT / "data/search.sqlite")) as db:
            self.chunks=[json.loads(r[0]) for r in db.execute("SELECT payload FROM chunks ORDER BY rowid")]
        self.vectors=np.load(ROOT / "data/vectors.npy",mmap_mode="r")
        self.lookup_texts=[canonical(c['text']+' '+c['title']) for c in self.chunks]
        self.entity_sets=[set(entities(t)) for t in self.lookup_texts]
        self.graph=EvidenceGraph()
        if len(self.chunks)!=len(self.vectors): raise ValueError("Incomplete search index; rebuild required")

    def search(self, question, navigation=False, top_k=None):
        vector=self.embedder.encode([question],query=True)[0]
        similarity=np.asarray(self.vectors @ vector)
        allowed=np.array([c["status"]=="active" and (not navigation or (c["collection"]=="frontend" and c["product"]=="krus_heat")) for c in self.chunks])
        ids=np.where(allowed)[0]
        if len(ids)==0: return []
        dense=ids[np.argsort(-similarity[ids])[:40]].tolist()
        query=" OR ".join('"'+t+'"' for t in dict.fromkeys(terms(question)))
        sparse=[]
        if query:
            with closing(sqlite3.connect(ROOT / "data/search.sqlite")) as db:
                sparse=[r[0]-1 for r in db.execute("SELECT rowid FROM search WHERE search MATCH ? ORDER BY bm25(search) LIMIT 120",(query,)) if allowed[r[0]-1]][:40]
        fused={}
        for ranking in (dense,sparse):
            for rank,i in enumerate(ranking): fused[i]=fused.get(i,0)+1/(60+rank+1)
        requested=entities(question)
        focus=focus_patterns(question)
        evidence_ids={e['chunk_id'] for e in self.graph.query(question)}
        # Exact identifiers and reviewed graph evidence supplement semantic candidates.
        for i in ids:
            c=self.chunks[i]
            exact=requested and any(identifier_matches(e,self.entity_sets[i]) for e in requested)
            graph_match=any(c['id'].startswith(eid) for eid in evidence_ids)
            if exact or graph_match:
                fused[i]=fused.get(i,0)+0.012
            # Definitions and causal explanations may fall outside the short dense/FTS lists.
            if focus and similarity[i]>=self.config['min_similarity'] and all(re.search(p,c['text'],re.I) for p in focus):
                fused.setdefault(i,0.012)
        hits=[]
        for i,score in fused.items():
            c=self.chunks[i]
            # Trust is bounded and comes only after eligibility and topical retrieval.
            authority=1/(1+max(0,c["priority"])/10)
            score*=1+self.config["priority_bonus"]*authority
            matches=bool(focus) and all(re.search(p,c['text'],re.I) for p in focus)
            if matches:score+=0.025
            coverage=len(set(terms(question)) & set(terms(c['text'])))/max(1,len(set(terms(question))))
            score+=0.008*coverage
            hits.append(c | {"score":score,"similarity":float(similarity[i])})
        hits.sort(key=lambda c:c["score"],reverse=True)
        output=[]
        seen=set()
        for c in hits:
            key=re.sub(r"\s+","",c["text"])
            if key in seen: continue
            seen.add(key); output.append(c)
            if len(output)>=(top_k or self.config["top_k"]): break
        return output
