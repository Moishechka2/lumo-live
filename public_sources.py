"""Public feeds and pinned, inert Bootstrap and Start Bootstrap layouts."""
import asyncio
import hashlib
import json
import os
import re
import tempfile
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from lxml import etree, html
from worker_process import run_worker

LIBRARY = Path(__file__).resolve().parent / "library_data"
LICENSE_SHA256 = "e8b857747301fcd4c885b3216544b18bbf60328aec2c34da614787346cf40282"
BOOTSTRAP = "349bdb50b8ab6782248c1b296443087cd7222ead"
BOOT_LICENSE_SHA256 = "bc0cd18d94c028f1c0b62ec9fdaddcb9921c1e07c29cf52dc7df8cca9daf2488"
PATTERNS = {
    "small-business": ("Мастерская", "Две колонки, вводный текст и карточки услуг",
        "9c5ef57a25c2c8e1223b274ef7312375925e281c",
        "728445f678766b5245d08d046f0a7be472f8ac323045ad2520f53ad0ab2df901"),
    "shop-homepage": ("Витрина", "Меню, короткая шапка и сетка карточек товаров",
        "fb3a49020b840cdbcb0a588fdbda8fc019710a6f",
        "b264f579368fc64ec9ccae4e44cbc449ad39a3306249f07293cf24af0785f746"),
    "landing-page": ("Лендинг", "Обложка, преимущества, примеры и переход к разделам",
        "247a46a2503c91d1157179eab297953438ec498b",
        "296010b4f604ed45c2f5f1785a45c5fd450adefb63f621c91f933b6ed4de422a"),
    "blog": ("Журнал", "Главный материал и колонки для статей, уроков и личных записей", BOOTSTRAP,
        "baf40c0a2752cf223e4214603b0aeedefe6359c5575eeb5df726f33c3b4e5786"),
    "album": ("Альбом", "Портфолио с цветными обложками для каждой работы", BOOTSTRAP,
        "7ba3eacea8640cdbe7f760de4254771420b04e14b4445410b8b165f08c2f9028"),
    "pricing": ("Тарифы", "Сравнение пакетов услуг, состава и стоимости", BOOTSTRAP,
        "5f2260a9887e4711b025821133b14647a7de09b00182f150134cd80698d13942"),
}
FEEDS = {
    "edsoo": ("ЕДСОО", "Федеральные программы по четырём предметам для 1–4 классов",
              "https://edsoo.ru/rabochie-programmy/", 7*86400),
    "reference": ("Пятёрка", "Структура каталога и состав урока на открытой странице",
                  "https://5-rka.ru/", 14*86400),
    "earth": ("Wikidata", "Период обращения Земли вокруг Солнца · CC0",
              "https://www.wikidata.org/wiki/Special:EntityData/Q2.json", 30*86400),
    "cbr": ("Банк России", "Курсы доллара, евро и юаня к рублю с датой действия",
            "https://www.cbr.ru/scripts/XML_daily.asp", 3*3600),
    "wb": ("Всемирный банк", "Численность населения мира по годам · CC BY 4.0",
           "https://api.worldbank.org/v2/country/WLD/indicator/SP.POP.TOTL?format=json&per_page=10", 30*86400),
    "usgs": ("USGS", "Землетрясения в мире за последние сутки с магнитудой от 4,5",
             "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson", 900),
    "swpc": ("NOAA SWPC", "Геомагнитная активность · трёхчасовой индекс Kp",
             "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json", 3600),
}
TIMELY = {"cbr","usgs","swpc"}
SLUGS = {"m":"matematika","r":"russkij-yazyk","b":"literaturnoe-chtenie","w":"okruzhayushhij-mir"}
SUBJECTS = {"m":"Математика","r":"Русский язык","b":"Литературное чтение","w":"Окружающий мир"}
LABELS = ["Презентация", "Рабочий лист", "План урока", "Видео", "Аудио", "Тест"]
RATES = ("USD","EUR","CNY")
LIMIT = 2_500_000


