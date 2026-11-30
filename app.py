"""
Ухаалаг туслах — хувийн хуваарийн систем (Python + Flask + SQLite)

Цэс: Хяналтын самбар | Сануулга | Хуанли | Тэмдэглэл | Ухаалаг туслах | Тусламж
Төлбөргүй: гадны AI/API ашиглахгүй.

Ажиллуулах:  pip install flask   ->   python app.py
"""
import ast
import hmac
import operator as op
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from datetime import time as dtime

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from jinja2 import DictLoader

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
APP_PASSWORD = os.environ.get("APP_PASSWORD", "admin123")

DB = os.environ.get("DB_PATH", "zuvluh.db")
UB = timezone(timedelta(hours=8))  # Улаанбаатарын цаг (UTC+8)

CATEGORIES = ["Ажил", "Уулзалт", "Сургалт", "Эрүүл мэнд", "Санхүү", "Хувийн"]
WEEKDAYS = ["даваа", "мягмар", "лхагва", "пүрэв", "баасан", "бямба", "ням"]
WD_NAMES = ["Даваа", "Мягмар", "Лхагва", "Пүрэв", "Баасан", "Бямба", "Ням"]
NAV = [
    ("home", "/", "Хяналтын самбар"),
    ("rem", "/reminders", "Сануулга"),
    ("cal", "/calendar", "Хуанли"),
    ("notes", "/notes", "Тэмдэглэл"),
    ("chat", "/chat", "Ухаалаг туслах"),
    ("help", "/help", "Тусламж"),
]


def now():
    return datetime.now(UB).replace(tzinfo=None)


