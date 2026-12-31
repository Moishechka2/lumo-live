import asyncio
import radar
import wan_office
import hashlib
import json
import os
import re
import sqlite3
import time
import tempfile
import stat
from functools import lru_cache
import uuid
import unicodedata
from pathlib import Path

from aiohttp import web
import chief
import document_import
from dispatch import Dispatch

from core import Core, branch_step, metrics, office_tasks, waiting_token
from inbox import poll
from lesson_deck import lesson_bundle, lesson_pptx
from projects import (
    apply_fields,
    render,
    section_count,
    site_archive,
    source_project,
    verify_base,
)
from routing import preview as team_preview
from studio import OUT, SOURCE_LIMIT, lesson_fields, lesson_page, lesson_rows
from web_workspace import verify_saved
from workbench import POLICY as APP_POLICY
from workbench import checked_draft, draft_folder

ROOT = Path(__file__).resolve().parent
PORT = 8766
HOST = f"127.0.0.1:{PORT}"


@web.middleware
async def local(req, handler):
    if (
        req.host != HOST
        or req.headers.get("Origin", "http://" + HOST) != "http://" + HOST
    ):
        raise web.HTTPForbidden()
    media = re.fullmatch(r"/replacement/[a-f0-9]{32}", req.path)
    media = media or req.path == "/radar/film"
    if req.method == "POST" and (
        req.content_type != ("video/mp4" if media else "application/json") or "Origin" not in req.headers
    ):
        raise web.HTTPForbidden()
    try:
        return await handler(req)
    except (ValueError, TypeError, KeyError) as e:
        return web.json_response({"error": str(e)}, status=400)
    except sqlite3.Error:
        return web.json_response({"error": "База временно недоступна"}, status=503)


async def room_asset(req):
    return web.FileResponse(
        ROOT / "room.js",
        headers={
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Type": "text/javascript; charset=utf-8",
        },
    )


async def panel(req):
    return web.FileResponse(
        ROOT / "index.html",
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; connect-src 'self' ws://"
            + HOST
            + "; script-src 'unsafe-inline' http://"
            + HOST
            + "/room.js; style-src 'unsafe-inline'; media-src 'self' blob:; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        },
    )


def desk_links(c, waiting, limit=6):
    """Prefer one link per unresolved question, then people currently working."""
    links = []
    def add(run, i, question=""):
        a = run["agents"][i]
        role = a["role"]
        person = c.office.entries.get(role)
        links.append(dict(id=run["id"], slot=i, role=role,
                          name=person.name if person else a.get("name") or role,
                          question=question[:170], status="Вопрос" if question else a["status"]))
    for item in waiting:
        if item["state"] != "Вопрос":
            continue
        run = next(c.lineage(item["id"]), None)
        if not run:
            continue
        seen = set()
        for i in range(len(run["agents"])):
            q = work_question(run, i)
            if q and q["token"] not in seen:
                add(run, i, q["text"])
                seen.add(q["token"])
                if len(links) == limit:
                    return links
    lanes = c.pool.active() if c.pool else [c]
    agents = [[(w.r,i) for i,a in enumerate(w.r.get("agents",[]))
               if w.r.get("state") in {"Работа","Пауза"} and
               (a.get("active") or a.get("waiting_model") or i in w.r.get("paused_slots",[])
                or a.get("status")=="Приостановлено")] for w in lanes]
    while any(agents) and len(links)<limit:
        for row in agents:
            if row and len(links)<limit:
                add(*row.pop(0))
    return links


async def island(req):
    """Minimal status for the native panel, even with the website window closed."""
    c = req.app[CORE]
    if c.pool:
        c=c.pool.foreground()
    r = c.r
    today = time.strftime("%Y-%m-%d")
    days = dict(c.db.execute(
        """SELECT date(stamp, 'unixepoch','localtime') AS day, count(*)
        FROM runs WHERE stamp >= strftime('%s','now','localtime','start of day','-6 days','utc')
        GROUP BY day"""
    ))
    recent = [
        {"task": title[:125], "state": state}
        for title, state in c.db.execute(
            """SELECT json_extract(body,'$.task'),json_extract(body,'$.state')
            FROM runs ORDER BY stamp DESC LIMIT 8"""
        )
    ]
    pending = c.waiting()
    people = c.office.entries
    active = [
        (people[a["role"]].name + " · " if a["role"] in people else "") + a["role"]
        for a in r.get("agents", []) if a.get("active")
    ]
    return web.json_response({
        "id": r.get("id", ""), "control": r.get("control_id", r.get("id", "")),
        "releasing": bool(r.get("releasing")),
        "state": r.get("state") or "Готов к работе",
        "task": r.get("task", "")[:150], "active": active,
        "links": desk_links(c, pending),
        "pending": sum(len(x.get("team_questions") or []) or 1 for x in pending),
        "queued": sum(x["state"] == "В очереди" for x in pending),
        "staff": len(people), "recent": recent, "today": days.get(today, 0),
        "week": sum(days.values()), "done": r.get("done", 0), "total": r.get("total", 0),
        "stamp": r.get("stamp") or 0
    }, headers={"Cache-Control": "no-store"})


def work_question(run, index):
    if run["state"] != "Вопрос":
        return None
    for item in run.get("team_questions", []):
        if index in item["members"]:
            return {"token": item["id"], "text": item["question"]}
    if run.get("team_questions") or not run.get("question"):
        return None
    owner = run.get("asked_by")
    if owner:
        if owner != run["agents"][index]["role"]:
            return None
    else:
        # Older rows only recorded the speaker on the matching event.
        event = next((e for e in reversed(run.get("events", []))
                      if len(e) == 3 and e[2] == run["question"]), None)
        if not event or event[1] != index:
            return None
    return {"token": waiting_token(run), "text": run["question"]}


def pinned_run(c, key, slot, role):
    if not re.fullmatch("[a-f0-9]{32}", key) or not re.fullmatch(r"[0-9]{1,3}", slot):
        raise ValueError("Неверное рабочее место.")
    run = c.r if c.r.get("id") == key else next(c.lineage(key), None)
    i = int(slot)
    if (not run or run.get("id") != key or i >= len(run["agents"])
            or run["agents"][i]["role"] != role):
        raise ValueError("Состав изменился. Откройте сотрудника заново.")
    return run, i


