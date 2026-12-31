"""Vertical edition of the project recorder. Real interactions, timed voice and captions."""
import json
import re
import wave
from pathlib import Path
from motion_cards import FF
from worker_process import run_worker

RATE=44100
VERTICAL = re.compile(r"(?i)\b(?:рил[сз]\w*|reels?|shorts|вертикальн\w*|9\s*[:хx×]\s*16)\b")


def class_demo(task, lesson):
    def act(name,at,label,value=""):
        return dict(kind="lesson",name=name,at=at,label=label,value=value,caption="")
    task0 = lesson["practice"][0]
    question=str(task0["question"])
    answer=str(task0["answer"])
    vacation=bool(re.search("(?i)каникул",task))
    intro = ("С чего начать первый урок после каникул? Найдём короткую разминку."
             if vacation else "Как подготовить разминку к уроку? Начнём с поиска темы.")
    return [
        dict(title="После каникул" if vacation else "Поиск темы",voice=intro,steps=[
             act("search",.10,"Ищу тему",lesson["title"][:24]),
             act("result",2.70,"Открываю урок",lesson["id"])]),
        dict(title="Материалы",voice="Внутри уже есть презентация с озвучкой и рабочий лист для печати.",steps=[
             act("play",.70,"Открываю показ"),
             act("next",2.65,"Перелистываю")]),
        dict(title="Проверка ответа",voice=question.rstrip(".?!")+"? "+answer.capitalize()+". Проверим ответ.",steps=[
             act("practice",.05,"Открываю тренировку"),
             act("answer",1.65,"Ввожу ответ",answer),
             act("check",3.20,"Проверяю ответ")]),
        dict(title="Мой план",voice="Осталось записать, что подготовить к уроку. Заметка появится в моём плане.",steps=[
             act("prep",.05,"Открываю заметки"),
             act("note",1.20,"Записываю, что подготовить","Распечатать листы"),
             act("close",3.60,"Возвращаюсь к плану")]),
    ]


def stamp(seconds):
    n=max(0,round(seconds*100))
    return f"{n//360000}:{(n//6000)%60:02}:{(n//100)%60:02}.{n%100:02}"


def clean(text):
    return " ".join(str(text).translate(str.maketrans({"\\":"／","{":"(", "}":")"})).split())


def phrases(text):
    pairs=[]
    for part in re.split(r"(?<=[.!?])\s+",clean(text)):
        words=[word[i:i+22] for word in part.split() for i in range(0,len(word),22)]
        while words:
            count=len(words)
            while count>1 and len(" ".join(words[:count]))>40:
                count-=1
            if count<len(words) and len(words)-count==1 and count>=4:
                count-=1
            if count<len(words):
                pause=next((k for k in range(count,1,-1) if words[k-1].endswith(",")),None)
                if pause and len(" ".join(words[:pause]))>=14:
                    count=pause
            phrase=words[:count]
            words=words[count:]
            line=" ".join(phrase)
            if len(line)>21 and len(phrase)>1:
                split=min(range(1,len(phrase)),key=lambda i:
                          abs(len(" ".join(phrase[:i]))-len(" ".join(phrase[i:])))+
                          (9 if len(phrase[i-1])<=2 else 0))
                line=" ".join(phrase[:split])+"\n"+" ".join(phrase[split:])
            pairs.append(line)
    return pairs