# ================================================================ Нэвтрэх хамгаалалт
@app.before_request
def require_login():
    if request.endpoint in ("login", "static"):
        return None
    if not session.get("auth"):
        if request.path.startswith("/api/"):
            return jsonify(error="Нэвтрэх шаардлагатай."), 401
        return redirect(url_for("login"))
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    err = ""
    if request.method == "POST":
        pwd = request.form.get("password", "")
        if hmac.compare_digest(pwd, APP_PASSWORD):
            session["auth"] = True
            return redirect(url_for("home"))
        err = "Нууц үг буруу байна."
    return render_template("login", err=err, default_hint=(APP_PASSWORD == "admin123"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ================================================================ Өгөгдлийн сан
def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS reminders(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                remind_at TEXT NOT NULL,
                category TEXT DEFAULT 'Ажил',
                done INTEGER DEFAULT 0,
                notified INTEGER DEFAULT 0)"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS notes(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                body TEXT NOT NULL,
                created TEXT NOT NULL)"""
        )


def add_reminder(title, when, category="Ажил"):
    if category not in CATEGORIES:
        category = "Ажил"
    with db() as con:
        con.execute(
            "INSERT INTO reminders(title, remind_at, category) VALUES (?,?,?)",
            (title, when.strftime("%Y-%m-%d %H:%M"), category),
        )


def stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


def rows_between(start, end, pending_only=False):
    q = "SELECT * FROM reminders WHERE remind_at>=? AND remind_at<?"
    if pending_only:
        q += " AND done=0"
    q += " ORDER BY remind_at"
    with db() as con:
        return con.execute(q, (stamp(start), stamp(end))).fetchall()


# ================================================================ Ботын ухаан
OPS = {
    ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul,
    ast.Div: op.truediv, ast.Pow: op.pow, ast.USub: op.neg,
}


def safe_calc(expr):
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 100:
                raise ValueError
            return OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.operand))
        raise ValueError
    return ev(ast.parse(expr, mode="eval").body)


def try_math(t):
    s = re.sub(r"тооцоол\w*|бод\b|хэд вэ|хэд болох|юу вэ|\bвэ\b|\?|=", " ", t)
    for word, sym in (
        ("нэмэх", "+"), ("хасах", "-"), ("үржүүлэх", "*"), ("үржих", "*"),
        ("хуваах", "/"), ("×", "*"), ("÷", "/"), ("^", "**"),
    ):
        s = s.replace(word, f" {sym} ")
    s = s.replace(",", ".")
    s = re.sub(r"(?<=\d)\s*[xх]\s*(?=\d)", " * ", s)
    if not re.fullmatch(r"[\d\s+\-*/().]+", s):
        return None
    if not re.search(r"\d\s*(\*\*|[+\-*/])\s*[\d(]", s):
        return None
    try:
        v = safe_calc(s.strip())
    except Exception:
        return "Тооцоолж чадсангүй. Илэрхийллээ шалгана уу."
    if isinstance(v, float):
        v = int(v) if v.is_integer() else round(v, 6)
    return f"Хариу: {v}"


ADD_RE = re.compile(r"сануул(?!г)\w*|санууль\w*|санаж|тэмдэглэ\w*|товл\w*")
LIST_RE = re.compile(r"ажил|хуваарь|төлөвлөгөө|уулзалт|сануулга|юу хийх|хурал")

CAT_RULES = [
    ("Уулзалт", r"уулз|хурал|ярилцлага"),
    ("Сургалт", r"хичээл|шалгалт|даалгавар|лекц|сургалт|семинар"),
    ("Эрүүл мэнд", r"\bэм\b|эмч|эмнэлэг|дасгал|спорт|шинжилгээ"),
    ("Санхүү", r"төлбөр|төлөх|данс|зээл|татвар|цалин"),
]


def detect_category(title):
    title = title.lower()
    for cat, pat in CAT_RULES:
        if re.search(pat, title):
            return cat
    return "Ажил"


def parse_when(t):
    """Өгүүлбэрээс хугацааг салгана. (datetime | None, үлдсэн_текст)"""
    n = now()
    m = re.search(r"(\d+)\s*(?:минут|мин)\w*\s+дараа", t)
    if m:
        return n + timedelta(minutes=int(m.group(1))), t.replace(m.group(0), " ")
    m = re.search(r"(\d+)\s*цаг\w*\s+дараа", t)
    if m:
        return n + timedelta(hours=int(m.group(1))), t.replace(m.group(0), " ")

    rest, base, wd_delta, auto = t, None, None, False
    md = re.search(r"нөгөөдөр\w*|маргааш\w*|өнөөдөр\w*|өнөөдр\w*", rest)
    if md:
        w = md.group(0)
        add = 2 if w.startswith("нөгөө") else 1 if w.startswith("маргааш") else 0
        base = n.date() + timedelta(days=add)
        rest = rest.replace(w, " ", 1)
    else:
        for i, name in enumerate(WEEKDAYS):
            mw = re.search(r"(?<!\w)" + name + r"\w*(?:\s+(?:гараг|гариг)\w*)?", rest)
            if mw:
                wd_delta = (i - n.weekday()) % 7
                base = n.date() + timedelta(days=wd_delta)
                rest = rest.replace(mw.group(0), " ", 1)
                break

    h = mi = None
    mt = re.search(r"(\d{1,2})[:.](\d{2})", rest)
    if mt:
        h, mi = int(mt.group(1)), int(mt.group(2))
    else:
        mt = re.search(r"(\d{1,2})\s*цаг\w*(?:\s*(\d{1,2})\s*мин\w*)?", rest)
        if mt:
            h, mi = int(mt.group(1)), int(mt.group(2) or 0)
    if mt:
        rest = rest.replace(mt.group(0), " ", 1)
        if re.search(r"орой|үдээс хойш|үдэш", t) and h < 12:
            h += 12
        rest = re.sub(r"өглөө\w*|орой\w*|үдээс хойш|үдэш\w*", " ", rest)
        if h > 23 or mi > 59:
            raise ValueError("time")

    if h is None and base is None:
        return None, rest
    if h is None:
        h, mi = 9, 0
    if base is None:
        base, auto = n.date(), True
    when = datetime.combine(base, dtime(h, mi))
    if auto and when <= n:
        when += timedelta(days=1)
    if wd_delta == 0 and when <= n:
        when += timedelta(days=7)
    return when, rest


def clean_title(s):
    s = re.sub(r"(сануул|санууль|санаж|тэмдэглэ|товл|нэмэ|оруул)\w*", " ", s)
    s = re.sub(r"(?<!\w)(надад|гэж|би|миний|дээр|болон|цагт|гараг\w*|гариг\w*)(?!\w)", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ,.-:")
    return s[:1].upper() + s[1:]


def fmt_rows(rows, with_date=False):
    out = []
    for r in rows:
        d = r["remind_at"]
        when = (d[5:10].replace("-", ".") + " " + d[11:]) if with_date else d[11:]
        mark = "✔" if r["done"] else "•"
        out.append(f"{mark} {when} — {r['title']} ({r['category']})")
    return "\n".join(out)


KB = [
    (["хэн", "бүтээ"], "Намайг Python хэл, Flask сан ашиглан бүтээсэн."),
    (["чи", "хэн"], "Би таны ажил, уулзалт, хуваарийг бүртгэж сануулдаг туслах систем."),
    (["монгол", "нийслэл"], "Монгол Улсын нийслэл нь Улаанбаатар хот."),
    (["монгол", "хүн ам"], "Монгол Улсын хүн ам 3.5 сая орчим."),
    (["мөнгөн тэмдэгт"], "Монгол Улсын мөнгөн тэмдэгт нь төгрөг (₮)."),
    (["төгрөг"], "Монгол Улсын мөнгөн тэмдэгт нь төгрөг (₮)."),
    (["наадам"], "Үндэсний их баяр наадмыг жил бүрийн 7 дугаар сарын 11-13-нд тэмдэглэдэг. Эрийн гурван наадам (бөх, сур, морь) гол нь."),
    (["цагаан сар"], "Цагаан сар бол Монголчуудын уламжлалт шинэ жилийн баяр. Ихэвчлэн хаврын эхэн сард тохиодог."),
    (["чингис"], "Чингис хаан 1206 онд Их Монгол Улсыг байгуулсан."),
    (["цагийн бүс"], "Монгол Улс UTC+8 цагийн бүсэд байдаг. Зуны цаг ашигладаггүй."),
    (["цагийн зөрүү"], "Улаанбаатарын цаг UTC+8. Зуны цаг ашигладаггүй."),
    (["python"], "Python бол Гвидо ван Россумын 1991 онд нийтэд гаргасан, уншихад ойлгомжтой програмчлалын хэл."),
    (["помодоро"], "Помодоро арга: 25 минут төвлөрч ажиллаад 5 минут амарна. 4 тойргийн дараа урт амралт авна."),
    (["pomodoro"], "Помодоро арга: 25 минут төвлөрч ажиллаад 5 минут амарна. 4 тойргийн дараа урт амралт авна."),
    (["цаг", "зөвлөгөө"], "Өдөр бүр хамгийн чухал 3 ажлаа сонгож, өглөө эхэлж хийгээрэй. Уулзалтын өмнө 10 минут нөөцөлбөл гүйцэтгэл сайжирна."),
    (["бүтээмж"], "Өдөр бүр хамгийн чухал 3 ажлаа сонгож, өглөө эхэлж хийгээрэй. Нэг дор нэг ажил хийх нь илүү үр дүнтэй."),
    (["ажил", "төлөвлө"], "Ажлаа ач холбогдлоор нь эрэмбэлж, цаг заагаад «сануул 14:00 тайлан бэлдэх» гэж бүртгээрэй."),
]

HELP = (
    "Миний ойлгох тушаалууд:\n"
    "• Сануулга нэмэх: «сануул 15:30 багштай уулзалт», «маргааш 9 цагт хурал»,\n"
    "  «даваа гаригт 10:00 тайлан тушаах», «30 минутын дараа эм уух»\n"
    "• Хуваарь харах: «өнөөдрийн ажил», «маргаашийн хуваарь», «долоо хоногийн ажил»\n"
    "• Ойрын ажил: «дараагийн уулзалт», «нийт сануулга»\n"
    "• Устгах: «сүүлийн сануулгыг устга»\n"
    "• Цаг, огноо: «хэдэн цаг болов», «өнөөдөр хэд вэ», «маргааш ямар гараг»\n"
    "• Тооцоолол: «12*(3+4)», «25 нэмэх 17», «144 хуваах 12»\n"
    "• Мэдээлэл: Монгол, наадам, Python, цаг төлөвлөх зөвлөгөө гэх мэт"
)


def reply(text):
    t = re.sub(r"\s+", " ", text.strip().lower())
    n = now()
    if not t:
        return "Асуулт эсвэл тушаалаа бичнэ үү."

    if re.search(r"тусл|юу чад|юу хийж чад|команд|\bhelp\b", t) and not ADD_RE.search(t):
        return HELP

    implicit = re.search(r"\d{1,2}:\d{2}|\d{1,2}\s*цагт", t) and not re.search(r"хэд|\?|\bвэ\b|ямар", t)
    if ADD_RE.search(t) or implicit:
        try:
            when, rest = parse_when(t)
        except ValueError:
            return "Цаг буруу байна. Жишээ: «сануул 15:30 уулзалт»"
        if when is None:
            return "Хэзээ сануулахыг тодорхойлно уу. Жишээ: «сануул маргааш 09:30 хурал»"
        title = clean_title(rest)
        if not title:
            return "Юуг сануулахыг бичнэ үү. Жишээ: «сануул 15:30 тайлан илгээх»"
        if when < n - timedelta(minutes=1):
            return "Заасан цаг өнгөрсөн байна. Ирээдүйн цаг оруулна уу."
        cat = detect_category(title)
        add_reminder(title, when, cat)
        return (
            "Бүртгэгдлээ.\n"
            f"Гарчиг: {title}\n"
            f"Огноо: {when.month}-р сарын {when.day}, {WD_NAMES[when.weekday()]} гараг, {when:%H:%M}\n"
            f"Ангилал: {cat}"
        )

    if re.search(r"устга|арилга|цуцл", t):
        if not re.search(r"сүүлий|сүүлд", t):
            return "Тодорхой бүртгэлийг «Сануулга» цэснээс устгана уу, эсвэл «сүүлийн сануулгыг устга» гэж бичнэ үү."
        with db() as con:
            r = con.execute("SELECT * FROM reminders ORDER BY id DESC LIMIT 1").fetchone()
            if not r:
                return "Устгах бүртгэл алга."
            con.execute("DELETE FROM reminders WHERE id=?", (r["id"],))
        return f"«{r['title']}» бүртгэлийг устгалаа."

    if LIST_RE.search(t) and not re.search(r"хэрхэн|яаж|зөвлө", t):
        day0 = datetime.combine(n.date(), dtime(0, 0))
        if re.search(r"дараагийн|ойрын|удахгүй", t):
            with db() as con:
                r = con.execute(
                    "SELECT * FROM reminders WHERE done=0 AND remind_at>=? ORDER BY remind_at LIMIT 1",
                    (stamp(n),),
                ).fetchone()
            return ("Ойрын бүртгэл:\n" + fmt_rows([r], True)) if r else "Ойрын хугацаанд төлөвлөсөн ажил алга."
        if re.search(r"нийт|бүх|бүгд|хэдэн", t):
            rows = rows_between(n, n + timedelta(days=365), True)
            return (f"Нийт {len(rows)} хүлээгдэж буй бүртгэл байна:\n" + fmt_rows(rows[:10], True)) if rows else "Хүлээгдэж буй бүртгэл алга."
        if "долоо хоног" in t:
            rows = rows_between(day0, day0 + timedelta(days=7))
            return ("Долоо хоногийн хуваарь:\n" + fmt_rows(rows, True)) if rows else "Ирэх 7 хоногт төлөвлөсөн ажил алга."
        if "маргааш" in t:
            d = day0 + timedelta(days=1)
            rows = rows_between(d, d + timedelta(days=1))
            return ("Маргаашийн хуваарь:\n" + fmt_rows(rows)) if rows else "Маргааш төлөвлөсөн ажил алга."
        rows = rows_between(day0, day0 + timedelta(days=1))
        return ("Өнөөдрийн хуваарь:\n" + fmt_rows(rows)) if rows else "Өнөөдөр төлөвлөсөн ажил алга."

    if re.search(r"цаг\s*(хэд|хэдэн)|хэдэн цаг|одоо хэд", t):
        return f"Улаанбаатарын цагаар одоо {n:%H:%M}."
    if re.search(r"өнөөдөр|өнөөдр|маргааш|огноо|хэдний|ямар (өдөр|гараг)", t) and re.search(
        r"хэд|огноо|хэдний|ямар", t
    ):
        d = n + timedelta(days=1) if "маргааш" in t else n
        label = "Маргааш" if "маргааш" in t else "Өнөөдөр"
        return f"{label} {d.year} оны {d.month}-р сарын {d.day}, {WD_NAMES[d.weekday()]} гараг."

    calc = try_math(t)
    if calc:
        return calc

    if re.match(r"(сайн уу|сайн байна уу|сайнуу|мэнд|өглөөний мэнд|өдрийн мэнд|оройн мэнд|hello|hi\b)", t):
        part = "Өглөөний мэнд" if n.hour < 12 else "Өдрийн мэнд" if n.hour < 18 else "Оройн мэнд"
        return f"{part}! Юугаар туслах вэ? «тусламж» гэж бичвэл боломжуудыг харуулна."
    if re.search(r"баярлалаа|баярлаа|thanks|thank you|талархал", t):
        return "Зүгээр. Өөр туслах зүйл байвал бичээрэй."
    if re.search(r"баяртай|сайхан амраарай|дараа уулзъя", t):
        return "Баяртай. Өдрийг сайхан өнгөрүүлээрэй."

    best, best_len = None, 0
    for keys, ans in KB:
        if all(k in t for k in keys) and len(keys) > best_len:
            best, best_len = ans, len(keys)
    if best:
        return best

    return (
        "Таны хүсэлтийг ойлгосонгүй. Жишээ нь «сануул маргааш 09:00 хурал» эсвэл "
        "«өнөөдрийн ажил» гэж бичиж болно. Бүх боломжийг «тусламж» тушаалаар харна уу."
    )


# ================================================================ API
@app.post("/api/chat")
def api_chat():
    return jsonify(reply=reply((request.json or {}).get("message", "")))


@app.get("/api/reminders")
def api_list():
    scope = request.args.get("scope", "all")
    n = now()
    q, args = "SELECT * FROM reminders", []
    if scope == "today":
        q += " WHERE remind_at LIKE ?"
        args = [n.strftime("%Y-%m-%d") + "%"]
    elif scope == "upcoming":
        q += " WHERE done=0 AND remind_at>=?"
        args = [stamp(n)]
    elif scope == "done":
        q += " WHERE done=1"
    q += " ORDER BY remind_at"
    with db() as con:
        return jsonify([dict(r) for r in con.execute(q, args).fetchall()])


@app.post("/api/reminders")
def api_add():
    d = request.json or {}
    try:
        when = datetime.strptime(d["when"], "%Y-%m-%dT%H:%M")
        title = d["title"].strip()
        assert title
    except Exception:
        return jsonify(error="Гарчиг болон цагийг зөв оруулна уу."), 400
    add_reminder(title[:200], when, d.get("category", "Ажил"))
    return jsonify(ok=True)


@app.patch("/api/reminders/<int:rid>")
def api_toggle(rid):
    with db() as con:
        con.execute("UPDATE reminders SET done=1-done WHERE id=?", (rid,))
    return jsonify(ok=True)


@app.delete("/api/reminders/<int:rid>")
def api_delete(rid):
    with db() as con:
        con.execute("DELETE FROM reminders WHERE id=?", (rid,))
    return jsonify(ok=True)


@app.get("/api/stats")
def api_stats():
    n = now()
    day0 = datetime.combine(n.date(), dtime(0, 0))
    today = rows_between(day0, day0 + timedelta(days=1))
    week = rows_between(n, n + timedelta(days=7), True)
    with db() as con:
        total_done = con.execute("SELECT COUNT(*) FROM reminders WHERE done=1").fetchone()[0]
        nxt = con.execute(
            "SELECT * FROM reminders WHERE done=0 AND remind_at>=? ORDER BY remind_at LIMIT 1",
            (stamp(n),),
        ).fetchone()
    out = dict(
        today=len(today),
        today_pending=sum(1 for r in today if not r["done"]),
        week=len(week),
        done=total_done,
        next=None,
    )
    if nxt:
        dt = datetime.strptime(nxt["remind_at"], "%Y-%m-%d %H:%M")
        out["next"] = dict(nxt)
        out["next"]["in_min"] = max(0, int((dt - n).total_seconds() // 60))
    return jsonify(out)


@app.get("/api/due")
def api_due():
    with db() as con:
        rows = con.execute(
            "SELECT * FROM reminders WHERE notified=0 AND done=0 AND remind_at<=?",
            (stamp(now()),),
        ).fetchall()
        con.executemany("UPDATE reminders SET notified=1 WHERE id=?", [(r["id"],) for r in rows])
    return jsonify([dict(r) for r in rows])


@app.get("/api/notes")
def notes_list():
    with db() as con:
        return jsonify([dict(r) for r in con.execute("SELECT * FROM notes ORDER BY id DESC")])


@app.post("/api/notes")
def notes_add():
    body = ((request.json or {}).get("body") or "").strip()
    if not body:
        return jsonify(error="Тэмдэглэл хоосон байна."), 400
    with db() as con:
        con.execute("INSERT INTO notes(body, created) VALUES (?,?)", (body[:2000], stamp(now())))
    return jsonify(ok=True)


@app.delete("/api/notes/<int:nid>")
def notes_delete(nid):
    with db() as con:
        con.execute("DELETE FROM notes WHERE id=?", (nid,))
    return jsonify(ok=True)


# ================================================================ Хуудсууд
@app.context_processor
def inject():
    n = now()
    return dict(
        NAV=NAV,
        CATS=CATEGORIES,
        today_iso=n.strftime("%Y-%m-%d"),
        today_text=f"{n.year} оны {n.month}-р сарын {n.day}, {WD_NAMES[n.weekday()]} гараг",
        now_input=(n + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00"),
        greeting="Өглөөний мэнд" if n.hour < 12 else "Өдрийн мэнд" if n.hour < 18 else "Оройн мэнд",
    )


TEMPLATES = {
    "login": r"""<!doctype html>
<html lang="mn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Нэвтрэх — Ухаалаг туслах</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;
background:linear-gradient(135deg,#1E1B4B 0%,#0F172A 100%);font:15px/1.6 "Inter","Segoe UI",sans-serif;color:#0F172A}
.card{width:100%;max-width:400px;background:#fff;border-radius:18px;padding:32px 28px;box-shadow:0 20px 45px rgba(0,0,0,0.35)}
.logo{width:48px;height:48px;background:linear-gradient(135deg,#6366F1,#EC4899);color:#fff;display:grid;place-items:center;
font-weight:800;font-size:18px;border-radius:14px;margin-bottom:16px}
h1{font-size:22px;margin:0 0 6px}
p{margin:0 0 22px;color:#64748B;font-size:14px}
label{display:block;font-weight:600;font-size:13px;margin-bottom:6px}
input{width:100%;padding:11px 14px;border:1px solid #CBD5E1;border-radius:10px;font:inherit;margin-bottom:14px}
input:focus{outline:none;border-color:#4F46E5;box-shadow:0 0 0 3px #EEF2FF}
button{width:100%;padding:11px;border:0;border-radius:10px;background:#4F46E5;color:#fff;font:inherit;font-weight:600;cursor:pointer}
button:hover{background:#4338CA}
.err{background:#FEF2F2;color:#DC2626;border:1px solid #FECACA;padding:9px 12px;border-radius:9px;font-size:13px;margin-bottom:14px}
.hint{margin-top:16px;padding:10px 12px;background:#FFFBEB;border:1px solid #FDE68A;border-radius:9px;font-size:12.5px;color:#92400E}
</style></head><body>
<form class="card" method="post">
 <div class="logo">УТ</div>
 <h1>Ухаалаг туслах</h1>
 <p>Хувийн хуваарийн систем рүү нэвтрэх</p>
 {% if err %}<div class="err">{{ err }}</div>{% endif %}
 <label for="pwd">Нууц үг</label>
 <input id="pwd" name="password" type="password" placeholder="Нууц үгээ оруулна уу" autofocus required>
 <button type="submit">Нэвтрэх</button>
 {% if default_hint %}<div class="hint">Анхдагч нууц үг: <b>admin123</b> (Сервер дээр <code>APP_PASSWORD</code> хувьсагчаар солино уу)</div>{% endif %}
</form>
</body></html>""",
    "base": r"""<!doctype html>
<html lang="mn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }} — Ухаалаг туслах</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root{
  --bg:#F4F6FB;
  --surface:#FFFFFF;
  --surface2:#F8FAFC;
  --side-bg:linear-gradient(180deg,#1E1B4B 0%,#0F172A 100%);
  --side-hover:rgba(255,255,255,0.08);
  --side-active:rgba(99,102,241,0.25);
  --side-ink:#CBD5E1;
  --primary:#4F46E5;
  --primary-hover:#4338CA;
  --primary-soft:#EEF2FF;
  --accent:#F59E0B;
  --accent-soft:#FEF3C7;
  --ink:#0F172A;
  --mut:#64748B;
  --line:#E2E8F0;
  --red:#EF4444;
  --green:#10B981;
  --shadow:0 4px 20px -2px rgba(15,23,42,0.05), 0 1px 3px rgba(15,23,42,0.03);
  --shadow-hover:0 10px 25px -5px rgba(15,23,42,0.08);
  --radius:14px;
}
html.dark{
  --bg:#090D16;
  --surface:#111827;
  --surface2:#1E293B;
  --side-bg:linear-gradient(180deg,#0B0F1A 0%,#060911 100%);
  --side-hover:rgba(255,255,255,0.06);
  --side-active:rgba(99,102,241,0.22);
  --side-ink:#94A3B8;
  --primary:#6366F1;
  --primary-hover:#818CF8;
  --primary-soft:rgba(99,102,241,0.15);
  --accent:#FBBF24;
  --accent-soft:rgba(251,191,36,0.15);
  --ink:#F1F5F9;
  --mut:#94A3B8;
  --line:#1E293B;
  --red:#F87171;
  --green:#34D399;
  --shadow:0 4px 20px -2px rgba(0,0,0,0.4);
  --shadow-hover:0 10px 25px -5px rgba(0,0,0,0.6);
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.6 "Inter","Segoe UI",system-ui,sans-serif;transition:background .25s,color .25s}
h1,h2,h3{font-weight:700;margin:0;letter-spacing:-0.02em}
a{color:var(--primary);text-decoration:none}
:focus-visible{outline:2px solid var(--primary);outline-offset:2px}

.shell{display:grid;grid-template-columns:270px 1fr;min-height:100vh}
.side{background:var(--side-bg);color:var(--side-ink);display:flex;flex-direction:column;position:sticky;top:0;height:100vh;border-right:1px solid rgba(255,255,255,0.06)}
.brand{display:flex;gap:14px;align-items:center;padding:24px 22px;border-bottom:1px solid rgba(255,255,255,0.08)}
.mark{width:42px;height:42px;background:linear-gradient(135deg,#6366F1,#EC4899);color:#fff;display:grid;place-items:center;
font-weight:800;font-size:16px;border-radius:12px;box-shadow:0 4px 12px rgba(99,102,241,0.4)}
.brand strong{display:block;color:#fff;font-size:16px;font-weight:700}
.brand small{color:var(--side-ink);font-size:12px;opacity:0.8}

.side nav{padding:16px 12px;flex:1;display:flex;flex-direction:column;gap:4px}
.side nav a{display:flex;align-items:center;gap:12px;padding:11px 14px;color:var(--side-ink);border-radius:10px;font-weight:500;transition:all .18s}
.side nav a svg{width:18px;height:18px;opacity:0.75;flex-shrink:0}
.side nav a:hover{background:var(--side-hover);color:#fff;transform:translateX(2px)}
.side nav a.on{background:var(--side-active);color:#fff;font-weight:600;box-shadow:inset 3px 0 0 #818CF8}
.side nav a.on svg{opacity:1;color:#A5B4FC}

.side-foot{padding:18px 20px;border-top:1px solid rgba(255,255,255,0.08);display:flex;justify-content:space-between;align-items:center;gap:8px}
.clock-box small{display:block;font-size:11px;text-transform:uppercase;letter-spacing:0.05em;opacity:0.7}
.clock-box b{display:block;color:#fff;font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px}
.foot-btns{display:flex;gap:6px}
.theme-btn{background:rgba(255,255,255,0.1);border:1px solid rgba(255,255,255,0.12);color:#fff;width:36px;height:36px;border-radius:10px;cursor:pointer;display:grid;place-items:center;transition:.2s}
.theme-btn:hover{background:rgba(255,255,255,0.2)}

.top{background:var(--surface);border-bottom:1px solid var(--line);padding:18px 36px;display:flex;
justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;position:sticky;top:0;z-index:10;backdrop-filter:blur(8px)}
.top h1{font-size:20px}
.date-pill{background:var(--surface2);border:1px solid var(--line);padding:6px 14px;border-radius:99px;font-size:13px;color:var(--mut);font-weight:500}

.content{padding:30px 36px 56px;max-width:1160px}
.panel{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:22px 24px;margin-bottom:22px;box-shadow:var(--shadow);transition:box-shadow .2s}
.panel>h2{font-size:16.5px;padding-bottom:14px;margin-bottom:16px;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between}

.split{display:grid;grid-template-columns:1.35fr 1fr;gap:22px;align-items:start}
.split>.panel{margin-bottom:0}

.hero{background:linear-gradient(135deg,#4F46E5 0%,#7C3AED 100%);color:#fff;border-radius:var(--radius);padding:26px 28px;margin-bottom:24px;box-shadow:0 10px 25px -5px rgba(79,70,229,0.35);position:relative;overflow:hidden}
.hero::after{content:"";position:absolute;right:-40px;top:-40px;width:200px;height:200px;background:radial-gradient(circle,rgba(255,255,255,0.18) 0%,transparent 70%);border-radius:50%}
.hero h2{font-size:26px;margin-bottom:6px}
.hero p{margin:0;opacity:0.9;font-size:14.5px}

.figures{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:24px}
.fig{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:20px 22px;box-shadow:var(--shadow);transition:transform .2s,box-shadow .2s;position:relative;overflow:hidden}
.fig:hover{transform:translateY(-2px);box-shadow:var(--shadow-hover)}
.fig::before{content:"";position:absolute;top:0;left:0;width:4px;height:100%;background:var(--primary)}
.fig:nth-child(2)::before{background:var(--accent)}
.fig:nth-child(3)::before{background:#0EA5E9}
.fig:nth-child(4)::before{background:var(--green)}
.fig .n{display:block;font-size:32px;font-weight:800;line-height:1.1;color:var(--ink);margin-bottom:4px}
.fig .l{color:var(--mut);font-size:13px;font-weight:500}

.next-card{border-left:4px solid var(--accent);background:linear-gradient(to right,var(--accent-soft),var(--surface) 35%)}
.next-card .when{color:var(--mut);font-size:13px;font-weight:600}
.next-card .what{font-size:21px;font-weight:700;margin:8px 0 10px;color:var(--ink)}

label{display:block;font-weight:600;font-size:13px;margin:0 0 6px;color:var(--ink)}
input,select,textarea,button{font:inherit}
input,select,textarea{width:100%;padding:10px 13px;border:1px solid var(--line);border-radius:10px;background:var(--surface2);color:var(--ink);transition:border-color .15s,box-shadow .15s}
input:focus,select:focus,textarea:focus{outline:none;border-color:var(--primary);box-shadow:0 0 0 3px var(--primary-soft);background:var(--surface)}
textarea{min-height:105px;resize:vertical}
.field{margin-bottom:14px}.fgrid{display:grid;grid-template-columns:2fr 1.2fr 1fr;gap:14px}

.btn{background:var(--primary);color:#fff;border:0;padding:10px 20px;border-radius:10px;cursor:pointer;font-weight:600;transition:all .18s;display:inline-flex;align-items:center;justify-content:center;gap:6px;box-shadow:0 2px 6px rgba(79,70,229,0.25)}
.btn:hover{background:var(--primary-hover);transform:translateY(-1px)}
.btn:active{transform:translateY(0)}
.btn.ghost{background:var(--surface2);color:var(--ink);border:1px solid var(--line);box-shadow:none}
.btn.ghost:hover{border-color:var(--primary);color:var(--primary)}
.link{background:none;border:0;color:var(--primary);cursor:pointer;padding:4px 8px;border-radius:6px;font-weight:500;font-size:13px}
.link:hover{background:var(--primary-soft)}
.link.danger{color:var(--red)}
.link.danger:hover{background:rgba(239,68,68,0.12)}

.scroll{overflow-x:auto}
.tbl{width:100%;border-collapse:collapse}
.tbl th{text-align:left;font-weight:600;color:var(--mut);font-size:12.5px;text-transform:uppercase;letter-spacing:0.04em;border-bottom:1px solid var(--line);padding:10px 14px}
.tbl td{padding:12px 14px;border-bottom:1px solid var(--line);vertical-align:middle}
.tbl tr:last-child td{border-bottom:0}
.tbl tbody tr:hover{background:var(--surface2)}
.tbl input[type=checkbox]{width:17px;height:17px;accent-color:var(--primary);cursor:pointer}
.is-done td:not(:first-child):not(:last-child){color:var(--mut);text-decoration:line-through;opacity:0.75}
.empty{color:var(--mut);text-align:center;padding:28px!important;font-size:14px}

.tag{display:inline-block;border-radius:99px;padding:3px 11px;font-size:12px;font-weight:600;white-space:nowrap;background:var(--primary-soft);color:var(--primary)}
.tag[data-cat="Уулзалт"]{background:#E0E7FF;color:#4338CA}
.tag[data-cat="Сургалт"]{background:#FEF3C7;color:#B45309}
.tag[data-cat="Эрүүл мэнд"]{background:#D1FAE5;color:#047857}
.tag[data-cat="Санхүү"]{background:#FCE7F3;color:#BE185D}
.tag[data-cat="Хувийн"]{background:#F3E8FF;color:#7E22CE}
html.dark .tag[data-cat="Уулзалт"]{background:rgba(99,102,241,0.2);color:#A5B4FC}
html.dark .tag[data-cat="Сургалт"]{background:rgba(245,158,11,0.2);color:#FCD34D}
html.dark .tag[data-cat="Эрүүл мэнд"]{background:rgba(16,185,129,0.2);color:#6EE7B7}
html.dark .tag[data-cat="Санхүү"]{background:rgba(236,72,153,0.2);color:#F9A8D4}
html.dark .tag[data-cat="Хувийн"]{background:rgba(168,85,247,0.2);color:#D8B4FE}

.status-pill{font-size:12px;font-weight:600;padding:3px 10px;border-radius:99px}
.status-pill.wait{background:var(--accent-soft);color:#B45309}
html.dark .status-pill.wait{color:#FCD34D}
.status-pill.ok{background:rgba(16,185,129,0.15);color:var(--green)}

.tabs{display:flex;gap:6px;margin-bottom:16px;flex-wrap:wrap;background:var(--surface2);padding:5px;border-radius:11px;border:1px solid var(--line);width:fit-content}
.tabs button{background:none;border:0;padding:7px 15px;border-radius:8px;cursor:pointer;color:var(--mut);font-weight:600;font-size:13px;transition:.15s}
.tabs button.on{background:var(--surface);color:var(--primary);box-shadow:0 1px 3px rgba(0,0,0,0.08)}

.cal-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px;gap:8px}
.cal-head h2{border:0;padding:0;margin:0;font-size:18px}
.cal{display:grid;grid-template-columns:repeat(7,1fr);gap:6px}
.dow{text-align:center;font-size:12px;font-weight:700;color:var(--mut);padding:6px 0}
.day{min-height:64px;border:1px solid var(--line);background:var(--surface2);color:var(--ink);border-radius:10px;cursor:pointer;
display:flex;flex-direction:column;align-items:flex-start;justify-content:space-between;padding:8px 10px;text-align:left;transition:.15s}
.day:hover{border-color:var(--primary);background:var(--surface)}
.day span{font-weight:600;font-size:13.5px}
.day i{font-style:normal;font-size:11px;font-weight:700;background:var(--primary);color:#fff;border-radius:99px;padding:1px 8px}
.day.today{box-shadow:inset 0 0 0 2px var(--accent)}
.day.sel{background:var(--primary);color:#fff;border-color:var(--primary)}
.day.sel i{background:#fff;color:var(--primary)}

.item{padding:12px 14px;border:1px solid var(--line);border-radius:10px;margin-bottom:10px;background:var(--surface2)}
.item:last-child{margin-bottom:0}
.item small{display:block;color:var(--mut);margin-top:4px}

.note{border:1px solid var(--line);background:var(--surface2);border-radius:12px;padding:14px 16px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:flex-start;gap:16px}
.note p{margin:0 0 6px;white-space:pre-wrap;line-height:1.55}.note small{color:var(--mut);font-size:12px}

.chips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:16px}
.chips button{background:var(--surface2);border:1px solid var(--line);border-radius:99px;padding:7px 14px;cursor:pointer;color:var(--ink);font-size:13px;font-weight:500;transition:.15s}
.chips button:hover{border-color:var(--primary);background:var(--primary-soft);color:var(--primary)}

#log{height:420px;overflow:auto;display:flex;flex-direction:column;gap:12px;padding:12px;background:var(--surface2);border-radius:12px;border:1px solid var(--line);margin-bottom:14px}
.msg{padding:12px 16px;max-width:80%;white-space:pre-wrap;border-radius:14px;line-height:1.55;font-size:14px}
.msg.bot{background:var(--surface);border:1px solid var(--line);border-bottom-left-radius:4px;box-shadow:0 2px 6px rgba(0,0,0,0.03)}
.msg.me{align-self:flex-end;background:linear-gradient(135deg,#4F46E5,#6366F1);color:#fff;border-bottom-right-radius:4px;box-shadow:0 4px 12px rgba(79,70,229,0.25)}
.send{display:flex;gap:10px}
code{background:var(--primary-soft);color:var(--primary);padding:2px 8px;border-radius:6px;font-size:13px;font-weight:500}

#toast{position:fixed;top:20px;right:20px;display:flex;flex-direction:column;gap:10px;z-index:50;max-width:350px}
.toast{background:var(--surface);border:1px solid var(--line);border-left:4px solid var(--accent);padding:14px 16px;
border-radius:12px;box-shadow:0 12px 30px rgba(0,0,0,0.15)}
.toast b{display:block;margin-bottom:2px}.toast button{float:right;background:none;border:0;color:var(--mut);cursor:pointer;font-size:18px;line-height:1}
.err{color:var(--red);min-height:20px;margin:8px 0 0;font-size:13.5px}

@media(max-width:900px){
 .shell{grid-template-columns:1fr}
 .side{position:static;height:auto}
 .brand{padding:16px}
 .side nav{flex-direction:row;overflow-x:auto;padding:8px 12px}
 .side nav a{white-space:nowrap;padding:9px 14px}
 .side nav a.on{box-shadow:none}
 .side-foot{padding:12px 16px}
 .top,.content{padding-left:18px;padding-right:18px}
 .split,.fgrid{grid-template-columns:1fr}.figures{grid-template-columns:repeat(2,1fr)}
}
</style>
<script>
if(localStorage.getItem("theme")==="dark"||(!localStorage.getItem("theme")&&matchMedia("(prefers-color-scheme:dark)").matches)){
  document.documentElement.classList.add("dark");
}
</script>
</head><body>
<div class="shell">
 <aside class="side">
  <div class="brand"><span class="mark">УТ</span><div><strong>Ухаалаг туслах</strong><small>Хувийн хуваарийн систем</small></div></div>
  <nav aria-label="Үндсэн цэс">
   {% set icons = {
     'home': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>',
     'rem': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>',
     'cal': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
     'notes': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>',
     'chat': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
     'help': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>'
   } %}
   {% for key, href, label in NAV %}
    <a href="{{ href }}" class="{{ 'on' if page == key }}">{{ icons[key]|safe }}<span>{{ label }}</span></a>
   {% endfor %}
  </nav>
  <div class="side-foot">
   <div class="clock-box"><small>Улаанбаатарын цаг</small><b id="clock">--:--:--</b></div>
   <div class="foot-btns">
    <button class="theme-btn" onclick="toggleTheme()" title="Өнгөний горим солих" aria-label="Өнгөний горим солих">🌓</button>
    <form method="post" action="/logout" style="margin:0"><button class="theme-btn" type="submit" title="Гарах" aria-label="Гарах">🚪</button></form>
   </div>
  </div>
 </aside>
 <div>
  <header class="top"><h1>{{ title }}</h1><span class="date-pill">📅 {{ today_text }}</span></header>
  <main class="content">{% block body %}{% endblock %}</main>
 </div>
</div>
<div id="toast" aria-live="polite"></div>
<script>
const $=s=>document.querySelector(s);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const api=async(u,o)=>{const r=await fetch(u,o);if(r.status===401)location.href="/login";return r.json();};
const post=(u,d)=>api(u,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)});
function toggleTheme(){
 const isDark=document.documentElement.classList.toggle("dark");
 localStorage.setItem("theme",isDark?"dark":"light");
}
function tick(){const e=$("#clock");if(e)e.textContent=new Date().toLocaleTimeString("en-GB",{timeZone:"Asia/Ulaanbaatar"});}
setInterval(tick,1000);tick();
function toast(head,text){
 const d=document.createElement("div");d.className="toast";
 d.innerHTML=`<button aria-label="Хаах">×</button><b>${esc(head)}</b>${esc(text)}`;
 d.querySelector("button").onclick=()=>d.remove();$("#toast").appendChild(d);setTimeout(()=>d.remove(),30000);
}
if("Notification" in window&&Notification.permission==="default")Notification.requestPermission();
async function checkDue(){
 try{(await api("/api/due")).forEach(x=>{
  toast("🔔 Сануулга · "+x.remind_at.slice(11),x.title);
  if(Notification.permission==="granted")new Notification("Сануулга: "+x.remind_at.slice(11),{body:x.title});
  if(typeof refresh==="function")refresh();
 });}catch(e){}
}
setInterval(checkDue,20000);checkDue();
</script>
{% block script %}{% endblock %}
</body></html>""",
    "home": r"""{% extends "base" %}{% block body %}
<div class="hero"><h2>{{ greeting }} 👋</h2><p>Өнөөдрийн хуваарь болон ойрын сануулгын товч тоймыг эндээс хянаарай.</p></div>
<div class="figures">
 <div class="fig"><span class="n" id="f-today">0</span><span class="l">Өнөөдрийн ажил</span></div>
 <div class="fig"><span class="n" id="f-pend">0</span><span class="l">Өнөөдөр хүлээгдэж буй</span></div>
 <div class="fig"><span class="n" id="f-week">0</span><span class="l">Ирэх 7 хоногт</span></div>
 <div class="fig"><span class="n" id="f-done">0</span><span class="l">Нийт биелсэн</span></div>
</div>
<div class="split">
 <section class="panel next-card"><h2>⏰ Дараагийн бүртгэл</h2><div id="next"><span class="when">Ачаалж байна…</span></div></section>
 <section class="panel"><h2>⚡ Хурдан нэмэх</h2>
  <div class="field"><label for="qa">Тушаалаар бичнэ үү</label><input id="qa" placeholder="Жишээ: сануул маргааш 09:30 хурал" onkeydown="if(event.key==='Enter')quick()"></div>
  <button class="btn" onclick="quick()">+ Бүртгэх</button><p id="qmsg" class="err" style="color:var(--mut);white-space:pre-wrap"></p>
 </section>
</div>
<section class="panel" style="margin-top:22px"><h2>📋 Өнөөдрийн хуваарь</h2>
 <div class="scroll"><table class="tbl"><thead><tr><th>Цаг</th><th>Гарчиг</th><th>Ангилал</th><th>Төлөв</th></tr></thead>
 <tbody id="trows"></tbody></table></div>
</section>
{% endblock %}{% block script %}<script>
function inText(m){if(m<60)return m+" минутын дараа";if(m<1440)return Math.floor(m/60)+" цаг "+(m%60)+" минутын дараа";return Math.floor(m/1440)+" өдрийн дараа";}
async function refresh(){
 const s=await api("/api/stats");
 $("#f-today").textContent=s.today;$("#f-pend").textContent=s.today_pending;$("#f-week").textContent=s.week;$("#f-done").textContent=s.done;
 $("#next").innerHTML=s.next?`<div class="when">${s.next.remind_at.slice(0,10)} · ${s.next.remind_at.slice(11)} (${inText(s.next.in_min)})</div>
  <div class="what">${esc(s.next.title)}</div><span class="tag" data-cat="${esc(s.next.category)}">${esc(s.next.category)}</span>`:`<span class="when">Ойрын хугацаанд төлөвлөсөн бүртгэл алга.</span>`;
 const rows=await api("/api/reminders?scope=today");
 $("#trows").innerHTML=rows.length?rows.map(r=>`<tr class="${r.done?"is-done":""}"><td><b>${r.remind_at.slice(11)}</b></td><td>${esc(r.title)}</td>
  <td><span class="tag" data-cat="${esc(r.category)}">${esc(r.category)}</span></td><td><span class="status-pill ${r.done?'ok':'wait'}">${r.done?"Биелсэн":"Хүлээгдэж буй"}</span></td></tr>`).join(""):
  `<tr><td colspan="4" class="empty">Өнөөдөр бүртгэл алга. Хурдан нэмэх хэсгээс эхлээрэй.</td></tr>`;
}
async function quick(){
 const v=$("#qa").value.trim();if(!v)return;
 const r=await post("/api/chat",{message:v});$("#qmsg").textContent=r.reply;$("#qa").value="";refresh();
}
refresh();
</script>{% endblock %}""",
    "reminders": r"""{% extends "base" %}{% block body %}
<section class="panel"><h2>➕ Шинэ бүртгэл</h2>
 <div class="fgrid">
  <div class="field"><label for="t">Гарчиг</label><input id="t" maxlength="200" placeholder="Жишээ: Багштай уулзалт"></div>
  <div class="field"><label for="w">Огноо, цаг</label><input id="w" type="datetime-local" value="{{ now_input }}"></div>
  <div class="field"><label for="c">Ангилал</label><select id="c">{% for c in CATS %}<option>{{ c }}</option>{% endfor %}</select></div>
 </div>
 <button class="btn" onclick="add()">Бүртгэх</button><p class="err" id="err"></p>
</section>
<section class="panel"><h2>Бүртгэлийн жагсаалт</h2>
 <div class="tabs" id="tabs">
  <button data-s="all" class="on">Бүгд</button><button data-s="today">Өнөөдөр</button>
  <button data-s="upcoming">Хүлээгдэж буй</button><button data-s="done">Биелсэн</button>
 </div>
 <div class="scroll"><table class="tbl"><thead><tr><th>Төлөв</th><th>Огноо</th><th>Цаг</th><th>Гарчиг</th><th>Ангилал</th><th></th></tr></thead>
 <tbody id="rows"></tbody></table></div>
</section>
{% endblock %}{% block script %}<script>
let scope="all";
async function refresh(){
 const rows=await api("/api/reminders?scope="+scope);
 $("#rows").innerHTML=rows.length?rows.map(r=>`<tr class="${r.done?"is-done":""}">
  <td><input type="checkbox" aria-label="Биелсэн" ${r.done?"checked":""} onchange="toggle(${r.id})"></td>
  <td>${r.remind_at.slice(0,10)}</td><td><b>${r.remind_at.slice(11)}</b></td><td>${esc(r.title)}</td>
  <td><span class="tag" data-cat="${esc(r.category)}">${esc(r.category)}</span></td>
  <td><button class="link danger" onclick="del(${r.id})">Устгах</button></td></tr>`).join(""):
  `<tr><td colspan="6" class="empty">Бүртгэл алга. Дээрх маягтаар шинээр нэмнэ үү.</td></tr>`;
}
document.querySelectorAll("#tabs button").forEach(b=>b.onclick=()=>{
 document.querySelectorAll("#tabs button").forEach(x=>x.classList.remove("on"));b.classList.add("on");scope=b.dataset.s;refresh();});
async function add(){
 const title=$("#t").value.trim(),when=$("#w").value;
 if(!title||!when){$("#err").textContent="Гарчиг болон огноо, цагийг оруулна уу.";return;}
 const r=await post("/api/reminders",{title,when,category:$("#c").value});
 $("#err").textContent=r.error||"";if(!r.error){$("#t").value="";refresh();}
}
async function toggle(id){await api("/api/reminders/"+id,{method:"PATCH"});refresh();}
async function del(id){if(confirm("Энэ бүртгэлийг устгах уу?")){await api("/api/reminders/"+id,{method:"DELETE"});refresh();}}
refresh();
</script>{% endblock %}""",
    "calendar": r"""{% extends "base" %}{% block body %}
<div class="split">
 <section class="panel">
  <div class="cal-head"><button class="btn ghost" onclick="shift(-1)">← Өмнөх</button><h2 id="ct"></h2><button class="btn ghost" onclick="shift(1)">Дараах →</button></div>
  <div class="cal" id="cal"></div>
 </section>
 <section class="panel"><h2 id="dt">Өдрийн хуваарь</h2><div id="dl"></div></section>
</div>
{% endblock %}{% block script %}<script>
const TODAY="{{ today_iso }}";let cur=new Date();cur.setDate(1);let all=[],sel=TODAY;
const pad=n=>String(n).padStart(2,"0");
async function refresh(){all=await api("/api/reminders");draw();}
function shift(d){cur.setMonth(cur.getMonth()+d);draw();}
function pick(k){sel=k;draw();}
function draw(){
 const y=cur.getFullYear(),m=cur.getMonth(),off=(new Date(y,m,1).getDay()+6)%7,days=new Date(y,m+1,0).getDate(),cnt={};
 all.forEach(r=>{const k=r.remind_at.slice(0,10);cnt[k]=(cnt[k]||0)+1;});
 $("#ct").textContent=`${y} оны ${m+1}-р сар`;
 let h=["Да","Мя","Лх","Пү","Ба","Бя","Ня"].map(x=>`<div class="dow">${x}</div>`).join("");
 for(let i=0;i<off;i++)h+="<div></div>";
 for(let d=1;d<=days;d++){const k=`${y}-${pad(m+1)}-${pad(d)}`;
  h+=`<button class="day ${k===TODAY?"today":""} ${k===sel?"sel":""}" onclick="pick('${k}')"><span>${d}</span>${cnt[k]?`<i>${cnt[k]}</i>`:""}</button>`;}
 $("#cal").innerHTML=h;
 const list=all.filter(r=>r.remind_at.startsWith(sel));
 $("#dt").textContent=sel+" өдрийн хуваарь";
 $("#dl").innerHTML=list.length?list.map(r=>`<div class="item"><b>${r.remind_at.slice(11)}</b> — ${esc(r.title)}
  <small><span class="tag" data-cat="${esc(r.category)}">${esc(r.category)}</span> · ${r.done?"Биелсэн":"Хүлээгдэж буй"}</small></div>`).join(""):`<p class="empty">Энэ өдөр бүртгэл алга.</p>`;
}
refresh();
</script>{% endblock %}""",
    "notes": r"""{% extends "base" %}{% block body %}
<section class="panel"><h2>✍️ Шинэ тэмдэглэл</h2>
 <div class="field"><label for="nb">Агуулга</label><textarea id="nb" maxlength="2000" placeholder="Санаа, хийх зүйлс, холбоо барих мэдээлэл…"></textarea></div>
 <button class="btn" onclick="add()">Хадгалах</button><p class="err" id="err"></p>
</section>
<section class="panel"><h2>Хадгалсан тэмдэглэлүүд</h2><div id="nl"></div></section>
{% endblock %}{% block script %}<script>
async function refresh(){
 const rows=await api("/api/notes");
 $("#nl").innerHTML=rows.length?rows.map(r=>`<div class="note"><div><p>${esc(r.body)}</p><small>🕒 ${r.created}</small></div>
  <button class="link danger" onclick="del(${r.id})">Устгах</button></div>`).join(""):`<p class="empty">Тэмдэглэл алга.</p>`;
}
async function add(){const b=$("#nb").value.trim();if(!b){$("#err").textContent="Тэмдэглэлээ бичнэ үү.";return;}
 const r=await post("/api/notes",{body:b});$("#err").textContent=r.error||"";if(!r.error){$("#nb").value="";refresh();}}
async function del(id){if(confirm("Энэ тэмдэглэлийг устгах уу?")){await api("/api/notes/"+id,{method:"DELETE"});refresh();}}
refresh();
</script>{% endblock %}""",
    "chat": r"""{% extends "base" %}{% block body %}
<section class="panel"><h2>🤖 Ухаалаг туслах</h2>
 <div class="chips">
  <button onclick="ask('Өнөөдрийн ажил')">📅 Өнөөдрийн ажил</button>
  <button onclick="ask('Маргаашийн хуваарь')">🌅 Маргаашийн хуваарь</button>
  <button onclick="ask('Дараагийн уулзалт')">⏰ Дараагийн уулзалт</button>
  <button onclick="ask('Хэдэн цаг болов')">🕒 Хэдэн цаг болов</button>
  <button onclick="ask('Тусламж')">💡 Тусламж</button>
 </div>
 <div id="log" aria-live="polite"><div class="msg bot">{{ greeting }}! «сануул 15:30 уулзалт» гэх мэтээр бичиж сануулга нэмж, «өнөөдрийн ажил» гэж хуваариа асууна уу. Бүх боломжийг «тусламж» тушаалаар харна.</div></div>
 <div class="send"><input id="q" aria-label="Мессеж" placeholder="Асуулт эсвэл тушаалаа бичнэ үү…" onkeydown="if(event.key==='Enter')send()"><button class="btn" onclick="send()">Илгээх</button></div>
</section>
{% endblock %}{% block script %}<script>
function put(t,c){const d=document.createElement("div");d.className="msg "+c;d.textContent=t;const l=$("#log");l.appendChild(d);l.scrollTop=l.scrollHeight;}
async function ask(m){put(m,"me");const r=await post("/api/chat",{message:m});put(r.reply,"bot");}
function send(){const q=$("#q"),m=q.value.trim();if(!m)return;q.value="";ask(m);}
</script>{% endblock %}""",
    "help": r"""{% extends "base" %}{% block body %}
<section class="panel"><h2>ℹ️ Системийн танилцуулга</h2>
 <p>Энэ систем нь өдөр тутмын ажил, уулзалт, хуваарийг бүртгэж, цаг болоход сануулдаг. Сануулга нь хуудас нээлттэй байх үед мэдэгдэл хэлбэрээр гарна.</p></section>
<section class="panel"><h2>💬 Туслахад өгөх тушаалын жишээ</h2>
 <div class="scroll"><table class="tbl"><thead><tr><th>Зорилго</th><th>Жишээ</th></tr></thead><tbody>
  <tr><td>Сануулга нэмэх</td><td><code>сануул 15:30 багштай уулзалт</code></td></tr>
  <tr><td>Маргаашийн цаг</td><td><code>маргааш 9 цагт хурал товло</code></td></tr>
  <tr><td>Гарагаар заах</td><td><code>даваа гаригт 10:00 тайлан тушаах</code></td></tr>
  <tr><td>Богино хугацаа</td><td><code>30 минутын дараа эм уухыг сануул</code></td></tr>
  <tr><td>Орой, өглөө</td><td><code>сануул орой 7 цагт дасгал хийх</code></td></tr>
  <tr><td>Хуваарь харах</td><td><code>өнөөдрийн ажил</code> · <code>маргаашийн хуваарь</code> · <code>долоо хоногийн ажил</code></td></tr>
  <tr><td>Ойрын бүртгэл</td><td><code>дараагийн уулзалт</code> · <code>нийт сануулга</code></td></tr>
  <tr><td>Устгах</td><td><code>сүүлийн сануулгыг устга</code></td></tr>
  <tr><td>Цаг, огноо</td><td><code>хэдэн цаг болов</code> · <code>өнөөдөр хэд вэ</code> · <code>маргааш ямар гараг</code></td></tr>
  <tr><td>Тооцоолол</td><td><code>12*(3+4)</code> · <code>25 нэмэх 17</code> · <code>144 хуваах 12</code></td></tr>
  <tr><td>Мэдээлэл</td><td><code>наадам хэзээ вэ</code> · <code>python гэж юу вэ</code> · <code>цаг төлөвлөх зөвлөгөө</code></td></tr>
 </tbody></table></div></section>
<section class="panel"><h2>🏷️ Ангилал</h2>
 <p>Бүртгэл нь гарчгаас хамаарч автоматаар ангилагдана: {% for c in CATS %}<span class="tag" data-cat="{{ c }}">{{ c }}</span> {% endfor %}</p></section>
{% endblock %}""",
}
app.jinja_loader = DictLoader(TEMPLATES)


def view(name, page, title):
    return render_template(name, page=page, title=title)


@app.get("/")
def home():
    return view("home", "home", "Хяналтын самбар")


@app.get("/reminders")
def reminders_page():
    return view("reminders", "rem", "Сануулга")


@app.get("/calendar")
def calendar_page():
    return view("calendar", "cal", "Хуанли")


@app.get("/notes")
def notes_page():
    return view("notes", "notes", "Тэмдэглэл")


@app.get("/chat")
def chat_page():
    return view("chat", "chat", "Ухаалаг туслах")


@app.get("/help")
def help_page():
    return view("help", "help", "Тусламж")


init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