async def workstation(req):
    """A pinned window never follows a later task, even at the same desk."""
    c = req.app[CORE]
    key, slot = req.match_info["key"], req.match_info["slot"]
    if c.pool:
        c=c.pool.by_id(key) or c
    role = req.query.get("role", "")
    run, i = pinned_run(c, key, slot, role)
    a = run["agents"][i]
    person = c.office.entries.get(role)
    events = [{"time": t, "line": line[:420]} for t, n, line in run["events"] if n == i][-8:]
    frames = []
    if role == "Браузер":
        for f in run.get("frames", [])[-3:]:
            if re.fullmatch(key + r"-view-[0-9]{1,24}\.jpg", f.get("image", "")):
                frames.append({k: f.get(k) for k in ("image", "label", "click")})
    current = run is c.r and run["state"] in {"Пауза", "Работа"}
    question = work_question(run, i)
    return web.json_response({
        "id": key, "slot": i, "role": role, "name": person.name if person else a.get("name") or role,
        "task": run["task"][:500], "state": run["state"], "current": current,
        "control": run.get("control_id", key), "releasing": bool(run.get("releasing")),
        "active": bool(a.get("active") and current and run["state"] == "Работа"),
        "waiting_model": bool(a.get("waiting_model") and current and run["state"] == "Работа"),
        "status": "Вопрос" if question else a.get("status", ""), "engine": a.get("engine") or "",
        "assignment": "\n".join(filter(None, (a.get("focus") or a.get("brief") or a.get("job"),a.get("criterion")))),
        "text": (a.get("text") or "")[:32000], "question": question,
        "events": events, "frames": frames,
    }, headers={"Cache-Control": "no-store"})


async def stream(req):
    if req.headers.get("Origin") != "http://" + HOST:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=15)
    await ws.prepare(req)
    c = req.app[CORE]

    async def send():
        while not ws.closed:
            recent=await latest_delivery(c)
            current=c.pool.foreground() if c.pool else c
            lanes=[current]+([w for w in c.pool.lanes if w is not current and w.r] if c.pool else [])
            runs=await asyncio.gather(*(live_run(w.output,w.r) for w in lanes))
            await ws.send_json(
                {
                    "waiting": c.waiting(),
                    "directoryVersion": c.office.version,
                    "latest": recent,
                    "engines": c.engines.status if c.engines else None,
                    "run": runs[0],
                    "others": runs[1:],
                    "stats": req.app[STATS],
                    "memory": c.memory(),
                }
            )
            await asyncio.sleep(0.25)

    sender = asyncio.create_task(send())
    try:
        async for _ in ws:
            pass
    finally:
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
    return ws


async def lesson_editor(req):
    data = await req.json()
    if not isinstance(data, dict):
        raise TypeError("Нужна таблица уроков")
    rows = [cells for _, cells in lesson_fields(data.get("sheet"))]
    return web.json_response(
        {"rows": rows or [[""] * 9]}, headers={"Cache-Control": "no-store"}
    )


async def lesson_preview(req):
    payload = await req.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("sheet"), str):
        raise TypeError("Нужна таблица уроков.")
    rows = lesson_rows(payload["sheet"])
    return web.json_response(
        {"html": lesson_page(rows), "count": len(rows)},
        headers={"Cache-Control": "no-store"},
    )


async def document_text(req):
    # Keep the existing body limit on every other endpoint.
    if not req.content_length or req.content_length > 5650000:
        raise ValueError("Выберите DOCX или PPTX до 4 МБ.")
    if req.app[IMPORT_LOCK].locked():
        raise ValueError("Уже читаю документ. Дождитесь окончания.")
    async with req.app[IMPORT_LOCK]:
        data = await req.clone(client_max_size=5650001).json()
        text = await document_import.convert(data)
    return web.json_response({"text": text},headers={"Cache-Control":"no-store"})


async def source_preview(req):
    """Use the same parser and renderer as delivery, without creating a run."""
    payload = await req.json()
    text = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text) > SOURCE_LIMIT:
        raise ValueError(f"Вставьте текст до {SOURCE_LIMIT} символов.")
    project = source_project(text)
    return web.json_response(
        {"html": render("site", project), "sections": section_count(project)},
        headers={"Cache-Control": "no-store"},
    )


async def draft_preview(req):
    """Render a verified local project in memory without scheduling a run."""
    payload = await req.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("changes"), dict):
        raise TypeError("Нужны поля проекта.")
    key = payload.get("base_id")
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Выберите сохранённую версию.")
    core = req.app[CORE]
    row = core.db.execute("SELECT body FROM runs WHERE id=?", (key,)).fetchone()
    base = json.loads(row[0]) if row else {}
    if (
        base.get("id") != key
        or base.get("kind") not in ("site", "reef", "pairs")
        or not base.get("project")
    ):
        raise ValueError("Версия недоступна для просмотра правок.")

    def preview():
        verify_base(core.output, base)
        data = apply_fields(base["kind"], base["project"], payload["changes"])
        return render(base["kind"], data)

    return web.json_response(
        {"html": await asyncio.to_thread(preview)},
        headers={"Cache-Control": "no-store"},
    )


async def replacement(req):
    """Receive bytes chosen by the owner, never a path or a remote URL."""
    from movie import inspect_replacement
    c, key = req.app[CORE], req.match_info["key"]
    if not re.fullmatch("[a-f0-9]{32}", key) or req.content_type != "video/mp4":
        raise web.HTTPForbidden()
    if not req.content_length or req.content_length > 256 * 1024**2 or req.headers.get("Content-Encoding"):
        raise ValueError("Выберите непустой MP4 до 256 МБ.")
    row = c.db.execute("SELECT body FROM runs WHERE id=?", (key,)).fetchone()
    parent = json.loads(row[0]) if row else {}
    if (parent.get("state") != "Нужна доработка" or not parent.get("owner_return")
            or parent.get("artifact") != key+".mp4" or parent.get("kind") != "video"
            or not parent.get("source_hash") or parent["source_hash"] != req.headers.get("X-Source-Hash")):
        raise ValueError("Выберите возвращённую версию ролика.")
    def unchanged():
        if c.db.execute("""SELECT 1 FROM runs WHERE id=? AND body=? AND NOT EXISTS
            (SELECT 1 FROM runs WHERE json_extract(body,'$.parent')=? OR
             json_extract(body,'$.retry_of')=?)""",(key,row[0],key,key)).fetchone() is None:
            raise ValueError("Уже есть новая версия. Обновите проект.")
    unchanged()
    if c.output.is_symlink():
        raise ValueError("Недоступна папка результатов.")
    await asyncio.to_thread(chief.checked, c.output/parent["artifact"], parent["source_hash"])
    with tempfile.TemporaryDirectory(dir=c.output) as folder:
        source = Path(folder)/"upload.mp4"
        size = 0
        with source.open("xb") as stream:
            async for chunk in req.content.iter_chunked(262144):
                size += len(chunk)
                if size > req.content_length:
                    raise ValueError("Превышен размер файла.")
                stream.write(chunk)
        if size != req.content_length:
            raise ValueError("Передача прервалась.")
        digest = await asyncio.to_thread(chief.fingerprint, source)
        if digest == parent["source_hash"]:
            raise ValueError("Выбран тот же файл, который вернули на доработку.")
        info = await asyncio.to_thread(inspect_replacement, source, parent)
        new = uuid.uuid4().hex
        filename = new + ".mp4"
        now = time.time()
        description = (f"Внешний монтаж · {info['width']} × {info['height']} · {info['seconds']:.2f} с · "
                       + ("есть звук" if info["audio"] else "без слышимого звука"))
        item = dict(id=new, stamp=now, task=parent["task"], parent=key, kind="video",
                    mode=parent["mode"], artifact=filename, external_video=info,
                    revision=description, result=description, return_note=parent["owner_return"],
                    agents=[], spans=[], plan=[], events=[], done=0, total=0,
                    decoded=dict(video=True, audio=info["audio"], sha256=digest))
        chief.start(item, "Проверка внешнего файла")
        target = c.output/filename
        os.link(source, target)
        try:
            item["state"] = await asyncio.to_thread(chief.close, c.output, item, "Готово")
            if item["state"] != "На проверке" or item.get("source_hash") != digest:
                raise ValueError("Файл не прошёл контроль целостности.")
            with c.db:
                c.db.execute("BEGIN IMMEDIATE")
                unchanged()
                c.db.execute("INSERT INTO runs VALUES (?,?,?)", (new,now,json.dumps(item,ensure_ascii=False)))
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    return web.json_response({"id": new, "state": item["state"]})


