"""Console harness for local RAG. No web application required."""
import argparse,json,os,sys,uuid,re
from pathlib import Path
os.environ.setdefault('OPENBLAS_NUM_THREADS','2')
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from kh_rag.service import Assistant

def main():
    parser=argparse.ArgumentParser(description='KRUS-HEAT local RAG console')
    parser.add_argument('--question',help='Ask one question and exit')
    parser.add_argument('--sources-only',action='store_true')
    parser.add_argument('--json',action='store_true',help='Machine-readable single answer')
    args=parser.parse_args()
    if not (ROOT/'data/index.json').exists():
        raise SystemExit('Индекс ещё не готов. Состояние: reports/index-build.log')
    if not args.json:print('Загрузка локального поиска…',flush=True)
    assistant=Assistant();session=str(uuid.uuid4());extractive=args.sources_only;last=None
    documents={d['document_id']:d for d in json.loads((ROOT/'data/documents.json').read_text(encoding='utf-8'))}
    def source_path(source):
        identifier=source['url'].split('/documents/',1)[-1].split('#',1)[0]
        doc=documents.get(identifier)
        if not doc:return None
        relative=doc['source_path'].replace('\\','/').split('/inspection/',1)
        path=(ROOT/'inspection'/relative[1]).resolve() if len(relative)==2 else Path(doc['source_path']).resolve()
        return path if path.is_relative_to((ROOT/'inspection').resolve()) and path.exists() else None
    def ask(question):
        result=assistant.ask(question,session,extractive)
        for source in result.get('sources',[]):
            path=source_path(source)
            if path:source['local_path']=str(path)
        if args.json:print(json.dumps(result,ensure_ascii=False,indent=2))
        else:
            answer=result['answer']
            for source in result.get('sources',[]):
                path=source_path(source)
                if path:
                    label=f"[{source['id']}]"
                    if sys.stdout.isatty() and os.environ.get('WT_SESSION'):
                        uri=path.as_uri()+(f"#page={source['page']}" if source.get('page') else '')
                        label=f'\033]8;;{uri}\033\\{label}\033]8;;\033\\'
                    answer=answer.replace(f"[{source['id']}]({source['url']})",label)
            print('\n'+answer)
            for source in result.get('sources',[]):
                location=('PDF стр. '+str(source['page'])) if source.get('page') else source.get('section','')
                print(f"  [{source['id']}] {source['title']} — {location}")
                if source.get('local_path'):print('      '+source['local_path'])
            print(f"[{result['status']}; {result['elapsed_seconds']:.2f} с]\n")
        return result
    if args.question:ask(args.question);return
    print('KRUS-HEAT RAG. /new — новый диалог; /sources — выдержки; /open S1 — документ; /mode — режим; /graph запрос — связи; /exit — выход.')
    while True:
        try:question=input('Вы> ').strip()
        except (EOFError,KeyboardInterrupt):print();break
        if question in ('/exit','/quit'):break
        if question=='/help':
            print('/new — новый диалог; /sources — выдержки; /open S1 — открыть источник; /mode — режим; /graph CK-FS.85 — связи; /exit — выход.')
            continue
        if question=='/graph':
            print('Укажите объект или термин после команды. Пример: /graph CK-FS.85')
            continue
        if question=='/open':
            print('Укажите источник из последнего ответа. Пример: /open S1')
            continue
        if question=='/new':session=str(uuid.uuid4());last=None;print('Новый диалог.');continue
        if question=='/mode':extractive=not extractive;print('Только источники' if extractive else 'Модель и проверка источников');continue
        if question=='/sources':
            if not (last or {}).get('sources'):print('Источников пока нет. Сначала задайте вопрос по базе знаний.')
            for source in (last or {}).get('sources',[]):print(f"\n[{source['id']}] {source['title']}\n{source['excerpt']}\n")
            continue
        if question.startswith('/open '):
            wanted=question[6:].strip().upper()
            source=next((s for s in (last or {}).get('sources',[]) if s['id']==wanted),None)
            path=source_path(source) if source else None
            if path:os.startfile(str(path))
            else:print('Источник не найден в последнем ответе.')
            continue
        if question.startswith('/graph '):
            edges=assistant.graph.query(question[7:])
            for e in edges:print(f"{e['subject']} — {e['predicate']}: {e['object']} [{e['title']}; стр. {e.get('page')}]\n  {e['quote']}")
            if not edges:print('Подтверждённых связей не найдено.')
            continue
        if not question:continue
        if question.startswith('/'):
            print('Неизвестная команда. Введите /help для списка команд.')
            continue
        try:last=ask(question)
        except Exception as error:print(f'Ошибка: {type(error).__name__}: {error}')

if __name__=='__main__':main()