def pattern_for(task):
    if re.search(r"(?i)без (?:готов\w* )?шаблон|с нуля|не используй (?:готов\w* )?шаблон", task):
        return None
    task = re.sub(r'(?i)(?:без|не упоминай|не используй|исключи|убери)\s+(?:«[^»]+»|"[^"]+"|\S+)', '', task)
    if re.search(r"(?i)\b(?:тариф|прайс|пакет[аы]? услуг|pricing\b)",task):
        return "pricing"
    if re.search(r"(?i)\b(?:блог|веб-журнал|журнал\b|дневник|подборк\w* статей|blog\b)",task):
        return "blog"
    if re.search(r"(?i)\b(?:портфолио|галере[ияю]|альбом|выставк\w* работ|album\b)",task):
        return "album"
    if re.search(r"(?i)магазин|каталог|витрин|товар|корзин|продукци|shop-homepage", task):
        return "shop-homepage"
    if re.search(r"(?i)мастерск|бизнес|услуг|студи[ияю]|ателье|салон|рестор|кофей|кафе|пекар|small-business", task):
        return "small-business"
    if re.search(r"(?i)лендинг|landing[ -]?page|веб-?страниц|сайт-визитк|по шаблону", task):
        return "landing-page"


def selection(task, route):
    if route == "school":
        return ["reference","edsoo"]
    if route not in {"text", "site", "interactive", "video"}:
        return []
    ids = []
    if route in {"site", "interactive"} and (pattern := pattern_for(task)):
        ids.append(pattern)
    if re.search(r"(?i)\bземл[яиею]\b", task) and re.search(r"(?i)солнц|орбит|обращени|планет|зв[её]здн\w* год",task):
        ids.append("earth")
    if re.search(r"(?i)\bкурс\w*\b", task) and re.search(r"(?i)валют|доллар|юан|евро|банк[а ]+россии|\b(?:USD|EUR|CNY|ЦБ)\b",task):
        ids.append("cbr")
    if re.search(r"(?i)населени\w* (?:всего )?(?:мира|земли|планеты)|сколько (?:людей|человек) (?:жив[уеё]т |живут )?(?:на земле|в мире)",task):
        ids.append("wb")
    if re.search(r"(?i)\b(?:землетрясени|сейсмическ\w+ активност|USGS\b)",task):
        ids.append("usgs")
    if re.search(r"(?i)\b(?:геомагнитн|магнитн\w* бур|индекс\w* [kк][pр]|[kк][pр][- ]индекс)",task):
        ids.append("swpc")
    return ids


def description(key):
    if key in PATTERNS:
        label, detail, revision, digest = PATTERNS[key]
        if revision==BOOTSTRAP:
            return dict(key=key,title=label,detail=detail,kind="Шаблон",
                        url=f"https://github.com/twbs/bootstrap/blob/{revision}/site/src/assets/examples/{key}/index.astro",
                        license="Bootstrap · MIT", version=revision, digest=digest)
        return dict(key=key,title=label,detail=detail,kind="Шаблон",
                    url=f"https://github.com/StartBootstrap/startbootstrap-{key}/tree/{revision}",
                    license="Start Bootstrap · MIT", version=revision, digest=digest)
    label, detail, url, _ = FEEDS[key]
    return dict(key=key,title=label,detail=detail,kind="Источник",url=url)


def fingerprint(body):
    return hashlib.sha256(body).hexdigest()


def license_file(key):
    return "LICENSE-Bootstrap.txt" if PATTERNS[key][2]==BOOTSTRAP else "LICENSE-StartBootstrap.txt"


def license_text(key):
    value = (LIBRARY / license_file(key)).read_bytes()
    if fingerprint(value) != (BOOT_LICENSE_SHA256 if PATTERNS[key][2]==BOOTSTRAP else LICENSE_SHA256):
        raise ValueError("Лицензия шаблона изменилась.")
    return value.decode()