async def command(req):
    c = req.app[CORE]
    body = await req.json()
    if not isinstance(body, dict) or not all(isinstance(v, str) for v in body.values()):
        raise ValueError("Неверная команда")
    if body.get("action") in ("start","enqueue") and not body.get("roles"):
        from scene_request import LOOKUP,latest
        if LOOKUP.fullmatch(body.get("task","").strip()):
            item=latest(c)
            if not item:raise ValueError("Сохранённых роликов пока нет. Откройте «Проекты» для проверки задач.")
            if not await asyncio.to_thread(verified_file,c.output,item):raise ValueError("Последний файл изменён. Проверьте проект.")
            return web.json_response({"id":item["id"],"show_video":project_groups(c.db)[0][item["id"]]})
    if c.pool:
        action=body["action"]
        if action in {"start","consult","retry","revise","record","record_reel","replace_site_brief"}:
            prior=next(c.lineage(body["id"]),None) if action not in {"start","consult"} else None
            mode=(prior or {}).get("mode",body.get("mode","Swarm"))
            lane=c.pool.available_lane(mode,prior)
            if lane is None:
                if action in {"start","consult"} and not body.get("memory"):
                    selected=body["roles"].split("|") if action=="consult" else []
                    return web.json_response({"id":c.enqueue(body["task"],mode,selected=selected)})
                raise ValueError("Проект занят или нет свободного исполнителя. Правки сохранены в поле.")
            c=lane
        else:
            c=c.pool.by_id(body.get("id")) or c
    if body["action"] in {"pause", "resume", "edit"} or (
        body["action"] == "stop" and "control" in body
    ):
        live = c.r
        if (body.get("id") != live.get("id") or not live.get("id")
                or body.get("control") != live.get("control_id", live["id"])
                or live["state"] not in {"Работа", "Пауза"}):
            raise ValueError("Задача уже изменилась. Обновите состояние офиса.")
        if "slot" in body:
            pinned_run(c, body["id"], body["slot"], body["role"])
    elif body["action"] in {"approve","stop"}:
        # A stale queue card must never stop work that has since resumed, or
        # approve a replaced plan. Read the persisted row even if both lanes moved on.
        row=next(c.lineage(body["id"]),{})
        token=body.get("question")
        matches=token and token==waiting_token(row)
        if not matches and row.get("state")=="Вопрос":
            matches=any(item["id"]==token for item in row.get("team_questions",[]))
        if not matches:
            raise ValueError("Этот этап уже завершён. Откройте актуальную очередь.")
        c.respond(body["action"],body["id"],"")
        return web.json_response({"id":body["id"]})
    if body["action"] == "reply_desk":
        run, i = pinned_run(c, body["id"], body["slot"], body["role"])
        q = work_question(run, i)
        if not q or q["token"] != body.get("question"):
            raise ValueError("Этот вопрос уже закрыт.")
        if run.get("team_questions"):
            c.reply_worker(run["id"], q["token"], body["note"])
        else:
            c.respond("reply", run["id"], body["note"])
        return web.json_response({"id": run["id"]})
    elif body["action"] == "revise":
        c.revise(
            body["id"],
            body["note"],
            json.loads(body["changes"]) if "changes" in body else None,
            expected_base=body.get("base_id"),
        )
    elif body["action"] == "replace_site_brief":
        c.replace_site_brief(body["id"], body["note"])
    elif body["action"] == "retry":
        c.retry(body["id"])
    elif body["action"] in ("record","record_reel"):
        key = body["id"]
        row = next(c.lineage(key), None) if re.fullmatch("[a-f0-9]{32}", key) else None
        if not row or not row.get("artifact"):
            raise ValueError("Откройте готовый проект.")
        workspace = row.get("workspace") or {}
        if (row.get("kind")=="site" and row.get("state") in ("Готово","Макет готов")
                and row.get("project",{}).get("layout")=="страницы"):
            await asyncio.to_thread(verify_base, c.output, row)
            title = row["project"]["title"]
        elif workspace.get("type")=="interactive" or workspace.get("settings", {}).get("layout")=="reader":
            await asyncio.to_thread(verify_saved, c.output, row)
            title = workspace.get("title") or workspace["settings"]["brand"]
        else:
            raise ValueError("Для этого типа экрана нет сценария записи.")
        command = "Сними рилс о проекте «" if body["action"]=="record_reel" else "Сними видеообзор проекта «"
        c.start(
            command + title + "» с озвучкой",
            body.get("mode", "Swarm"),
        )
        c.r["film_base"] = key
        c.event(0, "Выбрана версия " + key[:8])
    elif body["action"] in ("read_profile", "edit_profile"):
        if body["action"] == "edit_profile":
            if c.pool.active() if c.pool else c.occupied():
                raise ValueError(
                    "Дождитесь конца активной задачи, чтобы сохранить профиль."
                )
            data = c.office.customize(body["role"], body)
        else:
            data = c.office.settings(body["role"])
        return web.json_response(data, headers={"Cache-Control": "no-store"})
    elif body["action"] == "review_export":
        from chief import review_export
        key=body["id"]
        row=c.db.execute("SELECT body FROM runs WHERE id=?",(key,)).fetchone()
        if not row or not re.fullmatch("[a-f0-9]{32}",key):
            raise ValueError("Экспорт не найден.")
        run=json.loads(row[0])
        if run.get("id")!=key:
            raise ValueError("Неверная версия.")
        await asyncio.to_thread(review_export,c.output,run,body)
        with c.db:
            # Compare the original row after file verification. A concurrent
            # decision or subsequent edit must never be overwritten.
            if not c.db.execute("UPDATE runs SET body=? WHERE id=? AND body=?",
                (json.dumps(run,ensure_ascii=False),key,row[0])).rowcount:
                raise ValueError("Версия изменилась. Откройте её заново.")
        for lane in (c.pool.lanes if c.pool else [c]):
            if lane.r.get("id")==key:
                lane.r=run
        return web.json_response({"state":run["state"]})
    elif body["action"] == "toggle_rule":
        c.rules.toggle(body["topic"],body["family"],body["enabled"])
        return web.json_response(c.rules.status(),headers={"Cache-Control":"no-store"})
    elif body["action"] == "coach":
        return web.json_response(
            {"note": c.office.coach(body["role"], body.get("note"))},
            headers={"Cache-Control": "no-store"},
        )
    elif body["action"] == "rate":
        votes = c.office.rate(body["id"], body["role"], int(body["vote"]))
        if c.r.get("id") == body["id"]:
            c.r["ratings"] = votes
        return web.json_response({"ratings": votes})
    elif body["action"] == "recruit":
        departments = [d["id"] for d in c.office.roster()["departments"]]
        if body["department"] not in departments:
            raise ValueError("Выберите отдел.")
        employee, new = c.office.create(
            body["role"], departments.index(body["department"]), "manual"
        )
        return web.json_response({"person": employee.profile(), "new": new})
    elif body["action"] == "enqueue":
        selected = body["roles"].split("|") if body.get("roles") else []
        run_id = c.enqueue(body["task"], body["mode"], selected=selected)
        return web.json_response({"id": run_id})
    elif body["action"] == "consult":
        c.start(
            body["task"],
            body["mode"],
            body.get("memory", ""),
            selected=body["roles"].split("|"),
        )
    elif body["action"] == "reply_worker":
        c.reply_worker(body["id"], body["question"], body["note"])
        return web.json_response({"id":body["id"]})
    elif body["action"] == "reply":
        row=next(c.lineage(body["id"]),{})
        # Older import clients sent just the ID. Accept only the first question
        # when there is no other open question anywhere in the office.
        first=("question" not in body and not row.get("answers") and
               not any(x["state"]=="Вопрос" and x["id"]!=body["id"] for x in c.waiting()))
        if (row.get("state")!="Вопрос" or row.get("team_questions") or
                (not first and body.get("question")!=waiting_token(row))):
            raise ValueError("Этот вопрос уже закрыт. Проверьте текущий вопрос.")
        c.respond("reply",body["id"],body.get("note",""))
        return web.json_response({"id":body["id"]})
    elif body["action"] == "start":
        c.start(body["task"], body["mode"], body.get("memory", ""))
    else:
        await c.control(body["action"], body["id"], body.get("note", ""))
    return web.json_response({"id": c.r["id"]})


