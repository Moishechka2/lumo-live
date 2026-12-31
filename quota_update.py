"""Publish only the numeric Codex quota snapshot to the local Live app."""

import json
import os
import sys
import tempfile
import time
from pathlib import Path


def publish(data, folder):
    limits = data["rateLimits"]
    snapshot = {
        "checked": int(time.time()),
        "allowed": data.get("ordinaryUsageAllowed") is True,
    }
    for key in ("primary", "secondary"):
        item = limits[key]
        used = item["usedPercent"]
        reset = item["resetsAt"]
        if type(used) is not int or not 0 <= used <= 100 or type(reset) is not int:
            raise ValueError("Нет достоверных данных о лимите")
        snapshot[key] = [100 - used, reset]
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as f:
        json.dump(snapshot, f)
    os.replace(f.name, folder / "quota.json")


if __name__ == "__main__":
    publish(json.load(sys.stdin), Path.home() / "Library/Application Support/Lumo Live")
