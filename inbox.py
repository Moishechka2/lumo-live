import re
import sqlite3
from contextlib import closing

from core import OLD


def poll(core, office=OLD):
    core.dispatch()
    if (all(lane.occupied() for lane in core.pool.lanes) if core.pool else core.occupied()):
        return None
    if not office.exists():
        return 0
    with closing(
        sqlite3.connect(office.as_uri() + "?mode=ro", uri=True, timeout=0.2)
    ) as db:
        jobs = db.execute(
            "SELECT j.id,j.body FROM jobs j JOIN office o ON j.id=o.id WHERE j.state='Lumo Live' AND o.kind='LIVE' ORDER BY j.rowid"
        ).fetchall()
    skipped = 0
    for i, task in jobs:
        if not isinstance(i, (str, int)) or not str(i).strip():
            skipped += 1
            continue
        if core.db.execute(
            "SELECT 1 FROM runs WHERE json_extract(body,'$.note_id')=?", (i,)
        ).fetchone():
            continue
        if not isinstance(task, str) or not task.strip() or "\x00" in task:
            skipped += 1
            continue
        task = (
            re.sub(r"(?i)^\s*(?:люмио|люмо|lumio|lumo)\b[\s,:—-]*", "", task).strip()
            or task
        )
        mode = "Swarm"
        if m := re.match(r"(?is)^(assistant|autopilot|swarm)\s*[: ]\s*(.+)", task):
            mode = m[1].capitalize()
            task = m[2].strip()
        if not task.strip() or len(task.strip()) > 4096:
            skipped += 1
            continue
        lane = core.pool.available_lane(mode) if core.pool else core
        if lane is None:
            break
        lane.start(task, mode, note_id=i)
        lane.event(0, "Источник · Мысль Lumio")
        break
    return skipped