async def export_lesson(req):
    key = req.match_info["key"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise web.HTTPNotFound()
    c = req.app[CORE]
    row = c.db.execute("SELECT body FROM runs WHERE id=?", (key,)).fetchone()
    item = json.loads(row[0]) if row else {}
    if (
        item.get("id") != key
        or item.get("kind") != "lessons"
        or item.get("state") != "Готово"
        or not item.get("source_hash")
        or not await asyncio.to_thread(verified_file, c.output, item)
    ):
        raise web.HTTPNotFound()
    rows = lesson_rows(item["sheet"])
    index = req.match_info.get("number")
    headers = {"Cache-Control": "no-store"}
    audience = req.match_info.get("audience")
    student = audience == "student"
    if audience and index is None:
        data = await asyncio.to_thread(lesson_bundle, rows, student=student)
        headers["Content-Disposition"] = (
            f'attachment; filename="Lessons-{audience}-{key[:8]}.zip"'
        )
        return web.Response(body=data, headers=headers, content_type="application/zip")
    if index is None:
        return web.json_response(
            [f"{r[0]} класс · {r[1]} · {r[2]}" for r in rows], headers=headers
        )
    if not re.fullmatch("[1-9]|1[0-2]", index) or int(index) > len(rows):
        raise web.HTTPNotFound()
    data = await asyncio.to_thread(lesson_pptx, rows[int(index) - 1], student=student)
    prefix = audience.title() if audience else "Lesson"
    headers["Content-Disposition"] = (
        f'attachment; filename="{prefix}-{index}-{key[:8]}.pptx"'
    )
    return web.Response(
        body=data,
        headers=headers,
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )


async def export_book(req):
    key = req.match_info["key"]
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise web.HTTPNotFound()
    c = req.app[CORE]
    record = next(c.lineage(key), None)
    if (
        not record
        or record["state"] != "Готово"
        or record.get("kind") != "ledger"
        or record.get("book") != key + ".xlsx"
    ):
        raise web.HTTPNotFound()
    path = c.output / record["book"]
    if not path.is_file() or path.is_symlink():
        raise web.HTTPNotFound()
    data = await asyncio.to_thread(path.read_bytes)
    if (
        not data.startswith(b"PK\x03\x04")
        or record.get("book_hash") != hashlib.sha256(data).hexdigest()
        or (await live_run(c.output,record)).get("export_kind")!="xlsx"
    ):
        raise web.HTTPConflict(text="Книга изменилась после проверки.")
    return web.Response(
        body=data,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="Lumo-{key[:8]}.xlsx"',
        },
    )


async def export_site(req):
    key = req.match_info["key"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise web.HTTPNotFound()
    c = req.app[CORE]
    row = c.db.execute("SELECT body FROM runs WHERE id=?", (key,)).fetchone()
    item = json.loads(row[0]) if row else {}
    if item.get("id")==key and (item.get("edit_pack") or item.get("workspace")):
        view=await live_run(c.output,item)
        if view.get("export_kind") not in {"zip","editing"}:
            raise ValueError("Архив не прошёл проверку для этой версии.")
        if view.get("unavailable"):
            # Only the archived bytes recorded at acceptance can be recovered
            # separately. Editing still calls verify_saved on the complete pair.
            _,name,digest=companion(item)
            archive=c.output/name
            await asyncio.to_thread(chief.checked,archive,digest)
            return web.FileResponse(archive,headers={"Cache-Control":"no-store","Content-Type":"application/zip",
                "Content-Disposition":f'attachment; filename="Lumo-{key[:8]}.zip"'})
    pending=item.get("state")=="На проверке" and item.get("review_pending")
    if item.get("id")==key and item.get("edit_pack") and (item.get("state")=="Готово" or pending):
        from chief import checked
        bundle=item["edit_pack"]
        if (bundle.get("name")!=key+".editing.zip" or not bundle.get("sha256")
                or not (item.get("supervision",{}).get("accepted") or pending)
                or not await asyncio.to_thread(verified_file,c.output,item)):
            raise ValueError("Не удалось проверить версию ролика.")
        archive=c.output/(key+".editing.zip")
        await asyncio.to_thread(checked,archive,bundle["sha256"])
        return web.FileResponse(archive,headers={"Cache-Control":"no-store","Content-Type":"application/zip",
                                "Content-Disposition":f'attachment; filename="Lumo-Edit-{key[:8]}.zip"'})
    if item.get("id") == key and item.get("workspace") and item.get("artifact"):
        archive = await asyncio.to_thread(verify_saved, c.output, item)
        return web.FileResponse(
            archive,
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="Lumo-{key[:8]}.zip"',
                "Content-Type": "application/zip",
            },
        )
    if (
        item.get("id") != key
        or item.get("kind") != "site"
        or item.get("state") not in ("Готово", "Макет готов")
        or not item.get("project")
        or item["project"].get("layout") != "страницы"
    ):
        raise web.HTTPNotFound()

    def build_archive():
        verify_base(c.output, item)
        return site_archive(item["project"])

    return web.Response(
        body=await asyncio.to_thread(build_archive),
        content_type="application/zip",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="Lumio-{key[:8]}.zip"',
        },
    )


