"""Short-lived, fixed local tools. Never run shell fragments or user-provided commands."""

import asyncio
import contextlib
import os
import signal
import re
import time


async def run_worker(*argv, timeout=100, payload=None, cwd=None, on_step=None):
    """Own the whole process group, including child browsers and renderers on macOS."""
    child = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        stdin=asyncio.subprocess.PIPE
        if payload is not None
        else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )

    async def errors():
        buf = b""
        while part := await child.stderr.read(8192):
            buf = (buf + part)[-2048:]
        return buf

    log = asyncio.create_task(errors())
    try:
        async with asyncio.timeout(timeout):
            if payload is not None:
                child.stdin.write(payload)
                await child.stdin.drain()
                child.stdin.close()
            lines = []
            async for line in child.stdout:
                step = line.decode("utf-8", "replace").rstrip()
                if on_step:
                    on_step(step)
                lines.append(step)
            code = await child.wait()
            detail = await log
            if code:
                raise RuntimeError(
                    f"Сбой локального инструмента (код {code})",
                    detail.decode("utf-8", "replace")[-700:],
                )
            return "\n".join(lines)
    finally:
        if child.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(child.wait(), 2)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
                await child.wait()
        log.cancel()
        await asyncio.gather(log, return_exceptions=True)


def record_view(run, data, number):
    """Only frames created by this run can be selected in the live/replay window."""
    screen = dict(
        mobile=data.get("mobile", data["msg"].startswith("390")),
        seq=number,
        point=data.get("point"),
    )
    run["screen"] = screen
    if not re.fullmatch(
        re.escape(run["id"]) + r"-view-\d{1,24}\.jpg", data.get("image", "")
    ):
        return
    click = data.get("click")
    if (
        isinstance(click, list)
        and len(click) == 2
        and all(type(v) in (float, int) and 0 <= v <= 1 for v in click)
    ):
        screen["click"] = click
    screen.update(image=data["image"], stamp=time.time(), label=data["msg"][:360])
    run["frames"] = [*run.get("frames", [])[-2:], screen]
