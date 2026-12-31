"""Offline viewer of intentionally selected, non-personal office runs."""

from pathlib import Path
import base64
import re
import json

ROOT = Path(__file__).parent


def extract(folder, label):
    raw = json.loads((folder / "trial.json").read_text())
    if raw.get("note_id") is not None or raw.get("state") != "Готово":
        raise ValueError("Выберите завершённый демонстрационный запуск без заметок.")
    data = json.loads((folder / "staff.json").read_text())
    return capture(raw, data, folder, label)


def capture(raw, roster, folder, label):
    # A replay is read-only. Exclude unrelated custom employees and the current diary.
    participants = {a.get("role") for a in raw["agents"]}
    data = {
        "version": roster["version"],
        "departments": roster["departments"],
        "people": [
            dict(p)
            for p in roster["people"]
            if not p.get("custom") or p["role"] in participants
        ],
    }
    run = {
        k: raw[k] for k in ("id", "stamp", "events", "spans", "task", "state", "result")
    }
    run["agents"] = [
        {k: a.get(k) for k in ("role", "name", "why", "brief")} for a in raw["agents"]
    ]
    run["task"] = raw.get("raw_task") or raw["task"]
    run["frames"] = []
    pictures = {}
    for frame in raw.get("frames", [])[:3]:
        file = frame["image"]
        if not re.fullmatch(re.escape(raw["id"]) + r"-view-\d{1,24}\.jpg", file):
            continue
        path = folder / file
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1_500_000:
            continue
        content = path.read_bytes()
        if not content.startswith(b"\xff\xd8"):
            continue
        pictures[file] = "data:image/jpeg;base64," + base64.b64encode(content).decode(
            "ascii"
        )
        run["frames"].append(frame)
    created = [
        e[2].split(" · ")[1]
        for e in run["events"]
        if e[2].startswith("Новый специалист в офисе · ")
    ]
    for p in data["people"]:
        p.pop("last", None)
        p.pop("coached", None)
        group = [s for s in run["spans"] if s.get("role") == p["role"]]
        p.update(
            jobs=int(bool(group)), completed=int(bool(group and group[-1].get("ok")))
        )
    return dict(
        directory=data, run=run, label=label, created=created, pictures=pictures
    )


def export(records, target):
    data = json.dumps([extract(f, l) for f, l in records], ensure_ascii=False)
    if "/Users/" in data:
        raise ValueError("Не включайте личные пути в запись.")
    target.write_text(document(data))


def document(data, local=False):
    bundle = (
        (ROOT / "room.js").read_text()
        + "\n/*\n"
        + (ROOT / "THREE-LICENSE.txt").read_text()
        + "\n*/"
    )
    html = (
        (ROOT / "room/floor_record.html")
        .read_text()
        .replace("/**ROOM**/", bundle.replace("</script", "<\\/script"))
        .replace("/**DATA**/", data.replace("<", r"\u003c"))
    )

    if local:
        html = html.replace('id="links"', 'id="links" class="insideLive"', 1)
    return html


def personal_record(raw, roster, folder):
    payload = capture(raw, roster, folder, "История")
    return document(json.dumps([payload], ensure_ascii=False), True)


if __name__ == "__main__":
    export(
        [
            (ROOT / "output/pre063/quality", "От мысли до таблицы · 7 участников"),
            (ROOT / "output/pre060/release", "Интервью · две Qwen"),
            (ROOT / "output/pre059/release", "Памятка учителю"),
            (ROOT / "output/pre062/release", "Ролик · 7 участников"),
        ],
        ROOT / "Офис Lumo — 48 агентов.html",
    )