async def pending_app(req):
    key = req.match_info["key"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise web.HTTPNotFound()
    c = req.app[CORE]
    r = next(c.lineage(key), None)
    if not r or r.get("id") != key or not r.get("local_draft"):
        raise web.HTTPNotFound()

    def load():
        checked_draft(c.output, r)
        path = draft_folder(c.output) / (key + ".html")
        page = path.read_bytes()
        if path.is_symlink() or hashlib.sha256(page).hexdigest() != r["local_draft"]["source_hash"]:
            raise ValueError()
        return page

    try:
        page = await asyncio.to_thread(load)
    except (ValueError, KeyError, TypeError, OSError):
        raise web.HTTPConflict(text="Черновик изменился или недоступен.")
    return web.Response(body=page, content_type="text/html", charset="utf-8", headers={
        "Cache-Control":"no-store", "Content-Security-Policy":APP_POLICY,
        "X-Content-Type-Options":"nosniff",
    })


async def result(req):
    name = req.match_info["name"]
    if not re.fullmatch(
        r"[a-f0-9]{32}(?:\.mp4|\.html|(?:-mobile|-view-\d{1,24})?\.jpg)", name
    ):
        raise web.HTTPNotFound()
    path = req.app[CORE].output / name
    if not path.is_file() or path.is_symlink():
        raise web.HTTPNotFound()
    policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; media-src blob:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    if name.endswith((".html",".mp4")):
        row=req.app[CORE].db.execute("""SELECT json_extract(body,'$.kind'),
            json_extract(body,'$.artifact'),json_extract(body,'$.source_hash')
            FROM runs WHERE id=?""",(path.stem,)).fetchone()
        if row:
            kind,artifact,digest=row
            if digest and (artifact!=name or not await asyncio.to_thread(matches_file,path,digest)):
                raise web.HTTPConflict(text="Файл изменился после проверки. Откройте проект заново.")
            if kind=="interactive" and name.endswith(".html"):
                if artifact!=name:
                    raise web.HTTPNotFound()
                policy = APP_POLICY
    return web.FileResponse(
        path,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": policy,
        },
    )


async def preview_staff(req):
    body = await req.json()
    if not isinstance(body, dict) or not all(isinstance(v, str) for v in body.values()):
        raise ValueError("Неверная команда")
    selected = body["roles"].split("|") if body.get("roles") else []
    result = team_preview(req.app[CORE], body["task"], body["mode"], selected,
                          quota=req.app[STATS].get("quota"))
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def directory(req):
    return web.json_response(
        req.app[CORE].office.roster(), headers={"Cache-Control": "no-store"}
    )


async def profiles(req):
    return web.json_response(
        [
            {k: e[k] for k in ("role", "skill", "available")}
            for e in req.app[CORE].office.roster()["people"]
        ]
    )


async def capacity(req):
    c=req.app[CORE]
    if req.method=="POST":
        if c.pool.active() if c.pool else c.occupied():
            raise ValueError("Обновить навыки можно после завершения текущей задачи.")
        if await req.json()!={"action":"refresh"}:
            raise ValueError("Выберите обновление локальных навыков.")
        c.office.refresh_skills()
    people=c.office.roster()["people"]
    active={}
    for lane in c.pool.lanes if c.pool else (c,):
        for slot,a in enumerate(lane.r.get("agents",[])):
            paused=lane.r.get("state")=="Пауза" and slot in lane.r.get("paused_slots",[])
            waiting=bool(a.get("waiting_model") and lane.r.get("state")=="Работа")
            if paused or waiting or (a.get("active") and lane.r["state"]=="Работа"):
                role=a["role"]
                job=dict(id=lane.r["id"],slot=slot,role=role,paused=paused,
                         waiting_model=waiting,project=lane.r["task"][:125],
                         task=a.get("job",a["status"]) if waiting or paused else a["status"],
                         engine=a.get("engine",""),criterion=a.get("criterion",""))
                active.setdefault(role,[]).append(job)
    for jobs in active.values():
        jobs.sort(key=lambda j:(j["paused"],j["waiting_model"]))
    if c.engines:
        await c.engines.refresh()
    return web.json_response(dict(
        people=[{**p,"current":jobs[0] if jobs else None,"assignments":jobs}
                for p in people for jobs in [active.get(p["role"],[])]],
        rules=c.rules.status(),
        local=c.engines.status if c.engines else None,
        tools=dict(wan=wan_office.installed(),wan_active=wan_office.LOCK.locked(),markitdown=document_import.available(),capcut=any((folder/"CapCut.app").is_dir()
                   for folder in (Path("/Applications"),Path.home()/"Applications"))),
        supervisor=c.r.get("supervision"),pending=len(c.waiting())
    ),headers={"Cache-Control":"no-store"})


async def history(req):
    return web.json_response(req.app[CORE].history())