def skeleton(key):
    """Use only the original, hash-pinned hierarchy. No upstream text, scripts or URLs."""
    body = (LIBRARY / (key+".html")).read_bytes() if key in PATTERNS else b""
    if not body or fingerprint(body) != PATTERNS[key][3]:
        raise ValueError("Проверьте локальный шаблон.")
    tree = html.fromstring(body)
    selectors = {
        "small-business": ("//div[starts-with(@class,'row gx-4')][1]",
                           "//div[@class='row gx-4 gx-lg-5']", "//div[@class='card h-100']"),
        "shop-homepage": ("//header","//div[starts-with(@class,'row gx-4')]","//div[@class='card h-100']"),
        "landing-page": ("//header","//section[starts-with(@class,'features-icons')]//div[@class='row']",
                         "//div[starts-with(@class,'features-icons-item')]"),
    }
    # Bootstrap 5.3.9 snapshots contain only five extracted elements. The
    # album navbar uses nav instead of div to preserve keyboard navigation.
    if PATTERNS[key][2]==BOOTSTRAP:
        selectors[key]=("./*[2]","./*[3]","./*[4]")
    out = {}
    for name, path in zip(("nav","hero","grid","card","footer"),
                          ("//nav",*selectors[key],"//footer"), strict=True):
        node = tree.xpath(path)[0]
        if node.tag not in ("nav","header","section","div","footer"):
            raise ValueError("Неизвестный контейнер шаблона.")
        classes = node.get("class","")
        if not re.fullmatch(r"[a-z0-9 -]{1,140}", classes):
            raise ValueError("Неизвестный класс шаблона.")
        out[name]=(node.tag,classes)
    return out


def _program(key, href):
    return bool(isinstance(href,str) and re.fullmatch(
        r"https://edsoo\.ru/wp-content/uploads/20\d{2}/(?:0[1-9]|1[0-2])/20\d{2}_noo_frp_"
        +SLUGS[key]+r"_1-4\.pdf",href))


def _number(value):
    return isinstance(value,str) and re.fullmatch(r"\d{1,5}(?:[.]\d{1,12})?",value)


def _quantity(value, minimum, maximum):
    return type(value) in (float,int) and minimum <= value <= maximum


def _timestamp(value):
    return type(value) is int and 946684800 <= value <= time.time()+300


def validated(key, data):
    if not isinstance(data,dict):
        raise ValueError("Ожидались данные источника.")
    if key=="reference" and data=={"items":LABELS}:
        return data
    if key=="edsoo" and set(data)==set(SLUGS) and all(_program(k,data[k]) for k in SLUGS):
        return data
    if key=="earth" and set(data)=={"days"} and _number(data["days"]) and 365 < Decimal(data["days"]) < 366:
        return data
    if key=="wb" and set(data)=={"series"}:
        years=data["series"]
        if (isinstance(years,list) and 1<=len(years)<=10
                and all(isinstance(point,list) and len(point)==2 and type(point[0]) is int
                        and 1960<=point[0]<=date.today().year and type(point[1]) is int
                        and 1_000_000_000<=point[1]<=15_000_000_000 for point in years)
                and all(a[0]>b[0] for a,b in zip(years,years[1:]))):
            return data
    if key=="swpc" and set(data)=={"observed","kp"} and _timestamp(data["observed"]):
        if _quantity(data["kp"],0,9) and data["observed"]%10800==0:
            return data
    if key=="usgs" and set(data)=={"observed","count","max"} and _timestamp(data["observed"]):
        n=data["count"]
        if type(n) is int and 0<=n<=10000 and (data["max"] is None if n==0 else _quantity(data["max"],4.5,10)):
            return data
    if key=="cbr" and set(data)=={"date",*RATES} and isinstance(data["date"],str):
        day = date.fromisoformat(data["date"])
        if day.isoformat()==data["date"] and all(_number(data[k]) and Decimal(data[k])>0 for k in RATES):
            return data
    raise ValueError("Источник изменил формат или ответ неполный.")


