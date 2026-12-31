"""Recognize action footage and short follow-ups before any title or text planning."""
import json
import re
import time

LOOKUP=re.compile(r"(?i)^\s*(?:ну\s+|а\s+)?(?:где\s+(?:же\s+)?(?:мой\s+|наш\s+|тот\s+|готовый\s+|последний\s+)?|(?:покажи|открой|найди)\s+(?:мой\s+|тот\s+|последний\s+)?)(?:видос|видео|ролик|рилс|mp4)(?:\s+то)?[\s?!.,…]*$")
FOLLOW=re.compile(r"(?i)^\s*(?:(?:мне|тут|здесь|там|ну|а|ещё|еще)\s+)*(?:(?:нужн[аоы]?|хочу|добавь|исправь|сделай|переделай|сделайте|нужен)\s+)?(?:(?:всю|саму|более|максимально|настоящую|полноценную|реалистичн\w*|живую|плавную|красивую|анимаци[яю]|видео|ролик|его|движени[ея]|пореалистичнее|реалистичнее|как в жизни|как в реальности|без титров|без слайдов)[\s,!.?…]*)+$")
VISUAL=re.compile(r"(?i)анимаци[яю]|реалистичн|реалистичнее|как в (?:жизни|реальности)|пореалистичнее|без (?:титров|слайдов)")
def follow(text):
    return len(text)<=180 and bool(VISUAL.search(text) and FOLLOW.fullmatch(text))

def inherit_feedback(parent,child):
    """Copy the selected branch's instructions without approval or file measurements."""
    from movie import scene_checks
    note=parent.get("owner_return") or parent.get("return_note")
    if note:
        child["return_note"]=note
    checks=scene_checks(parent,None)
    if checks["cues"] or note or checks.get("error") or parent.get("video_feedback") or parent.get("wan_checks"):
        child["video_feedback"]=checks

def previous(c,task):
    """Only attach to the latest local video. Never look through unrelated tasks."""
    if not follow(task):return None
    for body, in c.db.execute("SELECT body FROM runs ORDER BY stamp DESC LIMIT 3"):
        row=json.loads(body)
        if time.time()-row["stamp"]>6*3600:return None
        if row.get("state")=="Остановлено" and follow(row["task"].splitlines()[0]):continue
        if row.get("kind")=="video" and row.get("artifact")==row["id"]+".mp4" and row.get("state") in ("Готово","На проверке","Нужна доработка"):
            return row
        return None

def latest(c):
    for body, in c.db.execute("""SELECT body FROM runs WHERE json_extract(body,'$.kind') IN ('video','movie')
                     ORDER BY stamp DESC LIMIT 24"""):
        row=json.loads(body)
        if LOOKUP.fullmatch(row['task']):continue
        if row.get('artifact')==row['id']+'.mp4' and (c.output/row['artifact']).is_file():return row
    return None

def action(task):
    if re.search(r"(?i)\b(?:только|сделай|создай|нужны|хочу) (?:слайды|титры|слайд-шоу|текстовый ролик)\b",task):return False
    return bool(VISUAL.search(task) or re.search(
        r"(?i)\b(?:рилс|ролик|вид[ео]+|reels|видос)\w*\s*,?\s*(?:где|в котором|как)\b|"
        r"\b(?:забивает|бросает|ловит|танцует|бежит|взлетает|прыгает|сражается|едет|летит|плывёт|плывет|буллит)\b",task))

def technical(question):
    return bool(re.search(r"(?i)синхронизац\w* (?:анимац|движени)|(?:обеспеч|реализ)\w* .{0,55}физическ\w* закон|методы и технологии.{0,60}синхронизац",question))

def scene(task):
    """Single-shot directions, separate from the words the speaker should read."""
    from movie import options_for,_duration_text
    opts=options_for(_duration_text(task))
    hockey=bool(re.search(r"(?i)буллит|хокке|шайб",task))
    if re.search(r"(?i)\b(?:capcut|капкат|монтаж из|[2-9]\s+сцен|музык\w*|клип из)\b|https?://",task):
        raise ValueError("Для такого монтажа нужен отдельный видеоряд. Слайды вместо действия не создавались.")
    duration=opts["seconds"] or (5 if opts["voice"] or hockey else 3)
    if duration not in (1,2,3,4,5) or re.search(r"(?i)\d+\s*(?:мин|час|[xх×]\s*\d)",task):
        raise ValueError("Для одного плана доступны 1–5 целых секунд. Нужна разбивка на планы. Титры не создавались.")
    quoted=re.search(r'(?i)(?:реплика|озвучка|диктор|произнеси)\s*[:—-]?\s*[«"]([^»"]{1,160})[»"]',task)
    voice=opts["voice"] or bool(quoted)
    line=quoted[1] if quoted else ""
    if voice and not line and hockey and re.search(r"(?i)забива|забил|гол\b",task):
        line="Выход один на один! Бросок! Гол!"
    prompt=task
    if hockey and re.search(r"(?i)буллит",task) and re.search(r"(?i)забива|забил|гол\b",task):
        prompt=("Photorealistic ice hockey penalty shot, live broadcast sports footage. "
                "Single uninterrupted low tracking camera just behind the skater, facing the goal. "
                "One adult player in a dark red jersey and black helmet skates forward on ice toward a white goalie. "
                "Black puck on the ice touching the blade of his stick. He dekes left, snaps a wrist shot right. "
                "The puck slides under the goalie's pad into the red goal, the white net ripples. "
                "Natural weight shift on skate edges, spray of ice, realistic arena light, no captions. "+task)
    return dict(prompt=prompt[:820],seconds=int(duration),size=[512,288] if opts["horizontal"] else [288,512],
                narration=line if voice else "",voice=voice,action=True)

def required_evidence(task):
    """Owner-visible evidence. No model or image-change statistic grants acceptance."""
    if re.search(r"(?i)буллит",task) and re.search(r"(?i)забива|забил|гол\b",task):
        return [
            "Видно, как хоккеист выходит один на один с вратарём.",
            "Видно касание клюшки и движение шайбы после броска.",
            "Шайба действительно попадает в ворота.",
        ]
    if action(task):
        return ["В кадре выполнено действие из задания. Это не титры, смена фона или движение камеры."]
    return []

def evidence(run):
    from movie import cue_label
    checks=run.get("external_video",{}).get("checks") or run.get("wan_checks") or {}
    static=checks.get("action") is False and re.search(
        r"(?i)без (?:анимации|движения)|(?:оставь|сделай) (?:только титры|статичн)",run.get("return_note",""))
    labels=[] if static else required_evidence(run.get("task",""))
    if labels and run.get("decoded",{}).get("audio") and re.search(r"(?i)озвуч|диктор|комментатор|голос",run.get("task","")):
        labels.append("Слова диктора соответствуют тому, что происходит в кадре.")
    labels.extend("Проверено в этом экспорте · "+cue_label(cue) for cue in checks.get("cues",[]))
    return labels
