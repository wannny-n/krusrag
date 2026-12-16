import json
import pytest
from kh_rag import graph

@pytest.mark.parametrize('name',['ck-fs 250','CK-FS.250','CK FS 250','СК-FS 250','CK-FS-250','CK – FS 250'])
def test_fs_separator_variants(name):
    assert graph.entities('Какое напряжение для кабеля '+name)==['CK-FS.250']

@pytest.mark.parametrize('name',['CK-FS 2500','CK-FS 250.1','CK-FS 250/25/30-F'])
def test_fs_normalization_preserves_full_identifier(name):
    result=graph.entities(name)
    assert 'CK-FS.250' not in result
    assert len(result)==1

def test_other_codes_unchanged():
    assert graph.entities('CK-SL.C ГОСТ 1234-2020')==['CK-SL.C','ГОСТ 1234-2020']

def test_overview_returns_all_properties_but_specific_question_stays_focused():
    from kh_rag.service import Assistant
    from types import SimpleNamespace
    fields=['Максимальная температура воздействия','Максимальная температура поддержания',
            'Напряжение питания','Материал оболочки','Тип греющего кабеля',
            'Классификация зон','Сертификат, категория взрывозащиты']
    edges=[dict(subject='CK-FS.250',predicate=f,object='значение',document_id='doc',
                title='Каталог',page=13,section='Общие характеристики',chunk_id=f,quote=f) for f in fields]
    assistant=Assistant.__new__(Assistant)
    assistant.graph=SimpleNamespace(query=lambda question:edges)
    overview=assistant._answer('ck-fs 250 общие характеристики',[],False,0)
    assert len(overview['sources'])==7
    assert all(f in overview['answer'] for f in fields)
    specific=assistant._answer('Напряжение CK-FS.250',[],False,0)
    assert len(specific['sources'])==1
    assert 'Максимальная температура' not in specific['answer']

def test_graph_rejects_unproven_relations(tmp_path,monkeypatch):
    (tmp_path/'data').mkdir()
    chunk={'id':'c1','status':'active','text':'Материал оболочки: фторполимер.','document_id':'doc1','title':'Каталог','page':7,'section':'Характеристики'}
    (tmp_path/'data/corpus.jsonl').write_text(json.dumps(chunk),encoding='utf-8')
    valid={'subject':'CK-FS.85','predicate':'оболочка','object':'фторполимер','chunk_id':'c1','quote':'Материал оболочки: фторполимер.'}
    fake=valid|{'object':'медь','quote':'Материал оболочки: медь.'}
    (tmp_path/'data/curated_relations.json').write_text(json.dumps([valid,fake]),encoding='utf-8')
    monkeypatch.setattr(graph,'ROOT',tmp_path)
    instance=graph.EvidenceGraph()
    assert len(instance.edges)==1
    found=instance.query('Какие кабели с фторполимером?')
    assert found[0]['subject']=='CK-FS.85'
    assert found[0]['document_id']=='doc1'

def test_historical_source_cannot_prove_active_edge(tmp_path,monkeypatch):
    (tmp_path/'data').mkdir()
    chunk={'id':'c1','status':'historical','text':'Материал оболочки: фторполимер.'}
    (tmp_path/'data/corpus.jsonl').write_text(json.dumps(chunk),encoding='utf-8')
    edge={'subject':'CK-FS.85','predicate':'оболочка','object':'фторполимер','chunk_id':'c1','quote':chunk['text']}
    (tmp_path/'data/curated_relations.json').write_text(json.dumps([edge]),encoding='utf-8')
    monkeypatch.setattr(graph,'ROOT',tmp_path)
    assert graph.EvidenceGraph().edges==[]