def parse(key, raw):
    if not 0 < len(raw) <= LIMIT:
        raise ValueError("Неверный размер ответа.")
    if key=="edsoo":
        doc = html.fromstring(raw.decode("utf-8"),parser=html.HTMLParser(no_network=True))
        links = doc.xpath("//a/@href")
        data = {k:max((l for l in links if _program(k,l)),default="") for k in SLUGS}
    elif key=="reference":
        doc = html.fromstring(raw.decode("utf-8"),parser=html.HTMLParser(no_network=True))
        labels = [" ".join(x.text_content().casefold().split()) for x in doc.xpath("//h4")]
        data = {"items":[name for name, part in zip(LABELS,("презентация к уроку","рабочий лист",
                "план-конспект","видеопрезентация","аудио","тестирован"),strict=True)
                if any(s.startswith(part) for s in labels)]}
    elif key=="earth":
        entity = json.loads(raw)["entities"]["Q2"]
        values = [row["mainsnak"]["datavalue"]["value"] for row in entity["claims"]["P2146"]
                  if row["rank"]!="deprecated"]
        data={"days":next((v["amount"].lstrip("+") for v in values
                          if v["unit"]=="http://www.wikidata.org/entity/Q573"),"")}
    elif key=="wb":
        meta,rows=json.loads(raw)
        if meta["sourceid"]!="2" or meta["page"]!=1 or not 1<=len(rows)<=10:
            raise ValueError("Неизвестный ряд наблюдений.")
        values=[]
        for row in rows:
            if row["countryiso3code"]!="WLD" or row["indicator"]["id"]!="SP.POP.TOTL" or not re.fullmatch(r"\d{4}",row["date"]):
                raise ValueError("Ожидалась численность населения мира.")
            if row["value"] is not None:
                values.append([int(row["date"]),row["value"]])
        data={"series":values}
    elif key=="swpc":
        rows=json.loads(raw)
        if not isinstance(rows,list) or not 1<=len(rows)<=200:
            raise ValueError("Неизвестный ряд наблюдений.")
        values=[]
        for row in rows:
            if not isinstance(row,dict) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:00:00",row["time_tag"]):
                raise ValueError("Неизвестное время наблюдения.")
            stamp=int(datetime.fromisoformat(row["time_tag"]).replace(tzinfo=UTC).timestamp())
            if row.get("Kp") is not None and _quantity(row.get("station_count"),1,100):
                values.append(validated(key,{"observed":stamp,"kp":row["Kp"]}))
        data=max(values,key=lambda x:x["observed"])
    elif key=="usgs":
        doc=json.loads(raw)
        info,items=doc["metadata"],doc["features"]
        if (doc["type"]!="FeatureCollection" or info["status"]!=200 or type(info["generated"]) is not int
                or not isinstance(items,list) or info["count"]!=len(items) or len(items)>10000):
            raise ValueError("Неполная сводка событий.")
        values={}
        for row in items:
            if row["properties"]["type"]!="earthquake":
                continue
            mag,stamp=row["properties"]["mag"],row["properties"]["time"]
            if not _quantity(mag,4.5,10) or type(stamp) is not int or not 0<=info["generated"]-stamp<=86400_000+300_000:
                raise ValueError("Некорректное наблюдение.")
            if not isinstance(row["id"],str) or not row["id"] or row["id"] in values:
                raise ValueError("Дублирование события.")
            values[row["id"]]=mag
        data={"observed":info["generated"]//1000,"count":len(values),"max":max(values.values(),default=None)}
    elif key=="cbr":
        if re.search(rb"(?i)<!DOCTYPE|<!ENTITY",raw):
            raise ValueError("Заголовок XML отклонён.")
        root=etree.fromstring(raw,etree.XMLParser(load_dtd=False,no_network=True,resolve_entities=False))
        if root.tag!="ValCurs":
            raise ValueError("Неверный формат курса.")
        data={"date":datetime.strptime(root.get("Date",""),"%d.%m.%Y").date().isoformat()}
        for row in root.findall("Valute"):
            code=row.findtext("CharCode")
            if code in RATES:
                if row.findtext("Nominal")!="1" or code in data:
                    raise ValueError("Номинал курса изменился.")
                data[code]=row.findtext("Value","").replace(",",".")
    else:
        raise ValueError("Источник не подключён.")
    return validated(key,data)


def snapshot(key,raw):
    return dict(data=parse(key,raw),checked=int(time.time()),sha256=fingerprint(raw))


def cache_dir(folder):
    return Path(folder) / "PublicSources"


def _saved(key,path):
    if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size>8192:
        raise ValueError("Файл источника недоступен.")
    x=json.loads(path.read_bytes())
    if (set(x)!={"checked","sha256","data"} or type(x["checked"])!=int
            or not 1<=x["checked"]<=time.time()+60
            or not re.fullmatch("[0-9a-f]{64}",x["sha256"])):
        raise ValueError("Некорректная запись источника.")
    validated(key,x["data"])
    return x


def facts(key, data):
    if key=="wb":
        point=data["series"][0]
        number=f"{point[1]:,}".replace(","," ")
        return f"Население мира за {point[0]} год · {number} человек. Всемирный банк, SP.POP.TOTL, CC BY 4.0."
    if key in ("swpc","usgs"):
        stamp=datetime.fromtimestamp(data["observed"],UTC).strftime("%d.%m.%Y %H:%M UTC")
        if key=="swpc":
            return "Индекс Kp за трёхчасовой интервал с "+stamp+" · "+str(data["kp"]).replace(".",",")+". Данные NOAA SWPC."
        peak=" Максимальная магнитуда · "+str(data["max"]).replace(".",",")+"." if data["count"] else ""
        return f"USGS, сводка на {stamp}. Землетрясений магнитудой от 4,5 в мире за предыдущие сутки · {data['count']}."+peak
    if key=="cbr":
        return ("Банк России, "+data["date"]+". Рублей за 1 единицу. "+
                ", ".join(k+" "+data[k].replace(".",",") for k in RATES)+".")
    if key=="earth":
        return "Период обращения Земли вокруг Солнца (звёздный год) составляет " + data["days"].replace(".",",")+" земных суток."
    if key=="edsoo":
        return "Программы 1–4 классов · "+", ".join(SUBJECTS.values())+"."
    if key=="reference":
        return "В открытом описании · "+", ".join(data["items"])+"."
    return PATTERNS[key][1]


ERRORS=(ValueError,TypeError,KeyError,AttributeError,IndexError,RecursionError,OSError,OverflowError,etree.LxmlError)


def outdated(key,item):
    age=time.time()-item["checked"]
    if age< -300 or age>=FEEDS[key][3]:
        return True
    data=item["data"]
    if key=="cbr":
        return data["date"]!=date.today().isoformat()
    if key in ("usgs","swpc"):
        # A proxy can serve a cached response. Its download date alone is
        # insufficient. Kp timestamps mark the start of a 3-hour interval.
        return time.time()-data["observed"] >= (1800 if key=="usgs" else 7*3600)
    if key=="wb":
        return data["series"][0][0]<date.today().year-3
    return False


def data_problem(rows):
    for row in rows:
        if row["key"] in PATTERNS:
            continue
        if row["key"] in TIMELY and (not row["available"] or row["stale"]):
            return ("Свежего курса Банка России нет." if row["key"]=="cbr" else
                    "Нет актуальной сводки · "+row["title"]+".") + " Обновите источник в библиотеке."
        if row["key"] in ("wb","earth") and not row["available"]:
            return "Нет проверенных данных · "+row["title"]+". Обновите источник в библиотеке."
    return ""


def current(folder,key):
    info=description(key)
    if key in PATTERNS:
        skeleton(key)
        license_text(key)
        return dict(info,state="Встроен",available=True)
    for path in (cache_dir(folder)/(key+".json"),LIBRARY/(key+".json")):
        try:
            item=_saved(key,path)
            old=outdated(key,item)
            return dict(info,**item,state="Архив" if old else "На Mac",stale=old,available=True,
                        summary=facts(key,item["data"]))
        except ERRORS:
            continue
    return dict(info,state="Нет копии",available=False,stale=True)


async def fetch(key):
    """Zero variable web parameters. curl receives neither the brief nor session cookies."""
    url=FEEDS[key][2]
    with tempfile.TemporaryDirectory(prefix="lumo-public-") as tmp:
        f=Path(tmp)/"source"
        status=await run_worker("/usr/bin/curl","--disable","--proto","=https","--silent",
                 "--fail","--show-error","--connect-timeout","4","--max-time","9",
                 "--max-filesize",str(LIMIT),"--output",str(f),"--write-out","%{http_code}",url,
                 timeout=11)
        if status!="200" or f.stat().st_size>LIMIT:
            raise ValueError("Нет проверенного ответа.")
        return await asyncio.to_thread(snapshot,key,f.read_bytes())


def store(folder,key,item):
    parent=cache_dir(folder)
    if parent.is_symlink() or key not in FEEDS:
        raise ValueError("Путь к библиотеке изменился.")
    parent.mkdir(exist_ok=True,mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w",dir=parent,delete=False) as t:
        temp=Path(t.name)
        json.dump(item,t,ensure_ascii=False)
    try:
        _saved(key,temp)
        os.replace(temp,parent/(key+".json"))
    finally:
        temp.unlink(missing_ok=True)


class Library:
    def __init__(self, folder):
        self.folder=Path(folder)
        self.locks={key:asyncio.Lock() for key in FEEDS}
        self.last={}

    def index(self):
        return [current(self.folder,k) for k in (*PATTERNS,*FEEDS)]

    async def get(self,key,*,manual=False,network=True):
        if not isinstance(key,str) or key not in FEEDS and key not in PATTERNS:
            raise ValueError("Выберите подключённый источник.")
        item=current(self.folder,key)
        if key in PATTERNS or not network or (not manual and not item["stale"]):
            return item
        async with self.locks[key]:
            if time.monotonic()-self.last.get(key,float("-inf")) < (15 if manual else 180):
                return current(self.folder,key)
            self.last[key]=time.monotonic()
            try:
                fresh=await fetch(key)
                if item["available"]:
                    data,old=fresh["data"],item["data"]
                    if ((key=="cbr" and data["date"]<old["date"])
                            or (key in ("usgs","swpc") and data["observed"]<old["observed"])
                            or (key=="wb" and data["series"][0][0]<old["series"][0][0])):
                        raise ValueError("Старое значение.")
                store(self.folder,key,fresh)
            except (*ERRORS,TimeoutError,RuntimeError):
                return dict(item,warning="Не удалось обновить. Сохранена предыдущая версия." if item["available"]
                            else "Не удалось получить данные.")
            return current(self.folder,key)

    async def for_job(self, run,route,*,network=True):
        ids=selection(run["task"],route)
        if not ids:
            return []
        rows=await asyncio.gather(*(self.get(k,network=network) for k in ids))
        run["public_sources"]=rows
        return rows


def context(rows):
    return "\n".join(
        row["summary"]+" Источник "+row["title"]+" "+row["url"]
        +(" Архивный снимок, не выдавай за актуальные данные." if row["stale"] else "")
        for row in rows if row.get("summary") and row["key"] in ("cbr","earth","wb","usgs","swpc"))


def references(rows):
    """Keep accepted measurements with the version. Never fetch during editing or export."""
    memo={r["key"]:r["data"] for r in rows if r.get("available") and r["key"] in
          {"cbr","earth","wb","usgs","swpc"}}
    return json.dumps(memo,ensure_ascii=False,separators=(",",":")) if memo else ""


def unpack(text):
    if not isinstance(text,str) or not text or len(text)>4096:
        raise ValueError("Неверная запись измерений.")
    try:
        data=json.loads(text)
        if not isinstance(data,dict) or not data or data.keys()-{"cbr","earth","wb","usgs","swpc"}:
            raise ValueError("Неизвестный источник.")
        return [(description(key),facts(key,validated(key,item))) for key,item in data.items()]
    except ERRORS as error:
        raise ValueError("Сохранённые данные повреждены.") from error