def file_identity(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or not info.st_size:
        raise ValueError("Нет обычного файла результата.")
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns


@lru_cache(maxsize=256)
def digest_for_version(path,identity):
    # Live updates arrive four times per second. Read each unchanged file once.
    digest=chief.fingerprint(path)
    if file_identity(path)!=identity:
        raise ValueError("Файл изменился во время проверки.")
    return digest


def matches_file(path,digest,size=None):
    try:
        identity=file_identity(path)
        return (not path.parent.is_symlink() and (size is None or size==identity[2])
                and digest_for_version(path,identity)==digest)
    except (OSError,ValueError):
        return False


def intact_receipt(folder,key,name,digest,files):
    if (not re.fullmatch("[a-f0-9]{32}",key) or name not in (key+".html",key+".mp4")
            or not digest or not isinstance(files,list) or not files):
        return False
    for i,record in enumerate(files):
        if not isinstance(record,dict) or not isinstance(record.get("bytes"),int):
            return False
        member=record.get("name")
        if i==0:
            if member!=name or record.get("sha256")!=digest:
                return False
        elif member not in (key+".xlsx",key+".zip",key+".editing.zip"):
            return False
        if not matches_file(folder/member,record.get("sha256"),record["bytes"]):
            return False
    return True


async def latest_delivery(c):
    """Use acceptance order across all lanes, including completed runs before restart."""
    cursor=c.db.execute("""SELECT id,json_extract(body,'$.artifact'),json_extract(body,'$.source_hash'),
            json_extract(body,'$.state'),substr(json_extract(body,'$.task'),1,160),
            json_extract(body,'$.supervision.files'),json_extract(body,'$.supervision.reviewed_hash')
        FROM runs WHERE json_extract(body,'$.supervision.accepted')=1
            AND json_extract(body,'$.supervision.checked_at')>0
            AND json_extract(body,'$.id')=id
            AND NOT coalesce(json_extract(body,'$.review_pending'),0)
        ORDER BY json_extract(body,'$.supervision.checked_at') DESC,id DESC""")
    try:
        for key,name,digest,state,task,files,reviewed in cursor:
            if not isinstance(name,str) or not isinstance(task,str) or state not in chief.DELIVERIES or state=="Черновик":
                continue
            if name.endswith(".mp4") and (state!="Готово" or reviewed!=digest):
                continue
            if not isinstance(files,str) or not files.startswith("["):
                continue
            if await asyncio.to_thread(intact_receipt,c.output,key,name,digest,json.loads(files)):
                return dict(id=key,artifact=name,state=state,task=task)
    finally:
        cursor.close()


def companion(run):
    """Only stored exports. Site and lesson downloads are built on demand."""
    key=run["id"]
    if run.get("book") and run.get("kind")=="ledger":
        name=key+".xlsx"
        return "xlsx",name,run.get("book_hash") if run["book"]==name else None
    if pack:=run.get("edit_pack"):
        name=key+".editing.zip"
        return "editing",name,pack.get("sha256") if pack.get("name")==name else None
    if workspace:=run.get("workspace"):
        return "zip",key+".zip",workspace.get("archive_hash")


def file_view(folder,run):
    """Check each saved component independently. Never change the project or its receipt."""
    name=run.get("artifact")
    key=run.get("id","")
    if not name or not re.fullmatch("[a-f0-9]{32}",key):
        return run
    out=dict(run)
    issues=[]
    team=run.get("supervision") or {}
    files=team.get("files") or []
    def valid(member,digest):
        if not digest:
            return False
        if not files:
            return matches_file(folder/member,digest)
        record=next((x for x in files if isinstance(x,dict) and x.get("name")==member),None)
        return bool(record and record.get("sha256")==digest and isinstance(record.get("bytes"),int)
                    and matches_file(folder/member,digest,record["bytes"]))
    primary=(name in (key+".html",key+".mp4") and
             (valid(name,run.get("source_hash")) if files or run.get("source_hash")
              else verified_file(folder,run)))
    if not primary:
        out.pop("artifact",None)
        out["unavailable"]=True
        issues.append(("MP4" if name.endswith(".mp4") else "HTML")+" отсутствует или изменён.")
    if extra:=companion(run):
        kind,member,digest=extra
        out["export_kind"]=None
        # A separate download without the main file requires a matching receipt.
        eligible=bool(primary or (files and (team.get("accepted") or run.get("review_pending"))))
        if kind=="editing":
            eligible=eligible and ((run.get("state")=="Готово" and team.get("accepted")) or
                                    (run.get("state")=="На проверке" and run.get("review_pending")))
        if kind=="xlsx":
            eligible=eligible and run.get("state")=="Готово"
        if not valid(member,digest):
            issues.append(("XLSX" if kind=="xlsx" else "ZIP")+" отсутствует или изменён.")
        elif eligible:
            out["export_kind"]=kind
        if not out["export_kind"]:
            out.pop("book",None)
            out.pop("edit_pack",None)
    if issues:
        out["file_issues"]=issues
    return out


async def live_run(folder,run):
    if not run.get("artifact"):
        return run
    return await asyncio.to_thread(file_view,folder,dict(run))


def verified_file(folder, item):
    name = item.get("artifact")
    if name not in (item["id"] + ".html", item["id"] + ".mp4"):
        return None
    path = folder / name
    try:
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            return None
        if item.get("source_hash"):
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != item["source_hash"]:
                    return None
    except OSError:
        return None
    return name


def normalized(value):
    return unicodedata.normalize("NFC", value).casefold().replace("ё", "е")


def project_groups(db):
    """Index the version graph once, including retries, missing parents and old branches."""
    rows = db.execute("""SELECT id,coalesce(json_extract(body,'$.retry_of'),json_extract(body,'$.parent')),
                stamp,json_extract(body,'$.state'),coalesce(json_extract(body,'$.revision'),json_extract(body,'$.edit_request'),json_extract(body,'$.task'))
                FROM runs ORDER BY stamp DESC,id DESC""").fetchall()
    parents = {key: parent for key, parent, *_ in rows}
    roots = {}
    groups = {}
    for key in parents:
        path = {}
        node = key
        while node in parents and node not in roots and node not in path:
            path[node] = len(path)
            node = parents[node]
        if node in roots:
            root = roots[node]
        elif node in path:
            root = min(list(path)[path[node] :])
        else:
            root = next(reversed(path))
        for member in path:
            roots[member] = root
    ancestors = set(parents.values())
    for key, _, stamp, state, note in rows:
        group = groups.setdefault(roots[key], {"depth": 0, "branches": []})
        group["depth"] += 1
        if key not in ancestors:
            group["branches"].append(
                {"id": key, "stamp": stamp, "state": state, "note": (note or "")[:110]}
            )
    return roots, groups


def project_index(db, selected, checks=None):
    """Keep independent projects separate even when their titles or tasks match."""
    roots, groups = project_groups(db)
    if selected and selected not in roots:
        raise web.HTTPNotFound()
    root = roots.get(selected)
    overview = {}
    versions = []
    for key, stamp, state, title, task, proposal in db.execute("""
        SELECT id, stamp, json_extract(body,'$.state'),
            coalesce(json_extract(body,'$.project.title'),json_extract(body,'$.workspace.title'),
                     json_extract(body,'$.workspace.settings.brand')),
            substr(json_extract(body,'$.task'),1,161),json_type(body,'$.rejected_edit')='object'
        FROM runs ORDER BY stamp DESC,id DESC"""):
        family = roots[key]
        if root and family != root:
            continue
        if family not in overview:
            overview[family] = dict(id=family, latest=key, state=state, stamp=stamp,
                                    title='', task='', count=groups[family]['depth'], needs=0)
        info = overview[family]
        if key == family:
            info['task'] = (task[:160].rstrip()+'…' if task and len(task)>160 else task or '')
        if not info['title'] and title:
            info['title'] = title
        decision = state in ('Вопрос','Подтверждение')
        proposed = bool(proposal and state=='Нужна доработка')
        if decision:
            info['needs'] += 1
        if not root:
            continue
        item = json.loads(db.execute('SELECT body FROM runs WHERE id=?',(key,)).fetchone()[0])
        if item.get('id') != key:
            raise web.HTTPConflict(text='Версия не совпадает с проектом.')
        entry = {k:item[k] for k in ('id','stamp','state','kind','artifact','source_hash','book',
                                      'plan','question','asked_by','team_questions','done','total','review_pending',
                                      'owner_return','external_video') if k in item}
        entry['parent'] = item.get('retry_of') or item.get('parent')
        label = item.get('revision') or item.get('edit_request') or item.get('task') or ''
        if not isinstance(label,str):
            label = task or ''
        entry['label'] = label[:220].rstrip()+'…' if len(label)>220 else label
        if key == family:
            info['brief'] = item.get('task') or ''
        entry['project'] = dict(layout=(item.get('project') or {}).get('layout'))
        entry['edit_pack'] = bool(item.get('edit_pack'))
        if checks is not None and item.get("artifact"):
            # Keep large histories, agent replies and workspace sources out of the batch.
            info={k:item[k] for k in ("id","kind","state","artifact","source_hash","book",
                  "book_hash","edit_pack","review_pending") if k in item}
            receipt=item.get("supervision") or {}
            info["supervision"]={k:receipt.get(k) for k in ("accepted","files")}
            if item.get("workspace"):
                info["workspace"]={"archive_hash":item["workspace"].get("archive_hash")}
            checks.append((entry,info))
        entry['active'] = [a['role'] for a in item.get('agents',[]) if a.get('active')]
        if proposed:
            edit = item['rejected_edit']
            entry['proposal'] = {field:edit.get(field) for field in ('original','candidate','reason')}
        versions.append(entry)
    for info in overview.values():
        info['title'] = info['title'] or info['task'] or 'Без названия'
    if root:
        return dict(project=overview[root], versions=versions)
    return dict(items=list(overview.values()))


async def project_board(req):
    office = req.app[CORE]
    key = req.match_info.get('key')
    if key is not None and not re.fullmatch('[a-f0-9]{32}',key):
        raise web.HTTPNotFound()
    checks=[]
    data = project_index(office.db,key,checks)
    def verify():
        for item in data.get('versions',[]):
            item.pop('source_hash',None)
        for entry,original in checks:
            view=file_view(office.output,original)
            for field in ("artifact","book","export_kind","file_issues","unavailable"):
                if field in view:entry[field]=view[field]
                else:entry.pop(field,None)
            entry["edit_pack"]=bool(view.get("edit_pack"))
    if key:
        await asyncio.to_thread(verify)
    return web.json_response(data,headers={'Cache-Control':'no-store'})


async def watch_record(req):
    from office_record import personal_record

    key = req.match_info["key"]
    c = req.app[CORE]
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise web.HTTPNotFound()
    item = next(c.lineage(key), None)
    if (
        not item
        or item.get("id") != key
        or not item.get("spans")
        or not item.get("events")
        or not item.get("agents")
    ):
        raise web.HTTPNotFound(text="Нет записи этого запуска.")
    if item.get("state") in ("В очереди", "Работа", "Пауза"):
        raise web.HTTPConflict(text="Этот запуск ещё идёт. Откройте весь офис.")
    html = await asyncio.to_thread(personal_record, item, c.office.roster(), c.output)
    return web.Response(
        text=html,
        content_type="text/html",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'",
        },
    )


