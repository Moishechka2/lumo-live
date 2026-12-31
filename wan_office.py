"""One local shot with optional narration, independent decoding and owner review."""
import asyncio
import json
import os
from pathlib import Path
import re
import tempfile
import psutil
from worker_process import run_worker
from motion_cards import FF

ROOT=Path.home()/".local/share/lumo-wan"
PYTHON=ROOT/"env/bin/python"
WORKER=Path(__file__).with_name("wan_local.py")
PREFIX=re.compile(r"(?i)^\s*(?:(?:wan(?:\s*2\.1)?|видеопроба|генерация видео)\s*[:—-]|(?:сгенерируй|создай|сделай)\s+(?:мне\s+)?(?:коротк\w+\s+)?(?:видеопробу|немой видеоплан|немой видеоряд)\b)\s*")
ROLES=["Координатор","Видеомонтажёр","Проверяющий"]
LOCK=asyncio.Lock()

def installed():
    weights=ROOT/"weights/Wan-AI/Wan2.1-T2V-1.3B"
    return (PYTHON.is_file() and WORKER.is_file() and (ROOT/"src/wan/pipeline.py").is_file()
            and all((weights/p).is_file() for p in ("Wan2.1_VAE.pth","diffusion_pytorch_model.safetensors","google/umt5-xxl/tokenizer.json"))
            and len(list((ROOT/"umt5-4bit").glob("*.safetensors")))==242)

def brief(task):
    from movie import options_for,_duration_text
    text=PREFIX.sub("",task,count=1).strip()
    if not text or len(text)>820:
        raise ValueError("Для Wan опишите один план длиной до 820 символов.")
    if re.search(r"https?://|\[Обзор |(?:\d+\s*(?:мин|час|min|hour))|(?:[2-9]|\d{2,})\s*(?:сцен|план|кадр)|\d+\s*[xх×]\s*\d+|\b(?:4k|1080p|720p|capcut)\b",text,re.I):
        raise ValueError("Wan создаёт один план по тексту. Ссылки, монтаж и заданное разрешение здесь недоступны.")
    cleaned=re.sub(r"без\s+(?:музыки|звука|озвучки|голоса|диалогов|аудио)","",text,flags=re.I)
    if re.search(r"\b(?:звук|голос|аудио|диктор|озвуч|музык|саундтрек|sound|music|voice)",cleaned,re.I):
        raise ValueError("Wan создаёт немой видеоплан. Звуковая дорожка в этом режиме недоступна.")
    duration=_duration_text(text)
    opt=options_for(duration)
    times=re.findall(r"(?i)\b(\d+(?:[.,]\d+)?)\s*(?:с(?:ек\w*)?|s(?:ec\w*)?)\b",duration)
    seconds=float(times[-1].replace(",",".")) if times else 2
    if len(times)>1 or seconds not in (1,2,3):
        raise ValueError("Длина одного плана Wan — 1, 2 или 3 секунды.")
    return dict(prompt=text,seconds=int(seconds),size=[512,288] if opt["horizontal"] else [288,512])


_LENGTH_EDIT=re.compile(
    r"(?i)^(?:(?:правка|уточнение):\s*)?(?:сократи|укороти|продли|увеличь)(?:\s+ролик)?"
    r"\s+до\s+(\d+(?:[.,]\d+)?)\s*с(?:ек\w*)?[.!]?$")
_LENGTH=re.compile(r"(?i)\b\d+(?:[.,]\d+)?\s*(?:с(?:ек\w*)?|s(?:ec\w*)?)\b")


