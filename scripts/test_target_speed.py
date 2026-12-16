import html,json,time,statistics,platform
from pathlib import Path
from urllib.request import urlopen,Request
root=Path(__file__).resolve().parents[1]
cases=[('Граф','Какое напряжение питания CK-FS.250?'),('Справка','Как открыть термокарту?'),('Поиск','Как в программе открыть термокарту трубы?'),('Qwen','Как в программе открыть термокарту трубы?'),('Qwen','Как влияет скорость ветра на теплопотери трубы в KRUS-HEAT?'),('Qwen','Почему в расчёте кабеля важна температура холодного пуска?'),('Qwen','Как в программе открыть термокарту трубы?')]
page='<meta charset=utf-8><style>body{font:17px Segoe UI;max-width:950px;margin:auto}article{padding:10px;border-bottom:1px solid #ccc}</style><h1>Проверка скорости KRUS-HEAT</h1>'+html.escape(platform.processor())
times=[]
for label,q in cases:
    start=time.perf_counter()
    try:
        r=json.load(urlopen(Request('http://127.0.0.1:8080/ask',json.dumps(dict(question=q,extractive=label=='Поиск')).encode(),{'Content-Type':'application/json'}),timeout=66))
    except OSError as e:r=dict(status='error',answer=str(e))
    seconds=time.perf_counter()-start
    mode=r.get('answer_mode',r['status'])
    if mode=='generated':times.append(seconds)
    print(mode,round(seconds,2),flush=True)
    page+=f'<article><b>{label} · {html.escape(mode)} · {seconds:.2f} с</b><p>{q}</p>{html.escape(r["answer"])}</article>'
    stats=f'<h3>Успешная генерация — {len(times)} из 4</h3>'
    if times:stats+=f'Медиана {statistics.median(times):.2f} с, максимум {max(times):.2f} с. Проверьте корректность каждого ответа.'
    (root/'reports/speed.html').write_text(page+stats,'utf8')
