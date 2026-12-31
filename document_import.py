"""Convert only the selected in-memory Office document via the Mac's existing MarkItDown."""
import asyncio
import base64
import binascii
import io
import os
import re
from pathlib import Path
from zipfile import ZipFile,BadZipFile

from worker_process import run_worker

PYTHON = Path.home()/".local/share/document-tools/markitdown/.venv/bin/python"
MAX_SIZE = 4*1024*1024
FORMATS = {"docx":"word/document.xml","pptx":"ppt/presentation.xml"}
# No general-purpose file/URL conversion, third-party plugins or cloud backends.
CONVERTER = """
import io, os, sys
os.environ.clear()
os.environ.update(PATH="/usr/bin:/bin",LANG="en_US.UTF-8")
def guard(event, args):
    if event in ("socket.connect","socket.getaddrinfo","socket.sendto"):
        raise PermissionError("offline document conversion")
sys.addaudithook(guard)
from markitdown import StreamInfo
from markitdown.converters import DocxConverter, PptxConverter
ext=sys.argv[1]
cls = {"pptx":PptxConverter, "docx":DocxConverter}[ext]
md=cls().convert(io.BytesIO(sys.stdin.buffer.read()), StreamInfo(extension="."+ext)).markdown
if len(md)>200000:
    sys.exit(1)
sys.stdout.buffer.write(md.encode("utf-8"))
"""


def available():
    return PYTHON.is_file() and os.access(PYTHON,os.X_OK)


def guard(data,ext):
    if not data or len(data)>MAX_SIZE or ext not in FORMATS:
        raise ValueError("Выберите DOCX или PPTX до 4 МБ.")
    try:
        with ZipFile(io.BytesIO(data)) as book:
            files=book.infolist()
            if (not 1<=len(files)<=900 or sum(i.file_size for i in files)>32*1024*1024
                    or len({i.filename for i in files})!=len(files)
                    or FORMATS[ext] not in book.namelist() or "[Content_Types].xml" not in book.namelist()):
                raise ValueError("Проверьте размер и формат документа.")
            for f in files:
                name=f.filename.casefold()
                if (f.flag_bits&1 or name.startswith("/") or "\\" in name or ".." in name.split("/")
                        or (name.endswith(".bin") and not re.fullmatch(r"(?:word|ppt)/printersettings/printersettings\d+\.bin",name))
                        or name.endswith((".exe",".xlsm",".docm")) or "activex/" in name):
                    raise ValueError("Документ со вложениями, паролем или макросами не поддерживается.")
                if name.endswith((".xml",".rels")):
                    xml=book.read(f)
                    if re.search(br"(?i)<!DOCTYPE|<!ENTITY",xml):
                        raise ValueError("Недопустимый формат XML.")
                    if name.endswith(".rels") and re.search(br'(?i)TargetMode\s*=\s*["\x27]External',xml):
                        raise ValueError("Есть внешние связи. Используйте копию без внешних ссылок или вставьте текст.")
    except (BadZipFile,RuntimeError,OSError) as exc:
        raise ValueError("Не удалось прочитать документ. Проверьте формат.") from exc


def plain(markdown,ext):
    if ext=="pptx":
        parts=re.split(r"<!-- Slide number: \d+ -->",markdown)
        values=[]
        for part in parts:
            # Exclude private speaker notes by default.
            part=part.split("### Notes:",1)[0].strip()
            if part:
                if values:
                    part=re.sub(r"^#\s+", "## ",part,count=1)
                values.append(part)
        markdown="\n\n".join(values)
    markdown=re.sub(r"!\[[^\]\n]*\]\([^)\n]*\)","",markdown)
    markdown=re.sub(r"\n{3,}","\n\n",markdown.strip())
    if not markdown or "\0" in markdown:
        raise ValueError("Не найден текст. Для сканов требуется распознавание.")
    if len(markdown)>12000:
        raise ValueError("Больше 12 000 знаков. Выберите часть документа или вставьте текст.")
    return markdown


async def convert(payload):
    if not available():
        raise ValueError("MarkItDown недоступен на этом Mac. Используйте TXT или MD.")
    if (not isinstance(payload,dict) or set(payload)!={"ext","base64"}
            or any(not isinstance(s,str) for s in payload.values()) or payload["ext"] not in FORMATS):
        raise ValueError("Выберите файл DOCX или PPTX.")
    ext=payload["ext"]
    try:
        data=base64.b64decode(payload["base64"], validate=True)
    except (binascii.Error,ValueError) as err:
        raise ValueError("Не удалось прочитать содержимое.") from err
    await asyncio.to_thread(guard,data,ext)
    try:
        result=await run_worker(str(PYTHON),"-I","-B","-c",CONVERTER,ext,timeout=22,payload=data)
    except (TimeoutError,RuntimeError,OSError,ValueError) as err:
        raise ValueError("MarkItDown не смог обработать этот документ. Используйте TXT или MD.") from err
    return plain(result,ext)