def prepare(run,*,action):
    """Preview and render the same effective instructions, once per interval."""
    from movie import _RANGE,cue_command,scene_checks,cue_label
    from scene_request import scene
    task=run["task"]
    checks=scene_checks(run,None)
    if checks.get("error"):
        raise ValueError(checks["error"])
    note=run.get("return_note","")
    if note and note not in task:
        original,sep,revision=task.rpartition("\nПравка: ")
        task=(original if sep else task)+"\n"+note+(sep+revision if sep else "")
    lines=[]
    for line in task.splitlines():
        if cue_command(line):
            continue
        match=_RANGE.search(line)
        prefix=(line[:match.start()] if match else line).strip()
        if not prefix or prefix in ("Правка:","Уточнение:"):
            continue
        if edit:=_LENGTH_EDIT.fullmatch(prefix):
            # An explicit new total replaces the earlier total, never an interval.
            lines=[_LENGTH.sub("",prior).strip(" ,") for prior in lines]
            prefix=edit[1]+" с"
        lines.append(prefix)
    task="\n".join(lines+[cue_label(c) for c in checks["cues"]])
    job=scene(task) if action else brief(task)
    if action and (checks["cues"] or note) and not job["prompt"].endswith(task):
        raise ValueError("Замечания не помещаются в описание одного плана. Сократите текст или разделите план.")
    if checks["cues"] or run.get("video_feedback"):
        job["checks"]=scene_checks(run,job["seconds"])
    return job


async def render(c,job,target):
    if LOCK.locked():raise ValueError("Wan уже создаёт другой план. Дождитесь окончания генерации.")
    async with LOCK:
        if c.engines:
            await c.engines.refresh(force=True)
            if set(c.engines.loaded)-{"qwen3-4b"}:raise ValueError("Другие модели занимают память. Повторите после их освобождения.")
        if psutil.virtual_memory().available < 2.5*2**30:
            raise ValueError("Недостаточно свободной памяти для Wan. Освободите память и повторите.")
        with tempfile.TemporaryDirectory() as d:
            c.r["agents"][1]["engine"]="Wan 2.1 1.3B · Apple MLX"
            c.r["spans"][-1]["engine"]="Wan 2.1 1.3B · Apple MLX"
            config=dict(prompt=job["prompt"],size=job["size"],frames=job["seconds"]*16+1,
                        steps=24,seed=job["seed"])
            await run_worker(str(PYTHON),"-I",str(WORKER),payload=json.dumps(config).encode(),cwd=d,
                             timeout=2700,on_step=lambda s:c.r["agents"][1].update(text=s[:145]))
            await run_worker(FF,"-v","error","-nostdin","-xerror","-i",str(Path(d)/"clip.mp4"),
                             "-frames:v",str(job["seconds"]*16),"-c:v","libx264","-pix_fmt","yuv420p","-an","-n",str(target),timeout=45)
    return "Wan 2.1 · сохранён локальный MP4"

PIPER=Path.home()/".local/share/lumo-piper"
SPEAKER=PIPER/"ru_RU-dmitri-medium.onnx"

async def narration(job,folder):
    import wave
    wav=folder/"comment.wav"
    line=job["narration"]
    if not SPEAKER.is_file() or not (PIPER/"env/bin/python").is_file():
        raise ValueError("Нет русского голоса Piper. Немая версия не выпущена.")
    await run_worker(str(PIPER/"env/bin/python"),"-I","-m","piper","-m",SPEAKER,"-f",wav,
                     "--length-scale","0.96",payload=line.encode(),timeout=60)
    with wave.open(str(wav)) as f:
        seconds=f.getnframes()/f.getframerate()
    if not .12<seconds<job["seconds"]-.10:
        raise ValueError("Реплика не помещается в хронометраж. Сократите текст диктора.")
    job["delay"]=int((job["seconds"]-seconds-.10)*750)
    return "Piper · "+line

async def dub(job,folder,source):
    temp=folder/"voice.mp4"
    effects=f"adelay={job['delay']}:all=1,highpass=f=85,acompressor=threshold=0.1:ratio=2:attack=10:release=100,loudnorm=I=-16:TP=-1.5:LRA=8,apad"
    await run_worker(FF,"-v","error","-nostdin","-xerror","-i",source,"-i",folder/"comment.wav",
                     "-map","0:v:0","-map","1:a:0","-af",effects,"-c:v","copy","-ar","48000","-c:a","aac",
                     "-b:a","160k","-t",str(job["seconds"]),"-movflags","+faststart",temp,timeout=45)
    os.replace(temp,source)
    return "Комментарий сведён с видеорядом"