async def run_detail(req):
    c = req.app[CORE]
    key = req.match_info["key"]
    row = c.db.execute("SELECT body FROM runs WHERE id=?", (key,)).fetchone()
    if not row:
        raise web.HTTPNotFound()
    item = json.loads(row[0])
    if item.get("id") != key:
        raise web.HTTPNotFound()
    item=await live_run(c.output,item)
    if item.get("review_pending"):
        from scene_request import evidence
        item["required_evidence"]=evidence(item)
    return web.json_response(item, headers={"Cache-Control": "no-store"})


async def search(req):
    c = req.app[CORE]
    body = await req.json()
    if not isinstance(body, dict):
        raise TypeError("Неверный запрос")
    query = body.get("query", "")
    category = body.get("category", "all")
    page = body.get("page", 0)
    kinds = {
        "all": None,
        "projects": None,
        "files": None,
        "thoughts": None,
        "text": {"text"},
        "sites": {"site", "reef", "lessons", "source_site"},
        "games": {"pairs", "birds", "game_request"},
        "ledger": {"ledger"},
        "video": {"video"},
        "paper": {"paper"},
    }
    if (
        not isinstance(query, str)
        or len(query) > 160
        or not isinstance(category, str)
        or category not in kinds
        or type(page) is not int
        or page < 0
    ):
        raise ValueError("Проверьте параметры поиска")
    terms = set(normalized(query).split())
    size = 15
    skip = page * size
    items = []
    roots = set()
    if category == "projects":
        index, groups = project_groups(c.db)
    rows = c.db.execute("""SELECT id,json_extract(body,'$.task'),json_extract(body,'$.result'),
        json_extract(body,'$.project'),json_extract(body,'$.state'),json_extract(body,'$.kind'),
        json_extract(body,'$.artifact'),json_extract(body,'$.note_id')
        FROM runs ORDER BY stamp DESC,id DESC""")
    for n, (key, task, result_text, project, state, kind, artifact, note) in enumerate(
        rows
    ):
        if n % 128 == 0:
            await asyncio.sleep(0)
        if kinds[category] and (kind or "text") not in kinds[category]:
            continue
        if category == "thoughts" and not note or category == "files" and not artifact:
            continue
        if terms:
            content = " ".join([task or "", result_text or "", state or ""])
            if project:
                content += " " + " ".join(
                    str(value) for value in json.loads(project).values()
                )
            haystack = normalized(content)
            if not all(word in haystack for word in terms):
                continue
        if category == "projects":
            root = index.get(key)
            if not root or root in roots:
                continue
            roots.add(root)
        if skip and category != "files":
            skip -= 1
            continue
        row = c.db.execute("SELECT body FROM runs WHERE id=?", (key,)).fetchone()
        if not row:
            continue
        item = json.loads(row[0])
        if category == "projects":
            item.update(groups[root])
        item=await live_run(c.output,item)
        if category == "files" and not (item.get("artifact") or item.get("export_kind")):
            continue
        if skip:
            skip -= 1
            continue
        if item["state"] in ("Прервано", "Ошибка", "Нужна доработка"):
            item["newer"] = bool(
                c.db.execute(
                    "SELECT 1 FROM runs WHERE json_extract(body,'$.retry_of')=? OR json_extract(body,'$.parent')=? LIMIT 1",
                    (key, key),
                ).fetchone()
            )
        items.append(item)
        if len(items) > size:
            break
    return web.json_response(
        {"items": items[:size], "more": len(items) > size},
        headers={"Cache-Control": "no-store"},
    )


async def versions(req):
    # Follow the selected branch even if its parent is outside recent history.
    c = req.app[CORE]
    key = req.match_info["key"]

    def describe(run, parent):
        step = branch_step(run, parent)
        if run.get("kind") == "lessons":
            step["text"] = "Каталог уроков"
            step["answers"] = [[q, "Таблица уроков"] for q, _ in step["answers"]]
        step["question"] = run.get("question", "")
        return step

    newer = None
    chain = []
    seen = set()
    while key and key not in seen and re.fullmatch("[a-f0-9]{32}", key):
        seen.add(key)
        row = c.db.execute("SELECT body FROM runs WHERE id=?", (key,)).fetchone()
        if not row:
            break
        item = json.loads(row[0])
        if item.get("id") != key:
            break
        if newer:
            chain[-1]["step"] = describe(newer, item)
        newer = item
        view=await live_run(c.output,item)
        file=view.get("artifact")
        lesson_data = None
        if file and item.get("kind") == "lessons" and item.get("sheet"):
            try:
                lesson_data = [cells for _, cells in lesson_fields(item["sheet"])]
            except ValueError:
                pass
        chain.append(
            {
                "id": key,
                "stamp": item["stamp"],
                "lessons": lesson_data,
                "instruction": (
                    f"Уроков · {len(lesson_data)}" if lesson_data else "Каталог уроков"
                )
                if item.get("kind") == "lessons"
                else item.get("revision")
                or item.get("edit_request")
                or (
                    json.dumps(item["changes"], ensure_ascii=False)
                    if item.get("changes")
                    else item.get("task", "")
                ),
                "state": item["state"],
                "artifact": file,
                **{k:view[k] for k in ("export_kind","file_issues","book") if k in view},
                "unavailable": bool(item.get("artifact") and not file),
                "kind": item.get("kind", "text"),
                "project": item.get("project") if file else None,
                "structured": bool(item.get("project") and item.get("artifact")),
                "result": item.get("result", "")
                if item.get("kind", "text") in ("text", "ledger")
                and (file or (item["state"] == "Готово" and not item.get("artifact")))
                else "",
            }
        )
        key = item.get("retry_of") or item.get("parent")
    if not chain:
        raise web.HTTPNotFound()
    chain[-1]["step"] = describe(newer, None)
    if key:
        chain[-1]["incomplete"] = True
    return web.json_response(chain, headers={"Cache-Control": "no-store"})


