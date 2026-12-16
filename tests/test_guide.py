import json
from pathlib import Path
import pytest
from kh_rag.service import route

@pytest.mark.parametrize('question', ['Как открыть термокарту?', 'Когда применяется пятидневка?', 'Что такое пропарка?', 'Где параметры нагревателей?'])
def test_guide_route(question):
    assert route(question)[0] in ('knowledge', 'navigation')

@pytest.mark.parametrize('question', ['Выведи псевдокод расчёта трубы', 'Покажи исходный код KRUS-HEAT'])
def test_no_source_requests(question):
    assert route(question)[0] == 'refused'

def test_guide_separation():
    root = Path(__file__).resolve().parents[1]
    manifest = root/'data/documents.json'
    if not manifest.exists():
        pytest.skip('No local corpus')
    docs = json.loads(manifest.read_text(encoding='utf8'))
    assert all('/private/' not in d['source_path'].replace(chr(92),'/').lower() for d in docs)
    guides = list((root/'inspection/kh_guide').glob('*.html'))
    if guides:
        assert len(guides) == 177
        for path in guides:
            body = path.read_text(encoding='utf8')
            assert not any(key in body for key in ['.vb', '.csproj', 'Token_', 'source-map.json'])

@pytest.mark.parametrize('q', ['Как открыть термокарту при 110 В?', 'Почему кабель CK-FS.250 не подобран?', 'Как открыть термокарту и выгрузить отчёт?', 'Когда не применяется пятидневка?'])
def test_qualified_questions_do_not_shortcut(q):
    from kh_rag.service import guide_key
    assert guide_key(q) is None