async def generate(c,action=False):
    from chief import fingerprint
    from movie import verify
    from film_reader import analyze
    from studio import risky
    r=c.r
    r["agents"]=[dict(**c.office.person(x),text="",status="Ожидание",active=False) for x in ROLES]
    r["total"]=3
    try:
        job=prepare(r,action=action)
        # A revision must not silently rerender the same noise as the returned take.
        job["seed"]=int(r["id"][:8],16)
        r["wan_seed"]=job["seed"]
        voice=bool(job.get("voice"))
        if voice and not job["narration"]:
            return await c.ask('Какая короткая реплика должна прозвучать? Напишите «Диктор: "текст"».')
        if voice:
            r["agents"].append(dict(**c.office.person("Диктор"),text="",status="Ожидание",active=False))
            r["total"]+=2
            r["voice_line"]=job["narration"]
        sound="с озвучкой Piper" if voice else "без звука"
        if not installed():raise ValueError("Wan 2.1 не установлен полностью на этом Mac.")
        w,h=job["size"]
        r["plan"]=[f"Wan 2.1 · один план {sound} · {w} × {h}, {job['seconds']} с · локальная генерация",
                   "Проверка MP4 и просмотр. Генерация может занять несколько минут."]
        if job.get("checks"):
            from movie import cue_label
            r["wan_checks"]=job["checks"]
            r["plan"].extend(cue_label(cue) for cue in r["wan_checks"]["cues"])
        if r["mode"]=="Assistant" or risky(r["task"]):await c.confirm()
        async def explain():return r["plan"][0]
        await c.call(0,"Сверяет условия видеопробы",None,None,tool=explain)
        c.output.mkdir(exist_ok=True,parents=True)
        target=c.output/(r["id"]+".mp4")
        with tempfile.TemporaryDirectory(dir=c.output) as d:
            source=Path(d)/"wan.mp4"
            if voice:
                await c.call(3,"Записывает комментарий",None,None,tool=lambda:narration(job,Path(d)),sources=(0,))
            await c.call(1,"Создаёт видеоряд в Wan 2.1",None,None,tool=lambda:render(c,job,source),sources=(0,))
            if voice:
                await c.call(1,"Сводит комментарий",None,None,tool=lambda:dub(job,Path(d),source),sources=(1,3))
            async def check():
                await verify(source,voice)
                details,_=await asyncio.to_thread(analyze,source)
                if (details["size"]!=f"{w}×{h}" or details["seconds"]!=job["seconds"] or details["sound"]!=voice or (voice and details["peak"] is None) or details["motion"]<2):
                    raise ValueError("Проверка Wan не подтвердила формат, длительность или движение. Видеопроба отклонена.")
                r["wan"]=dict(model="Wan 2.1 1.3B · Apple MLX",**details)
                return "Изображение и длительность проверены. Содержание требует просмотра."
            await c.call(2,"Декодирует и измеряет видеопробу",None,None,tool=check,sources=(1,))
            if fingerprint(source)!=r["wan"]["sha256"]:raise ValueError("Содержимое MP4 изменилось.")
            os.link(source,target)
        r.update(artifact=target.name,decoded=dict(video=True,audio=voice,sha256=r["wan"]["sha256"]),result=r["plan"][0])
        c.finish("Готово")
    except (OSError,ValueError,RuntimeError,TimeoutError) as e:
        from core import WaitForUser
        if isinstance(e,WaitForUser):raise
        r["result"]=str(e)[:250] if isinstance(e,ValueError) else "Wan не завершил локальную генерацию. Проверьте память и установку MLX."
        c.event(1,r["result"])
        c.finish("Нужна доработка")