async def office(req):
    return web.json_response(office_tasks())


async def public_sources(req):
    """Local source picker. Only explicit refresh actions may trigger a request."""
    catalog = req.app[CORE].library
    if req.method == "POST":
        data = await req.json()
        if not isinstance(data, dict) or set(data) != {"key"}:
            raise ValueError("Выберите источник в библиотеке.")
        return web.json_response(await catalog.get(data["key"], manual=True))
    return web.json_response(catalog.index(), headers={"Cache-Control":"no-store"})


DESK = web.AppKey("newsroom", radar.Desk)

async def news(req):
    desk=req.app[DESK]
    if req.method=="POST":
        await desk.refresh(True)
    return web.json_response(desk.public(),headers={"Cache-Control":"no-store"})

async def news_film(req):
    from urllib.parse import unquote
    desk=req.app[DESK]
    if desk.movie.locked():raise ValueError("Дождитесь разбора предыдущего ролика.")
    if not req.content_length or req.content_length>256*1024**2 or req.headers.get("Content-Encoding"):
        raise ValueError("Нужен непустой MP4 до 256 МБ.")
    name=unquote(req.headers.get("X-Clip","Видео")[:600])
    async with desk.movie, asyncio.timeout(240):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"clip.mp4"
            with path.open("xb") as f:
                async for part in req.content.iter_chunked(262144):
                    f.write(part)
            if path.stat().st_size!=req.content_length:raise ValueError("Загрузка прервалась.")
            return web.json_response(await desk.film(path,name))

CORE = web.AppKey("core", Core)
STATS = web.AppKey("stats", dict)
IMPORT_LOCK = web.AppKey("document_import_lock", asyncio.Lock)


def read_quota(folder):
    try:
        data = json.loads((folder / "quota.json").read_text())
        now = time.time()
        checked = data["checked"]
        if not 0 <= now - checked < 2400:
            return None
        result = {"checked": checked, "allowed": data["allowed"] is True}
        for key in ("primary", "secondary"):
            remaining, reset = data[key]
            if (
                type(remaining) is not int
                or not 0 <= remaining <= 100
                or type(reset) is not int
                or reset <= now
            ):
                return None
            result[key] = [remaining, reset]
        return result
    except (OSError, ValueError, TypeError, KeyError):
        return None


async def lifecycle(app):
    async def monitor():
        while True:
            app[STATS].update(metrics())
            app[STATS]["quota"] = read_quota(app[CORE].output.parent)
            try:
                if app[CORE].output == OUT:
                    skipped = poll(app[CORE])
                    if skipped is not None:
                        app[STATS]["skipped_notes"] = skipped
                else:
                    app[CORE].dispatch()
                app[STATS]["inbox"] = True
            except (sqlite3.Error, ValueError, OSError):
                app[STATS]["inbox"] = False
            await asyncio.sleep(1)

    async def engines():
        while app[CORE].engines:
            await app[CORE].engines.refresh()
            await asyncio.sleep(15)

    desk = asyncio.create_task(app[DESK].loop()) if app[CORE].output == OUT else None
    probe = asyncio.create_task(engines())
    t = asyncio.create_task(monitor())
    yield
    if desk:
        desk.cancel()
        await asyncio.gather(desk,return_exceptions=True)
    probe.cancel()
    await asyncio.gather(probe, return_exceptions=True)
    c = app[CORE]
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    if c.pool:
        await c.pool.close()
    else:
        await c.shutdown()
    c.close()


def build(core, *, parallel_projects=False):
    if parallel_projects:
        Dispatch(core,lambda: metrics()["parallel"])
    app = web.Application(middlewares=[local], client_max_size=150000)
    app[CORE] = core
    app[DESK] = radar.Desk(core)
    app[STATS] = metrics()
    app[IMPORT_LOCK] = asyncio.Lock()
    app.cleanup_ctx.append(lifecycle)
    app.add_routes(
        [
            web.get("/", panel),
            web.get("/radar",news),
            web.post("/radar",news),
            web.post("/radar/film",news_film),
            web.get("/room.js", room_asset),
            web.get("/live", stream),
            web.get("/island", island),
            web.get("/workstation/{key}/{slot}", workstation),
            web.post("/command", command),
            web.post("/replacement/{key}", replacement),
            web.post("/draft-preview", draft_preview),
            web.post("/source-preview", source_preview),
            web.post("/read-document", document_text),
            web.get("/capacity", capacity),
            web.post("/capacity", capacity),
            web.post("/lesson-fields", lesson_editor),
            web.post("/lesson-preview", lesson_preview),
            web.get("/history", history),
            web.get("/projects", project_board),
            web.get("/projects/{key}", project_board),
            web.post("/search", search),
            web.get("/versions/{key}", versions),
            web.get("/runs/{key}", run_detail),
            web.get("/watch/{key}", watch_record),
            web.get("/office", office),
            web.get("/sources", public_sources),
            web.post("/sources", public_sources),
            web.get("/profiles", profiles),
            web.get("/staff", directory),
            web.post("/staff/preview", preview_staff),
            web.get("/result/{name}", result),
            web.get("/local-draft/{key}", pending_app),
            web.get("/export/{key}.zip", export_site),
            web.get("/books/{key}.xlsx", export_book),
            web.get("/lessons/{key}", export_lesson),
            web.get("/lessons/{key}/{audience:student|teacher}/all.zip", export_lesson),
            web.get(
                "/lessons/{key}/{audience:student|teacher}/{number}.pptx", export_lesson
            ),
            web.get("/lessons/{key}/{number}.pptx", export_lesson),
        ]
    )
    return app


if __name__ == "__main__":
    import fcntl

    os.umask(0o077)
    data = Path.home() / "Library/Application Support/Lumo Live"
    data.mkdir(exist_ok=True)
    lock = (data / "service.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    web.run_app(
        build(Core(data / "lumo.sqlite", interactive_offers=True),parallel_projects=True),
        host="127.0.0.1",
        port=PORT,
        handler_cancellation=True,
        shutdown_timeout=2,
    )
