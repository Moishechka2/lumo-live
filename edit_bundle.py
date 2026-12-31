"""Re-editable materials for site recordings. No CapCut account or project API."""
import asyncio
import base64
import hashlib
from html import escape
import io
import json
from pathlib import Path
import re
import wave
from zipfile import ZipFile, ZIP_DEFLATED

from motion_cards import FF
from worker_process import run_worker


def stamp(seconds):
    ms=round(seconds*1000)
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"


def subtitles(cues,duration):
    last=0
    lines=[]
    for i,cue in enumerate(cues,1):
        a,b=cue["start"],cue["end"]
        text=cue["text"].replace("\r","").strip()
        if not (last<=a<b<=duration+.03) or not text:
            raise ValueError("Проверьте границы субтитров.")
        last=b
        lines.append(f"{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n")
    if not lines:
        raise ValueError("Нет дорожки субтитров.")
    return "\n".join(lines)


def tracks(folder,scenes,log,vertical):
    frames=log["frames"]
    start=log["skip"]
    duration=log["end"]-start
    if len(frames)!=len(scenes) or not 1<=len(scenes)<=12 or not 1<duration<=180:
        raise ValueError("Время сцен не совпало со сценарием.")
    timeline=[]
    cues=log.get("captions",[]).copy()
    for i,(frame,scene) in enumerate(zip(frames,scenes,strict=True)):
        begin=frame["start"]-start if i else 0
        stop=frames[i+1]["start"]-start if i+1<len(frames) else duration
        if begin<0 or stop<=begin or len(frame["clicks"])!=len(scene["steps"]):
            raise ValueError("Проверьте действия в раскадровке.")
        if not vertical:
            voice_at=frame["start"]-start+.35
            sound=(folder/f"{i}.pcm").stat().st_size/88200
            cues.append(dict(start=voice_at,end=min(stop-.02,voice_at+sound+.12),
                             text=" ".join(scene["voice"].split())))
        timeline.append(dict(n=i+1,start=round(begin,3),end=round(stop,3),
                         title=scene["title"],voice=scene["voice"],
                         actions=[dict(label=step["label"],at=round(click["at"]-start,3))
                                 for step,click in zip(scene["steps"],frame["clicks"],strict=True)]))
    audio=io.BytesIO()
    with wave.open(str(folder/"speech.wav"),"rb") as source, wave.open(audio,"wb") as track:
        track.setparams(source.getparams())
        samples=round(source.getframerate()*duration)
        pcm=source.readframes(samples)
        if len(pcm)!=samples*source.getsampwidth()*source.getnchannels() or not any(pcm):
            raise ValueError("Нет полной записи голоса.")
        track.writeframes(pcm)
    return timeline,audio.getvalue(),subtitles(cues,duration)


def storyboard(title,timeline,frames):
    cards=[]
    for step,pic in zip(timeline,frames,strict=True):
        actions=" · ".join(escape(act["label"]) for act in step["actions"]) or "Общий план"
        cards.append(f"""<article><img src="data:image/jpeg;base64,{base64.b64encode(pic).decode()}" alt="Кадр {step['n']}">
        <div><small>{step['n']:02}　 /　 {stamp(step['start'])[3:8]} — {stamp(step['end'])[3:8]}</small>
        <h2>{escape(step['title'])}</h2><p>{escape(step['voice'])}</p><footer>{actions}</footer></div></article>""")
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
    <title>{escape(title)} · Раскадровка</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f7f3e9;color:#20342f;font:17px/1.48 -apple-system,system-ui}}
    main{{max-width:1020px;margin:auto;padding:5vw}}small{{font:600 13px ui-monospace,monospace;color:#45635a}}
    h1,h2{{font:500 clamp(31px,5vw,62px)/1.07 Georgia;letter-spacing:-.035em;margin:.4em 0 .7em}}
    h2{{font-size:clamp(25px,3vw,38px)}}article{{border-top:1px solid #26423355;display:grid;grid-template-columns:30% auto;gap:5%;padding:28px 0;break-inside:avoid;align-items:center}}
    img{{border-radius:8px;width:100%;height:auto}}p{{font-size:clamp(17px,2.4vw,25px);max-width:35em}}footer{{color:#8f4329;font-size:15px}}
    @media(max-width:520px){{article{{display:flex;flex-direction:column;align-items:start;gap:18px}}img{{max-width:220px}}}}
    </style><main><small>LUMO LIVE　 /　 РАСКАДРОВКА</small><h1>{escape(title)}</h1>{''.join(cards)}</main></html>"""


def assemble(folder,title,scenes,log,vertical,dest):
    timeline,voice,srt=tracks(folder,scenes,log,vertical)
    frames=[(folder/f"shot-{i}.jpg").read_bytes() for i in range(len(timeline))]
    if any(not img.startswith(b"\xff\xd8") or not img.endswith(b"\xff\xd9") for img in frames):
        raise ValueError("Не все кадры читаются.")
    raw=folder/"clean.mp4"
    if raw.stat().st_size<10000:
        raise ValueError("Слишком короткий исходный видеоряд.")
    path=dest.with_suffix(".editing.zip")
    tmp=folder/"edit.zip"
    with ZipFile(tmp,"w",compression=ZIP_DEFLATED,compresslevel=2) as z:
        z.write(raw,"video.mp4")
        z.writestr("voice.wav",voice)
        z.writestr("captions.srt",srt)
        z.writestr("storyboard.html",storyboard(title,timeline,frames))
        z.writestr("scenes.json",json.dumps(timeline,ensure_ascii=False,indent=2))
        z.writestr("script.txt","\n\n".join(f"{s['n']:02}  {s['title']}\n{s['voice']}" for s in timeline))
        z.writestr("Readme.txt","Откройте storyboard.html в браузере. В CapCut для компьютера добавьте video.mp4 и voice.wav на отдельные дорожки с начала шкалы. В Captions → Add Captions импортируйте captions.srt. Время фраз рассчитано по длине речи, перед экспортом проверьте стыки. Исходная запись экрана дана без оформления и титров.\n")
    with ZipFile(tmp) as z:
        if z.testzip() is not None:
            raise ValueError("Не удалось проверить архив монтажа.")
    data=tmp.read_bytes()
    candidate=path.with_suffix(".tmp")
    with candidate.open("xb") as file:
        file.write(data)
    candidate.replace(path)
    return dict(name=path.name,sha256=hashlib.sha256(data).hexdigest(),
                scenes=len(timeline),duration=round(log["end"]-log["skip"],3))


async def make_bundle(folder,title,scenes,log,vertical,dest):
    start=log["skip"]
    duration=log["end"]-start
    await run_worker(FF,"-v","error","-xerror","-y","-ss",f"{start:.4f}",
                     "-i","capture.webm","-t",f"{duration:.4f}","-an","-vf","fps=25,setsar=1",
                     "-c:v","libx264","-pix_fmt","yuv420p","-threads","3","-preset","veryfast",
                     "-crf","15","-movflags","+faststart","clean.mp4",cwd=folder,timeout=80)
    await run_worker(FF,"-v","error","-xerror","-i","clean.mp4","-map","0:v:0","-f","null","-",cwd=folder,timeout=30)
    return await asyncio.to_thread(assemble,folder,title,scenes,log,vertical,dest)