ASS="""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Head,Helvetica Neue,78,&H00EAF7FA,&H00EAF7FA,&H00000000,&H00000000,-1,0,0,0,100,100,-1,0,1,0,0,5,0,0,0,1
Style: Caption,Helvetica Neue,52,&H00F0F9FE,&H00F0F9FE,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: Kicker,Arial,29,&H008FD8FE,&H008FD8FE,&H00000000,&H00000000,-1,0,0,0,100,100,3,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def check_samples(samples):
    """Detect constant padding in the right and lower halves of a screen recording."""
    w,h=64,88
    step=w*h
    if len(samples)%step or len(samples)<step*2:
        raise ValueError("Недостаточно кадров для проверки записи.")
    frames=[samples[i:i+step] for i in range(0,len(samples),step)]
    if len(set(frames))<min(4,len(frames)):
        raise ValueError("Нет видимых изменений экрана.")
    def marked(frame):
        blank=0
        for i,v in enumerate(frame):
            if (i%w>w//2+2 or i//w>h//2+2) and 119<=v<=135:
                blank+=1
        return blank>step*.65
    if sum(map(marked,frames))>=len(frames)*.8:
        raise ValueError("Запись не заполняет кадр. Проверьте размер видео.")
    return len(set(frames))


async def portrait(folder:Path,title,scenes,out):
    log=json.loads((folder/"timing.json").read_text())
    frames=log["frames"]
    skip=max(0,frames[0]["start"]-.04)
    duration=log["end"]-skip
    if not 2<=duration<=150 or len(scenes)!=len(frames):
        raise ValueError("Неполная запись экрана.")
    await run_worker(FF,"-v","error","-xerror","-y","-i","capture.webm","-t",str(duration),
                     "-an","-vf","fps=1,scale=64:88","-pix_fmt","gray","-f","rawvideo","screen.gray",
                     cwd=folder,timeout=22)
    log["different"]=check_samples((folder/"screen.gray").read_bytes())
    pcm=bytearray(round((duration+1)*RATE)*2)
    events=[]
    captions=[]
    def line(style,start,stop,content,animation=""):
        events.append(f"Dialogue: 0,{stamp(start)},{stamp(stop)},{style},,0,0,0,,{animation}{content}\n")

    for n,(scene,frame) in enumerate(zip(scenes,frames,strict=True)):
        start=max(0,frame["start"]-skip)
        stop=frames[n+1]["start"]-skip if n+1<len(frames) else duration
        sound=(folder/f"{n}.pcm").read_bytes()
        voice_at=start+.21
        offset=round(voice_at*RATE)*2
        pcm[offset:offset+len(sound)]=sound
        project=clean(title)
        if len(project)>26:
            project=project[:25]+"…"
        line("Kicker",start,stop,f"{project.upper()}    /    {n+1:02} — {len(scenes):02}",
             r"{\pos(540,97)\fad(110,90)}")
        head=clean(scene["title"])
        size=min(81,round(1380/max(len(head),1)))
        line("Head",start,stop,head,r"{\move(540,207,540,184,0,240)\fad(145,110)\fs"+str(size)+"}")
        groups=phrases(scene["voice"])
        weights=[max(7,len(x)+2) for x in groups]
        total=sum(weights)
        sec=len(sound)/2/RATE
        for i,words in enumerate(groups):
            a=voice_at+sum(weights[:i])*sec/total
            z=voice_at+sum(weights[:i+1])*sec/total
            if i==len(groups)-1:
                z=min(stop-.03,z+.43)
            size=min(55,round(1050/max(1,*[len(w) for w in words.splitlines()])))
            line("Caption",a,z,words.replace("\n",r"\N"),
                 r"{\move(540,1710,540,1694,0,130)\fad(80,65)\fs"+str(size)+"}")
            captions.append(dict(start=round(a,2),end=round(z,2),text=words))
    (folder/"words.ass").write_text(ASS+"".join(events))
    with wave.open(str(folder/"speech.wav"),"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    filters=("fps=25,scale=960:1320:flags=lanczos,setsar=1,"
             "pad=1080:1920:60:262:color=0x0C302C,"
             "drawbox=x=58:y=260:w=964:h=1324:t=2:color=0x6C9089,"
             "ass=words.ass,fade=in:0:3,fade=out:st="+f"{duration-.22:.3f}:d=0.2")
    await run_worker(FF,"-v","error","-xerror","-y","-ss",str(skip),"-i","capture.webm",
                     "-i","speech.wav","-vf",filters,"-map","0:v:0","-map","1:a:0","-t",f"{duration:.3f}",
                     "-c:v","libx264","-preset","veryfast","-crf","16","-threads","4",
                     "-pix_fmt","yuv420p","-c:a","aac","-b:a","160k",
                     "-af","highpass=f=75,dynaudnorm=f=100:g=7:m=6","-movflags","+faststart",
                     str(out.resolve()),cwd=folder,timeout=140)
    log.update(captions=captions,width=1080,height=1920,skip=skip)
    return round(duration,1),log
