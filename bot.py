import os, re, json, time, hmac, hashlib, sqlite3, asyncio, html, logging, contextlib, base64
from datetime import datetime, timezone, timedelta
from urllib.parse import parse_qsl, quote
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart, Command, CommandObject, ChatMemberUpdatedFilter, JOIN_TRANSITION
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import promo
from aiogram.types import (ErrorEvent, ChatMemberUpdated, BufferedInputFile, FSInputFile, MenuButtonWebApp, Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove, InlineKeyboardMarkup as IM, InlineKeyboardButton as IB, WebAppInfo)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("haeron")

def env(k, d=""):
    # probel, yangi qator va qo'shtirnoqlarni olib tashlaydi
    return os.environ.get(k, d).strip().strip("\"'").strip()

TOKEN = env("BOT_TOKEN")
BASE = env("WEBAPP_URL").rstrip("/")   # masalan https://xxx.up.railway.app
SUPER = int(env("SUPER_ADMIN_ID", "0") or 0)
CHANNEL = env("CHANNEL_LINK")                    # ixtiyoriy: kursda kanal yozilmagan bo'lsa shu ishlatiladi
VOL = env("RAILWAY_VOLUME_MOUNT_PATH")          # Volume ulangan bo'lsa Railway o'zi beradi
DB = env("DB_PATH") or (os.path.join(VOL, "academy.db") if VOL else "academy.db")
SHOTS = os.path.join(os.path.dirname(DB) or ".", "shots")   # to'lov cheklari shu yerda saqlanadi
PORT = int(env("PORT", "8080"))
TZ = timezone(timedelta(hours=5))                # Toshkent vaqti

bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()
E = html.escape

# ---------- Yordamchi funksiyalar ----------
def fdate(s):
    """Bazadagi UTC vaqtni Toshkent vaqtiga o'giradi: 08.12.2026 14:30"""
    try:
        d = datetime.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(TZ)
        return d.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return str(s or "")
def now_s(): return datetime.now(TZ).strftime("%d.%m.%Y %H:%M")
def cap(s):
    s = str(s or "").strip()
    return s[:1].upper() + s[1:]
def norm_link(s):
    """'' = bo'sh, None = noto'g'ri havola, aks holda https havola."""
    s = (s or "").strip()
    if s in ("", "-", "yo'q", "yoq"): return ""
    if s.startswith("@") and len(s) > 1: return "https://t.me/" + s[1:]
    if s.lower().startswith(("t.me/", "telegram.me/")): return "https://" + s
    return s if s.lower().startswith(("http://", "https://")) else None
def norm_card(s):
    d = re.sub(r"\D", "", s or "")
    if not 13 <= len(d) <= 19: return None
    return " ".join(d[i:i + 4] for i in range(0, len(d), 4))
def last4(n): return re.sub(r"\D", "", n or "")[-4:]

# ---------- Ma'lumotni avtomatik tartiblash ----------
EMO = re.compile(r"^([\u2190-\u2BFF\U0001F000-\U0001FAFF\uFE0F\u200D]+)\s*(.*)$", re.S)
RULES = [
    (("topik", "imtihon", "test", "exam", "ielts", "toefl"), "📝"),
    (("sertifikat", "diplom", "certificate"), "🎓"),
    (("grammatika", "gramatika", "grammar", "qoida"), "✏️"),
    (("gapir", "suhbat", "speaking", "so'zlash", "muloqot", "talaffuz"), "🗣"),
    (("so'z", "söz", "lug'at", "lugat", "vocab"), "🔤"),
    (("tinglash", "listening", "audio", "eshit"), "🎧"),
    (("yozish", "writing", "insho"), "✍️"),
    (("o'qish", "reading", "kitob", "darslik"), "📖"),
    (("vazifa", "mashq", "topshiriq", "homework"), "🏠"),
    (("video", "yozuv", "zoom", "onlayn", "online"), "💻"),
    (("telegram", "guruh", "chat", "jamoa"), "👥"),
    (("ustoz", "o'qituvchi", "mentor", "teacher", "native"), "👨‍🏫"),
    (("bepul", "chegirma", "aksiya", "bonus", "sovg'a"), "🎁"),
    (("natija", "kafolat"), "🎯"),
    (("tarjima", "translation"), "🌐"),
    (("o'yin", "game", "musiqa", "qo'shiq", "kino", "film", "drama"), "🎬"),
    (("savol", "maslahat", "konsultatsiya"), "💬"),
    (("narx", "so'm", "to'lov", "price", "usd"), "💰"),
    (("soat", "daqiqa", "davomiy", "muddat", "hafta", "oy "), "⏰"),
    (("noldan", "boshlang'ich", "boshlovchi", "beginner", "starter"), "🌱"),
]
def _pick(t):
    n = t.lower()
    for q in "ʻʼ’‘`": n = n.replace(q, "'")
    n += " "
    for kws, e in RULES:
        if any(k in n for k in kws): return e
    return "✅"
START = ("topik", "grammatika", "grammar", "gapirish", "speaking", "so'zlar", "lug'at", "vocabulary",
         "tinglash", "listening", "yozish", "writing", "o'qish", "reading", "sertifikat", "imtihon", "ielts", "toefl", "gramatika", "so'z", "söz", "test", "talaffuz")
CONJ = {"va", "hamda", "ham", "and", "&"}
def _kwsplit(p):
    """Tinish belgisiz bitta uzun qatorda 3 va undan ko'p mavzu so'zi bo'lsa, ularni ajratadi."""
    w = p.split()
    def isk(x):
        n = x.lower()
        for q in "ʻʼ’‘`": n = n.replace(q, "'")
        return n.startswith(START)
    idx = [i for i, x in enumerate(w) if isk(x)]
    if len(idx) < 3: return [p]
    bounds = [0] + idx[1:] + [len(w)]
    out = []
    for s, e in zip(bounds, bounds[1:]):
        part = w[s:e]
        while part and part[-1].lower() in CONJ: part = part[:-1]
        while part and part[0].lower() in CONJ: part = part[1:]
        if part: out.append(" ".join(part))
    return out
def info_lines(text):
    """Har bir qator = bitta band. Gapni bo'laklarga bo'lmaydi; faqat mos belgi (emoji) tanlaydi."""
    res = []
    for q in re.split(r"\n+", (text or "").replace("\r", "\n").strip()):
        q = re.sub(r"^[\s\-\*\u2022\u00b7\u25aa\u25cf]+", "", q).strip()
        if not q: continue
        m = EMO.match(q)
        e, t = (m.group(1), m.group(2)) if m else (None, q)
        t = re.sub(r"\s+", " ", t).strip().rstrip(".,;:!").strip()
        if not t: continue
        res.append([e or _pick(t), (t[0].upper() + t[1:])[:200]])
    return res[:15]
def fmt_info(text): return "\n".join(f"{e} {t}" for e, t in info_lines(text))
def info_html(text): return "\n".join(f"{e} {E(t)}" for e, t in info_lines(text))

# ---------- DB ----------
def _conn():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    return c
def rows(sql, a=()):
    with contextlib.closing(_conn()) as c:
        return [dict(r) for r in c.execute(sql, a).fetchall()]
def run(sql, a=()):
    with contextlib.closing(_conn()) as c:
        cur = c.execute(sql, a); c.commit()
        return cur.lastrowid
def run_n(sql, a=()):
    with contextlib.closing(_conn()) as c:
        cur = c.execute(sql, a); c.commit()
        return cur.rowcount
def add_col(t, col, typ):
    if col not in {r["name"] for r in rows(f"PRAGMA table_info({t})")}:
        run(f"ALTER TABLE {t} ADD COLUMN {col} {typ}")
def init():
    d = os.path.dirname(DB)
    if d: os.makedirs(d, exist_ok=True)
    os.makedirs(SHOTS, exist_ok=True)
    run("PRAGMA journal_mode=WAL")
    run("""CREATE TABLE IF NOT EXISTS courses(id INTEGER PRIMARY KEY, title TEXT, lang TEXT, levels TEXT,
        grp TEXT, price TEXT, schedule TEXT, info TEXT, active INTEGER DEFAULT 1)""")
    for col in ("ltime", "place", "platform", "channel", "starts", "reg_until", "fmt", "address", "learn", "lim", "hold_h", "hold_min", "info_text", "learn_text", "info_s1", "info_s2", "learn_s1", "learn_s2"): add_col("courses", col, "TEXT DEFAULT ''")
    # eski "soat" ko'rinishidagi muddatni daqiqaga o'tkazish (bir marta)
    run("UPDATE courses SET hold_min=CAST(CAST(hold_h AS INTEGER)*60 AS TEXT) WHERE COALESCE(hold_min,'')='' AND CAST(hold_h AS INTEGER)>0")
    run("UPDATE courses SET hold_h=''")
    run("CREATE TABLE IF NOT EXISTS admins(tg_id INTEGER PRIMARY KEY)")
    run("""CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY, course_id INTEGER, tg_id INTEGER, username TEXT,
        name TEXT, phone TEXT, src TEXT, status TEXT DEFAULT 'yangi', created TEXT DEFAULT CURRENT_TIMESTAMP)""")
    run("""CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, course_id INTEGER DEFAULT 0, number TEXT, holder TEXT,
        created TEXT DEFAULT CURRENT_TIMESTAMP)""")
    run("""CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, app_id INTEGER, tg_id INTEGER, card_info TEXT, amount TEXT,
        status TEXT DEFAULT 'kutilmoqda', created TEXT DEFAULT CURRENT_TIMESTAMP, decided TEXT)""")
    for col in ("hold_until", "released", "joined", "for_other"): add_col("apps", col, "INTEGER DEFAULT 0")
    add_col("apps", "other_un", "TEXT DEFAULT ''")
    add_col("payments", "link", "TEXT DEFAULT ''")
    add_col("admins", "perms", "TEXT")   # NULL = barcha ruxsatlar (eski adminlar)
    add_col("apps", "reminded", "INTEGER DEFAULT 0"); add_col("apps", "start_sent", "INTEGER DEFAULT 0")
    run("CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, tg_id INTEGER, app_id INTEGER, course_id INTEGER, kind TEXT, text TEXT, created INTEGER, sent INTEGER DEFAULT 0)")
    run("CREATE TABLE IF NOT EXISTS users(tg_id INTEGER PRIMARY KEY, name TEXT, username TEXT)")

def touch(uid, name, un):
    run("INSERT INTO users(tg_id,name,username) VALUES(?,?,?) ON CONFLICT(tg_id) DO UPDATE SET name=excluded.name, username=excluded.username",
        (uid, name or "", un or ""))
def is_admin(uid): return uid == SUPER or bool(rows("SELECT 1 FROM admins WHERE tg_id=?", (uid,)))
def admin_ids(): return {SUPER, *[r["tg_id"] for r in rows("SELECT tg_id FROM admins")]} - {0}
def admin_list():
    ids = []
    for i in [SUPER] + [x["tg_id"] for x in rows("SELECT tg_id FROM admins")]:
        if i and i not in ids: ids.append(i)
    out = []
    for i in ids:
        u = (rows("SELECT * FROM users WHERE tg_id=?", (i,)) or [{}])[0]
        out.append({"tg_id": i, "name": u.get("name") or "", "username": u.get("username") or "", "super": i == SUPER, "perms": sorted(perms_of(i))})
    return out
def resolve_user(txt):
    t = (txt or "").strip()
    if t.isdigit(): return int(t)
    if t.startswith("@"):
        r = rows("SELECT tg_id FROM users WHERE lower(username)=?", (t[1:].lower(),))
        return r[0]["tg_id"] if r else None
    return None
def link(username, uid): return f"https://t.me/{username}" if username else f"tg://user?id={uid}"

CKEYS = ["title", "lang", "levels", "grp", "price", "schedule", "ltime", "starts", "reg_until", "place", "platform", "fmt", "address", "info", "learn", "lim", "hold_min", "info_text", "learn_text", "info_s1", "info_s2", "learn_s1", "learn_s2"]
FIELDS = [("title", "Kurs nomi"), ("lang", "Til"), ("levels", "Daraja"), ("grp", "Guruh kodi"), ("price", "Narx"), ("lim", "🪑 Joylarga limit belgilash"), ("hold_min", "⏰ To'lov muddati"),
          ("schedule", "Dars kunlari"), ("ltime", "Dars soati"), ("starts", "Boshlanish sanasi"), ("reg_until", "Ro'yxat oxirgi sanasi"), ("fmt", "Dars formati"), ("address", "Manzil"), ("platform", "Platforma"),
          ("info", "Kurs haqida (kataklar)"), ("info_text", "Kurs haqida (matn)"), ("learn", "O'rgatiladi (kataklar)"), ("learn_text", "O'rgatiladi (matn)")]
LANGS = ["Koreys tili", "Ingliz tili"]
def insert_course(d):
    # yangi raqam: o'chirilgan kursning arizalari/kartalari yangi kursga o'tib qolmasin
    nid = rows("SELECT MAX(n) m FROM (SELECT MAX(id) n FROM courses UNION ALL SELECT MAX(course_id) FROM apps UNION ALL SELECT MAX(course_id) FROM cards)")[0]["m"]
    return run(f"INSERT INTO courses(id,{','.join(CKEYS)}) VALUES({','.join('?' * (len(CKEYS) + 1))})",
               [(nid or 0) + 1] + [str(d.get(k) or "")[:4000] for k in CKEYS])

UZM = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
def fdd(s):
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)$", str(s or "").strip())
    return f"{int(m[3])}-{UZM[int(m[2]) - 1]} {m[1]}" if m else s
def fdm(s):
    s = str(s or "").strip()
    m = re.match(r"^(\d{4})-(\d\d)$", s)
    if m: return f"{cap(UZM[int(m[2]) - 1])} {m[1]} oyigacha"
    r = fdd(s)
    return f"{r} gacha" if r != s else s
import calendar
def reg_start(c):
    """Boshlanish sanasi: (kun, oy nomi) yoki (None, yozilgan matn)."""
    s = str(c.get("starts") or "").strip()
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)$", s)
    if m and 1 <= int(m[2]) <= 12: return int(m[3]), UZM[int(m[2]) - 1]
    return None, s
def reg_end(c):
    s = str(c.get("reg_until") or "").strip()
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)$", s)
    try:
        if m: return datetime(int(m[1]), int(m[2]), int(m[3])).date()
        m = re.match(r"^(\d{4})-(\d\d)$", s)
        if m: return datetime(int(m[1]), int(m[2]), calendar.monthrange(int(m[1]), int(m[2]))[1]).date()
    except ValueError: pass
    return None
def reg_left(c):
    e = reg_end(c)
    return (e - datetime.now(TZ).date()).days if e else None
def reg_closed(c):
    d = reg_left(c); return d is not None and d < 0
def left_txt(c):
    d = reg_left(c)
    if d is None: return ""
    return "🔒 Ro'yxat yopilgan" if d < 0 else ("🔥 Bugun oxirgi kun!" if d == 0 else f"⏳ Ro'yxatga {d} kun qoldi")
# ---------- Joylar limiti ----------
# Ro'yxatdan o'tgan o'quvchi joyni vaqtincha band qiladi (odatda 24 soat).
# Chek yuborsa vaqt to'xtaydi; to'lasa va kanalga qo'shilsa joy doimiy bo'ladi.
ADMIN_NICK = "@" + (env("ADMIN_NICK") or "haeron_academy_admin").lstrip("@")
ADMIN_URL = "https://t.me/" + ADMIN_NICK[1:]
ADMIN_LINE = f"👨‍💼 Admin: {ADMIN_NICK}"
FULL_TXT = "Limit to'ldi — ro'yxatdan o'tish tugadi"
FULL_ALERT = f"⛔️ {FULL_TXT}.\n{ADMIN_LINE}"
def norm_lim(s):
    s = str(s or "").strip()
    if s in ("", "-", "0"): return ""
    return str(int(s)) if s.isdigit() and len(s) < 5 else None
def limit_of(c): return int(norm_lim(c.get("lim")) or 0)
MAX_HOLD = 365 * 1440
def hold_of(c):
    """To'lov muddati daqiqada. Bo'sh = 24 soat, 0 = joy avtomatik bo'shatilmaydi."""
    s = str((c or {}).get("hold_min") or "").strip()
    return int(s) if s.isdigit() else 1440
def dur_txt(m):
    d, r = divmod(int(m), 1440); h, mi = divmod(r, 60)
    return " ".join(f"{v} {n}" for v, n in ((d, "kun"), (h, "soat"), (mi, "daqiqa")) if v)
def parse_dur(s):
    """'1 kun 2 soat 30 daqiqa', '0', '-' (= 24 soat). Tushunarsiz bo'lsa None."""
    s = str(s or "").strip().lower()
    if s in ("", "-"): return ""
    if s == "0": return "0"
    rx = r"(\d{1,4})\s*(kun|soat|daqiqa|minut|min)"
    found = re.findall(rx, s)
    if not found or re.sub(rx, "", s).strip(" ,"): return None
    total = sum(int(n) * {"kun": 1440, "soat": 60}.get(u, 1) for n, u in found)
    return str(total) if total <= MAX_HOLD else None
def norm_date(s):
    """'5-yanvar' yoki '05.01.2027' -> '2027-01-05'. Boshqa matn o'zgarmaydi."""
    t = str(s or "").strip().lower()
    today = datetime.now(TZ).date()
    try:
        m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", t)
        if m: return datetime(int(m[3]), int(m[2]), int(m[1])).date().isoformat()
        m = re.fullmatch(r"(\d{1,2})[\s\-]*([a-z]+)(?:\s+(\d{4}))?", t)
        if m and m[2] in UZM:
            d = datetime(int(m[3] or today.year), UZM.index(m[2]) + 1, int(m[1])).date()
            if not m[3] and d < today: d = d.replace(year=d.year + 1)
            return d.isoformat()
    except ValueError: pass
    return str(s or "").strip()
def drop_holds(cid):
    if not hold_of(course_of(cid)): run("UPDATE apps SET hold_until=0 WHERE course_id=?", (cid,))
def now_ts(): return int(time.time())
def fts(t): return datetime.fromtimestamp(t, TZ).strftime("%d.%m.%Y %H:%M")
def has_pay(aid, *st):
    st = st or ("tasdiqlandi",)
    return bool(rows(f"SELECT 1 FROM payments WHERE app_id=? AND status IN ({','.join('?' * len(st))})", (aid, *st)))
def expired(a):
    return bool(a.get("hold_until")) and a["hold_until"] <= now_ts() and not has_pay(a["id"], "tasdiqlandi", "kutilmoqda")
def gone(a): return bool(a.get("released")) or expired(a)
def holders(cid): return [a for a in rows("SELECT * FROM apps WHERE course_id=? AND released=0 ORDER BY id", (cid,)) if not expired(a)]
def taken(cid): return len(holders(cid))
def seats_left(c):
    n = limit_of(c)
    return max(n - taken(c.get("id")), 0) if n else None
def is_full(c): return seats_left(c) == 0
def lim_error(cid, lim):
    n = int(lim or 0); t = taken(cid)
    if n and n < t:
        return f"Hozir {t} ta joy band — limitni {n} qilib bo'lmaydi. Avval «To'lamaganlar»dan ortiqchasini bo'shating."
    return ""
def course_of(cid): return (rows("SELECT * FROM courses WHERE id=?", (cid,)) or [None])[0]
def think_text(c):
    return (f"⚠️ <b>Diqqat:</b> ro'yxatdan o'tsangiz, joy sizga {dur_txt(hold_of(c))}ga band qilinadi. "
            "Shu vaqt ichida to'lov qilmasangiz, joyingiz bo'shatiladi. O'ylab ro'yxatdan o'ting.")
def hold_note(a, c):
    if not (c and limit_of(c) and hold_of(c) and a.get("hold_until")): return ""
    return (f"⚠️ <b>Eslatma:</b> {dur_txt(hold_of(c))} ichida to'lov qilmasangiz, joyingiz bo'shatiladi.\n"
            f"⏰ Oxirgi muddat: <b>{fts(a['hold_until'])}</b>")
def pay_block(a):
    if not course_of(a["course_id"]): return "Bu kurs o'chirilgan. Pul o'tkazmang."
    if gone(a): return f"Joyingiz bo'shatilgan. Pul o'tkazmang — avval qayta ro'yxatdan o'ting. {ADMIN_LINE}"
    return ""
def set_hold(aid, c):
    t = now_ts() + hold_of(c) * 60 if c and limit_of(c) and hold_of(c) else 0
    run("UPDATE apps SET hold_until=?, released=0 WHERE id=?", (t, aid))

async def tell(uid, text, kb=None):
    try: await bot.send_message(uid, text, reply_markup=kb)
    except Exception: log.warning("Xabar yuborilmadi: %s", uid)

async def release(aid, by_admin=False):
    """Joyni bo'shatadi va o'quvchiga xabar beradi."""
    if not run_n("UPDATE apps SET released=?, hold_until=0, joined=0 WHERE id=? AND released=0", (now_ts(), aid)): return False
    a = get_app(aid)
    why = "Admin joyingizni bo'shatdi." if by_admin else "To'lov muddati tugadi."
    await tell(a["tg_id"], f"⌛️ <b>Joyingiz bo'shatildi.</b>\n📚 {E(a.get('title') or '')} — {E(a.get('grp') or '')}\n{why} "
               "Bo'sh joy bo'lsa, qayta ro'yxatdan o'tishingiz mumkin.\nTo'lov qilgan bo'lsangiz, admin bilan bog'laning.\n\n" + ADMIN_LINE)
    if not by_admin:
        for x in admin_ids():
            await tell(x, f"⌛️ Joy avtomatik bo'shatildi: <b>{E(a['name'])}</b> — {E(a.get('title') or '')} ({E(a.get('grp') or '')})")
    return True

async def sweep():
    """Muddati o'tganlarni bo'shatadi; limit keyin qo'yilgan bo'lsa, to'lamaganlarga muddat beradi."""
    q = ("SELECT a.* FROM apps a JOIN courses c ON c.id=a.course_id WHERE a.released=0 AND a.src!='Admin' AND NOT EXISTS"
         "(SELECT 1 FROM payments p WHERE p.app_id=a.id AND p.status IN ('tasdiqlandi','kutilmoqda'))")
    for a in rows(q):
        c = course_of(a["course_id"])
        if not limit_of(c) or not hold_of(c):
            if a["hold_until"]: run("UPDATE apps SET hold_until=0 WHERE id=?", (a["id"],))
        elif not a["hold_until"]:
            set_hold(a["id"], c)
            await tell(a["tg_id"], f"📚 <b>{E(c['title'])}</b>\n" + hold_note(get_app(a["id"]), c), pay_kb(a["id"]))
        elif a["hold_until"] <= now_ts():
            await release(a["id"])

async def sweep_loop():
    while True:
        try: await sweep()
        except Exception: log.exception("Joylarni tekshirishda xato")
        await asyncio.sleep(5)

# ---------- Ruxsatlar va eslatmalar ----------
PERMS = {"kurslar": "Kurslar va joylar", "arizalar": "Arizalar", "tolovlar": "To'lovlar", "kartalar": "Kartalar",
         "eslatmalar": "Eslatmalar tarixi", "yuborish": "Eslatma yuborish", "adminlar": "Admin qo'shish", "zaxira": "Zaxira nusxa"}
def perms_of(uid):
    if uid == SUPER: return set(PERMS)
    r = rows("SELECT perms FROM admins WHERE tg_id=?", (uid,))
    if not r: return set()
    return set(PERMS) if r[0]["perms"] is None else set(r[0]["perms"].split(",")) & set(PERMS)
API_PERM = {"course": "kurslar", "preview": "kurslar", "seats": "kurslar", "seat": "kurslar", "apps": "arizalar", "app": "arizalar",
            "pays": "tolovlar", "pay": "tolovlar", "shot": "tolovlar", "cards": "kartalar", "card": "kartalar",
            "admins": "adminlar", "admin": "adminlar", "notes": "eslatmalar", "send": "yuborish", "backup": "zaxira"}
CB_PERM = {k: p for p, ks in {"kurslar": "nc ac ae at ad ed ef elg sg st sad sa pr pp px", "arizalar": "apps ok", "tolovlar": "pays pok pno",
           "kartalar": "cards cn cc cd", "adminlar": "adm rm na", "zaxira": "bk"}.items() for k in ks.split()}

async def notify(uid, app_id, course_id, kind, text, kb=None):
    """Eslatma mini ilovaga saqlanadi va bot lichkasiga yuboriladi."""
    nid = run("INSERT INTO notes(tg_id,app_id,course_id,kind,text,created) VALUES(?,?,?,?,?,?)", (uid, app_id, course_id, kind, text, now_ts()))
    try:
        await bot.send_message(uid, "🔔 <b>Eslatma</b>\n" + E(text), reply_markup=kb)
        run("UPDATE notes SET sent=1 WHERE id=?", (nid,)); return True
    except Exception:
        log.warning("Eslatma yuborilmadi: %s", uid); return False

def uid_of(a):
    """Admin nik bilan qo'shgan o'quvchi botga /start bosgan bo'lsa, niki orqali topiladi."""
    return a["tg_id"] or (resolve_user("@" + a["username"]) if a.get("username") else 0) or 0

def started(c):
    s = c.get("starts") or ""; today = datetime.now(TZ).date().isoformat()
    return bool(re.fullmatch(r"\d{4}-\d\d(-\d\d)?", s)) and s <= today[:len(s)]

def left_words(sec):
    if sec < 3600: return f"{max(1, sec // 60)} daqiqa"
    d, h = divmod(-(-sec // 3600), 24)
    return " ".join(x for x in (f"{d} kun" if d else "", f"{h} soat" if h else "") if x)

async def remind():
    now = now_ts()
    # to'lamaganlarga har 12 soatda
    for a in rows("SELECT a.*, c.title FROM apps a JOIN courses c ON c.id=a.course_id WHERE a.released=0 AND a.tg_id>0 AND a.src!='Admin' "
                  "AND a.hold_until>? AND ?-MAX(COALESCE(a.reminded,0), CAST(strftime('%s',a.created) AS INTEGER))>=43200 "
                  "AND NOT EXISTS(SELECT 1 FROM payments p WHERE p.app_id=a.id AND p.status IN ('tasdiqlandi','kutilmoqda'))", (now, now)):
        run("UPDATE apps SET reminded=? WHERE id=?", (now, a["id"]))
        who = f" ({a['name']} uchun)" if a["for_other"] else ""
        await notify(a["tg_id"], a["id"], a["course_id"], "tolov",
                     f"Siz «{a['title']}» kursiga ro'yxatdan o'tgansiz{who}. Agar {left_words(a['hold_until'] - now)} ichida "
                     "to'lov qilmasangiz, joyingiz bo'shatiladi.", pay_kb(a["id"]))
    # darslar boshlanganda, faqat kanalga qo'shilganlarga, bir marta (boshlanish kunidan 2 kun ichida, 08:00 dan)
    t = datetime.now(TZ)
    if t.hour < 8: return
    since = datetime.fromtimestamp(now - 2 * 86400, TZ).date().isoformat()
    for c in rows("SELECT * FROM courses WHERE length(starts)=10 AND starts BETWEEN ? AND ?", (since, t.date().isoformat())):
        for a in rows("SELECT * FROM apps WHERE course_id=? AND released=0 AND joined=1 AND COALESCE(start_sent,0)=0", (c["id"],)):
            uid = uid_of(a)
            if not uid: continue
            run("UPDATE apps SET start_sent=1 WHERE id=?", (a["id"],))
            extra = f" Dars kunlari: {c['schedule']}." if c.get("schedule") else ""
            if c.get("ltime"): extra += f" Dars soati: {c['ltime']}."
            await notify(uid, a["id"], c["id"], "boshlandi", f"«{c['title']}» kursi darslari boshlandi.{extra}")

async def remind_loop():
    while True:
        try: await remind()
        except Exception: log.exception("Eslatma yuborishda xato")
        await asyncio.sleep(60)

LINE = "━━━━━━━━━━━━━━━"
SECTIONS = (("info", "KURS HAQIDA", "📋", "✨"), ("learn", "KURSDA NIMALAR O'RGATILADI", "🎓", "🚀"))
def block(c, key, title, d1, d2):
    body = "\n\n".join(x for x in (E(str(c.get(key + "_text") or "").strip()), info_html(c.get(key))) if x)
    if not body: return ""
    s1, s2 = c.get(key + "_s1") or d1, c.get(key + "_s2") or d2
    return f"{s1} <b>{title}</b> {s1}\n\n{body}\n\n{s2}{s2}{s2}"
def blocks(c): return [b for b in (block(c, *x) for x in SECTIONS) if b]
def chunks(text, size=3900):
    """Uzun xabarni qatorlar bo'yicha bo'ladi (Telegram chegarasi 4096)."""
    out = [""]
    for l in text.split("\n"):
        while len(l) > size: out.append(l[:size]); l = l[size:]
        if len(out[-1]) + len(l) + 1 > size: out.append(l)
        else: out[-1] += ("\n" if out[-1] else "") + l
    return [x for x in out if x.strip()]
async def send_long(m, text, kb=None):
    parts = chunks(text)
    for i, t in enumerate(parts): await m.answer(t, reply_markup=kb if i == len(parts) - 1 else None)
def kv(e, k, v): return f"{e} {k}: {E(str(v))}\n" if str(v or "").strip() else ""
def card(c, admin=False):
    fl = "🇰🇷" if "koreys" in (c.get("lang") or "").lower() else "🇬🇧"
    t = f"📚 <b>{E(c['title'])}</b>\n{fl} {E(c.get('lang') or '')}  ·  👥 Guruh: <b>{E(c['grp'])}</b>\n"
    lt = left_txt(c)
    if lt: t += f"<b>{lt}</b>\n"
    left = seats_left(c) if c.get("id") else (limit_of(c) or None)
    if left == 0: t += f"<b>⛔️ {FULL_TXT}</b>\n{ADMIN_LINE}\n"
    elif left is not None: t += f"🪑 Bo'sh joy: <b>{left} ta</b>" + f" (jami {limit_of(c)})" + "\n"
    t += LINE + "\n"
    t += kv("🎯", "Daraja", c.get("levels")) + kv("🗓", "Kunlar", c.get("schedule")) + kv("⏰", "Soat", c.get("ltime"))
    t += kv("🧭", "Format", FMT_L.get(c.get("fmt"), "")) + (kv("📍", "Manzil", c.get("address")) if c.get("fmt") in ("oflayn", "aralash") else "")
    t += kv("🚀", "Boshlanadi", fdd(c.get("starts"))) + kv("📝", "Ro'yxat", fdm(c.get("reg_until")))
    t += kv("🖥", "Platforma", c.get("platform"))
    if c.get("price"): t += f"💰 Narx: <b>{E(c['price'])}</b>\n"
    for b in blocks(c): t += f"\n{LINE}\n{b}\n"
    return t

APP_SQL = ("SELECT a.*, c.title, c.grp, c.price, c.lim, c.hold_min, c.channel, c.ltime, c.place, c.platform, c.starts, c.fmt, c.address "
           "FROM apps a LEFT JOIN courses c ON c.id=a.course_id ")
def get_app(aid):
    r = rows(APP_SQL + "WHERE a.id=?", (aid,)); return r[0] if r else None
def last_pay(aid):
    r = rows("SELECT * FROM payments WHERE app_id=? AND status!='eski' ORDER BY id DESC LIMIT 1", (aid,)); return r[0] if r else None
def cards_for(course_id):
    return rows("SELECT * FROM cards WHERE course_id IN (?,0) ORDER BY course_id DESC, id", (course_id,))
FMT_L = {"onlayn": "Onlayn", "oflayn": "Oflayn", "aralash": "Aralash (onlayn + oflayn)"}
def norm_fmt(s):
    n = str(s or "").lower()
    if "aralash" in n: return "aralash"
    if "oflayn" in n or "offlayn" in n or "offline" in n: return "oflayn"
    return "onlayn"
def place_of(f, ad):
    ad = str(ad or "").strip()
    return {"onlayn": "Onlayn", "oflayn": ad or "Oflayn", "aralash": "Onlayn + " + (ad or "Oflayn")}.get(f, "")
def cert_path(i): return os.path.join(SHOTS, f"cert_{int(i)}.jpg")
def save_cert(i, d):
    if d.get("cert_del"):
        with contextlib.suppress(FileNotFoundError): os.remove(cert_path(i))
    img = str(d.get("cert") or "")
    if img.startswith("data:image/") and "," in img:
        raw = base64.b64decode(img.split(",", 1)[1])
        if len(raw) > 4_000_000: raise ValueError("katta rasm")
        with open(cert_path(i), "wb") as f: f.write(raw)
def delete_course(i):
    run("DELETE FROM courses WHERE id=?", (i,)); run("DELETE FROM cards WHERE course_id=?", (i,))
    for p in (cert_path(i), promo_photo(i)):
        with contextlib.suppress(FileNotFoundError): os.remove(p)
def is_online(c):
    f = str(c.get("fmt") or "")
    if f: return f != "oflayn"
    pl = str(c.get("place") or "").lower()
    return not pl.strip() or "onlayn" in pl or "online" in pl
def channel_of(c): return norm_link(c.get("channel")) or norm_link(CHANNEL) or ""
PAY_LABEL = {None: "To'lov qilinmagan", "kutilmoqda": "Tekshirilmoqda", "tasdiqlandi": "Tasdiqlangan", "rad etildi": "Rad etilgan"}
PAY_ICON = {None: "⚪️", "kutilmoqda": "⏳", "tasdiqlandi": "✅", "rad etildi": "❌"}

def accepted_text(a):
    return (f"✅ <b>Ariza qabul qilindi!</b>\n{LINE}\n📚 {E(a.get('title') or '?')}\n👥 Guruh kodi: <b>{E(a.get('grp') or '')}</b>\n{LINE}\n\n"
            "Keyingi qadam — 💳 to'lov qilish. To'lovingiz tasdiqlangach, kanal havolasi shu yerga yuboriladi "
            "va kanalga o'zingiz qo'shilasiz.")
def pay_kb(aid): return IM(inline_keyboard=[[IB(text="💳 To'lov qilish", callback_data=f"pay:{aid}")]])
def join_kb(a):
    ch = channel_of(a)
    return IM(inline_keyboard=[[IB(text="📣 Kanalga qo'shilish", url=ch)]]) if ch else None

def norm_nick(s):
    """'' = bo'sh, None = noto'g'ri, aks holda @nik."""
    s = re.sub(r"^(https?://)?(t\.me/|telegram\.me/)", "", str(s or "").strip(), flags=re.I).lstrip("@")
    if not s: return ""
    return "@" + s if re.fullmatch(r"[A-Za-z0-9_]{4,32}", s) else None
def who_line(a): return f"👤 Kim uchun: <b>{E(a['name'])}</b>\n" if a.get("for_other") else ""
INFO_URL = ADMIN_URL + "?text=" + quote("Assalomu alaykum, kurslar bo'yicha ma'lumot olmoqchi edim.")
def admin_reg_url(c):
    t = f"Assalomu alaykum, «{c.get('title') or ''}» kursiga yozilmoqchi edim."
    return ADMIN_URL + "?text=" + quote(t)
def good_phone(p): return 9 <= len(re.sub(r"\D", "", str(p or ""))) <= 15
async def make_app(course_id, user, name, phone, src, other=False, other_un=""):
    """(ariza_id, yangi_mi). Bir kursga ikkinchi marta ariza yaratmaydi."""
    c = rows("SELECT * FROM courses WHERE id=?", (course_id,))
    if not c: return 0, False
    c = c[0]
    if other:   # boshqa uchun: bir xil ismli ariza takrorlanmaydi, aks holda har safar yangi ariza
        old = [x for x in rows("SELECT * FROM apps WHERE tg_id=? AND course_id=? AND for_other=1 AND name=? ORDER BY id DESC", (user["id"], course_id, name)) if not gone(x)][:1]
    else:
        old = rows("SELECT * FROM apps WHERE tg_id=? AND course_id=? AND for_other=0 ORDER BY id DESC LIMIT 1", (user["id"], course_id))
    un = user.get("username")
    if old and not gone(old[0]):
        if not other: run("UPDATE apps SET name=?, phone=? WHERE id=?", (name, phone, old[0]["id"]))
        return old[0]["id"], False
    if not c["active"]: return 0, False
    if reg_closed(c): return -2, False
    if is_full(c): return -1, False
    if old and not other:   # bo'shatilgan ariza qayta tiklanadi
        aid = old[0]["id"]
        run("UPDATE apps SET name=?, phone=?, username=?, src=?, status='yangi', joined=0, created=CURRENT_TIMESTAMP WHERE id=?", (name, phone, un, src, aid))
        # eski joyning to'lovlari tarixda qoladi, lekin yangi joy uchun qayta to'lanadi
        run("UPDATE payments SET status='eski' WHERE app_id=? AND status IN ('tasdiqlandi','rad etildi')", (aid,))
    else:
        aid = run("INSERT INTO apps(course_id,tg_id,username,name,phone,src,for_other,other_un) VALUES(?,?,?,?,?,?,?,?)",
                  (course_id, user["id"], un, name, phone, src, int(bool(other)), other_un or ""))
    if has_pay(aid): run("UPDATE apps SET released=0, hold_until=0 WHERE id=?", (aid,))
    else: set_hold(aid, c)
    extra = ""; wlabel = "Telegramdan yozish"
    if other:
        wlabel = "Ro‘yxatdan o‘tkazgan odamga yozish"
        extra = f"👥 <b>Boshqa uchun</b> ro'yxatdan o'tkazdi: {E(' '.join(x for x in (user.get('first_name'), user.get('last_name')) if x) or '?')}\n"
        if other_un: extra += f"🔖 Uning nigi: {E(other_un)}\n"
    txt = (f"🆕 <b>Yangi ariza #{aid}</b> ({E(src)})\n📚 {E(c['title'])} — {E(c['grp'])}\n{extra}"
           f"👤 {E(name)}\n📞 {E(phone)}\n🕒 {now_s()}\n💬 <a href=\"{link(un, user['id'])}\">{wlabel}</a>")
    for a in admin_ids():
        try:
            await bot.send_message(a, txt)
            if is_full(c): await bot.send_message(a, f"🔔 <b>{E(c['title'])} — {E(c['grp'])}</b>: limit to'ldi ({taken(course_id)}/{limit_of(c)}).")
        except Exception: pass
    return aid, True

# ---------- To'lov ----------
def pay_full(pid):
    r = rows("""SELECT p.*, a.name, a.phone, a.username, a.course_id, c.title, c.grp, c.channel
                FROM payments p JOIN apps a ON a.id=p.app_id LEFT JOIN courses c ON c.id=a.course_id WHERE p.id=?""", (pid,))
    return r[0] if r else None
def pay_caption(p):
    return (f"💳 <b>To'lov #{p['id']}</b>\n👤 {E(p['name'] or '')}\n📞 {E(p['phone'] or '')}\n"
            f"💬 <a href=\"{link(p['username'], p['tg_id'])}\">Telegramdan yozish</a>\n"
            f"📚 {E(p['title'] or '?')} — guruh {E(p['grp'] or '')}\n💰 {E(p['amount'] or '')}\n"
            f"🏦 {E(p['card_info'] or '')}\n🕒 {fdate(p['created'])}")
async def send_payment_to(chat_id, pid):
    p = pay_full(pid)
    if not p: return
    kb = IM(inline_keyboard=[[IB(text="✅ Tasdiqlash", callback_data=f"pok:{pid}"), IB(text="❌ Rad etish", callback_data=f"pno:{pid}")]]) \
        if p["status"] == "kutilmoqda" else None
    path = os.path.join(SHOTS, f"{pid}.jpg")
    if os.path.exists(path): await bot.send_photo(chat_id, FSInputFile(path), caption=pay_caption(p), reply_markup=kb)
    else: await bot.send_message(chat_id, pay_caption(p), reply_markup=kb)
async def notify_payment(pid):
    for a in admin_ids():
        try: await send_payment_to(a, pid)
        except Exception: log.exception("To'lov xabari yuborilmadi (%s)", a)
async def decide(pid, approve, link=""):
    """To'lovni tasdiqlaydi/rad etadi va o'quvchiga xabar yuboradi. Allaqachon ko'rilgan bo'lsa None."""
    st = "tasdiqlandi" if approve else "rad etildi"
    w = pay_full(pid)
    if not w: return None
    c = course_of(w["course_id"]); a = get_app(w["app_id"])
    if approve and c and w["status"] == "kutilmoqda" and a["released"] and is_full(c): return "full"
    if not run_n("UPDATE payments SET status=?, decided=CURRENT_TIMESTAMP WHERE id=? AND status='kutilmoqda'", (st, pid)): return None
    if approve:
        run("UPDATE apps SET released=0, hold_until=0 WHERE id=?", (a["id"],))
        run("UPDATE payments SET link=? WHERE id=?", (link, pid))
    elif not a["released"] and not has_pay(a["id"], "tasdiqlandi", "kutilmoqda"):
        set_hold(a["id"], c)          # rad etilsa, qayta to'lash uchun yangi muddat
    p = pay_full(pid)
    try:
        if approve:
            head = f"✅ <b>To'lovingiz tasdiqlandi!</b>\n📚 {E(p['title'] or '')} — guruh {E(p['grp'] or '')}\n"
            if is_online(p):
                kb = IM(inline_keyboard=[[IB(text="📣 Kanalga qo'shilish", url=link)]]) if link else None
                txt = head + ("\nKanalga o'zingiz qo'shiling 👇" if kb else "\nAdmin siz bilan tez orada bog'lanadi.")
            else:
                kb = None
                txt = head + "\nDarslar oflayn o'tadi, kanalga qo'shilish shart emas.\n" + kv("📍", "Manzil", p.get("place")) + kv("⏰", "Soat", p.get("ltime")) + kv("🚀", "Boshlanadi", fdd(p.get("starts")))
            await bot.send_message(p["tg_id"], txt, reply_markup=kb)
        else:
            await bot.send_message(p["tg_id"], "❌ <b>To'lovingiz tasdiqlanmadi.</b>\nChek aniq ko'rinmagan yoki summa mos kelmagan bo'lishi mumkin. "
                                   "Chekni qayta yuboring 👇\n\n" + hold_note(get_app(a["id"]), c), reply_markup=IM(inline_keyboard=[[IB(text="💳 Qayta to'lov qilish", callback_data=f"pay:{p['app_id']}")]]))
    except Exception:
        log.exception("O'quvchiga xabar yuborilmadi")
    return p
FULL_ADMIN = "Bu o'quvchining joyi bo'shatilgan va joylar to'lgan! Limitni oshiring yoki to'lovni rad etib, pulni qaytaring."
def make_payment(a, card_id):
    k = rows("SELECT * FROM cards WHERE id=?", (card_id,))
    info = f"{k[0]['holder']} · •••• {last4(k[0]['number'])}" if k else "—"
    return run("INSERT INTO payments(app_id,tg_id,card_info,amount) VALUES(?,?,?,?)", (a["id"], a["tg_id"], info, a.get("price") or ""))

# ---------- BOT ----------
class Apply(StatesGroup): name = State(); phone = State()
class ApplyO(StatesGroup): name = State(); phone = State(); nick = State()
class NewCourse(StatesGroup): title = State(); lang = State(); flow = State()
class NewAdmin(StatesGroup): who = State()
class AddSeat(StatesGroup): nick = State()
class NewCard(StatesGroup): number = State(); holder = State()
class ApproveLink(StatesGroup): link = State()
class Pay(StatesGroup): shot = State()
class EditField(StatesGroup): val = State()
class Promo(StatesGroup): photo = State()

FLOW = [("levels", "Qaysi darajalarga mos? (masalan: TOPIK 1-2 / A1-A2)"),
        ("grp", "Guruh kodi? (masalan: KB1, GB1, KBGB1 — o'zingiz yozasiz)"),
        ("price", "Narxi? (masalan: 400 000 so'm/oy)"),
        ("lim", "Guruhda nechta o'rin bor? (masalan: 15)\nTo'lov qilganlar shu songa yetsa, joylar yopiladi. Cheklovsiz bo'lsa «-» yozing."),
        ("schedule", "Dars kunlari? (masalan: Du-Chor-Juma)"),
        ("ltime", "Dars soati? (masalan: 19:00-20:30)"),
        ("starts", "Darslar qachondan boshlanadi? (masalan: 2027-01-05 yoki 5-yanvar; o'tkazish uchun «-»)"),
        ("reg_until", "Ro'yxatdan o'tish qaysi sanagacha? (masalan: 2027-01-03 yoki 3-yanvar; o'tkazish uchun «-»)"),
        ("fmt", "Dars qanday o'tadi? «Onlayn», «Oflayn» yoki «Aralash» (ham onlayn, ham oflayn) deb yozing."),
        ("address", "Oflayn dars o'tadigan aniq manzilni yozing (shahar, ko'cha, mo'ljal)."),
        ("platform", "Qaysi platformada? (masalan: Zoom / Google Meet / Telegram)"),
        ("info", "Kurs haqida ma'lumot yozing ✍️\nHar qatorga bittadan (Enter bilan) yozing, har qator alohida band bo'ladi. Belgisini o'zim tanlayman. (Ixtiyoriy, o'tkazish uchun «-» yozing)"),
        ("learn", "Kursda nimalar o'rgatiladi? ✍️\nHar qatorga bittadan (Enter bilan) yozing, masalan: Harflar va talaffuz. (Ixtiyoriy, o'tkazish uchun «-» yozing)")]

@dp.update.outer_middleware()
async def touch_mw(handler, event, data):
    u = data.get("event_from_user")
    if u:
        with contextlib.suppress(Exception): touch(u.id, u.full_name, u.username)
    return await handler(event, data)

def menu(uid):
    b = [[IB(text="📚 Kurslar", callback_data="courses"), IB(text="📋 Arizalarim", callback_data="my")]]
    b.append([IB(text="🔔 Eslatmalar", callback_data="notes")])
    if BASE: b.append([IB(text="🚀 Mini ilovani ochish", web_app=WebAppInfo(url=BASE + "/app"))])
    if is_admin(uid): b.append([IB(text="⚙️ Admin panel", callback_data="admin")])
    return IM(inline_keyboard=b)

@dp.message(CommandStart())
async def start(m: Message, state: FSMContext, command: CommandObject):
    await state.clear()
    g = re.fullmatch(r"c(\d{1,9})", command.args or "")   # e'londagi havola
    if g and await send_course(m, int(g[1])): return
    await m.answer("Assalomu alaykum! 👋\n<b>Haeron Academy</b> botiga xush kelibsiz.\n\n🇰🇷 Koreys va 🇬🇧 ingliz tili kurslari haqida bilib oling va ro'yxatdan o'ting 👇", reply_markup=menu(m.from_user.id))

@dp.callback_query(F.data == "home")
async def home(c: CallbackQuery, state: FSMContext):
    await state.clear(); await c.message.answer("🏠 <b>Bosh menyu</b>", reply_markup=menu(c.from_user.id)); await c.answer()

@dp.callback_query(F.data == "courses")
async def courses(c: CallbackQuery):
    cs = rows("SELECT * FROM courses WHERE active=1")
    if not cs: await c.message.answer("Hozircha kurslar yo'q. Keyinroq qaytib keling."); return await c.answer()
    kb = [[IB(text=f"{'🇰🇷' if 'koreys' in (x['lang'] or '').lower() else '🇬🇧'} {x['title']} · {x['grp']}", callback_data=f"c:{x['id']}")] for x in cs]
    for x, b in zip(cs, kb):
        if is_full(x): b[0] = IB(text=f"⛔️ {x['title']} · {FULL_TXT}", callback_data=f"c:{x['id']}")
    kb.insert(0, [IB(text="💬 Kurslar haqida ma'lumot olish", url=INFO_URL)])
    await c.message.answer("📚 <b>Kursni tanlang:</b>", reply_markup=IM(inline_keyboard=kb)); await c.answer()

async def send_course(m, cid):
    r = rows("SELECT * FROM courses WHERE id=? AND active=1", (cid,))
    if not r: return False
    mine = rows("SELECT * FROM apps WHERE tg_id=? AND course_id=? AND for_other=0 ORDER BY id DESC LIMIT 1", (m.chat.id, cid))
    full = False
    if mine and not gone(mine[0]): first = IB(text="✅ Siz ro'yxatdan o'tgansiz", callback_data="my")
    elif is_full(r[0]): full = True; first = IB(text="⛔️ Limit to'ldi — ro'yxat tugadi", callback_data="full")
    elif reg_closed(r[0]): first = IB(text="🔒 Ro'yxat yopilgan", callback_data="closed")
    else: first = IB(text="✍️ Ro'yxatdan o'tish", callback_data=f"ap:{cid}")
    rowsb = [[first]]
    if full: rowsb.append([IB(text="💬 Adminga yozish", url=ADMIN_URL)])
    else:
        if not reg_closed(r[0]): rowsb.append([IB(text="👥 Boshqa odam uchun ro'yxatdan o'tish", callback_data=f"ao:{cid}")])
        rowsb.append([IB(text="👨‍💼 Admin orqali ro'yxatdan o'tish", url=admin_reg_url(r[0]))])
    if os.path.exists(cert_path(cid)): rowsb.append([IB(text="👨‍🏫 O'qituvchi sertifikati", callback_data=f"cert:{cid}")])
    rowsb.append([IB(text="⬅️ Kurslar ro'yxati", callback_data="courses")])
    await send_long(m, card(r[0]), IM(inline_keyboard=rowsb)); return True

@dp.callback_query(F.data.startswith("c:"))
async def course(c: CallbackQuery):
    if not await send_course(c.message, int(c.data[2:])): return await c.answer("Kurs topilmadi")
    await c.answer()

@dp.callback_query(F.data == "full")
async def full_cb(c: CallbackQuery): await c.answer(FULL_ALERT, show_alert=True)

@dp.callback_query(F.data.startswith("cert:"))
async def cert(c: CallbackQuery):
    path = cert_path(int(c.data[5:]))
    if not os.path.exists(path): return await c.answer("Sertifikat topilmadi", show_alert=True)
    await c.message.answer_photo(FSInputFile(path), caption="👨‍🏫 O'qituvchi sertifikati"); await c.answer()

@dp.callback_query(F.data == "closed")
async def closed_cb(c: CallbackQuery): await c.answer("Bu kursga ro'yxatdan o'tish yopilgan", show_alert=True)

@dp.callback_query(F.data.startswith("ap:"))
async def ap(c: CallbackQuery, state: FSMContext):
    cid = int(c.data[3:])
    _c = rows("SELECT * FROM courses WHERE id=?", (cid,))
    if not _c: return await c.answer("Kurs topilmadi", show_alert=True)
    _old = rows("SELECT * FROM apps WHERE tg_id=? AND course_id=? AND for_other=0 ORDER BY id DESC LIMIT 1", (c.from_user.id, cid))
    if _old and not gone(_old[0]): return await c.answer("Siz bu kursga allaqachon ro'yxatdan o'tgansiz. «Arizalarim»ga qarang.", show_alert=True)
    if not _c[0]["active"]: return await c.answer("Kurs topilmadi", show_alert=True)
    if reg_closed(_c[0]): return await c.answer("Bu kursga ro'yxatdan o'tish yopilgan", show_alert=True)
    if is_full(_c[0]): return await c.answer(FULL_ALERT, show_alert=True)
    await state.set_state(Apply.name); await state.update_data(cid=int(c.data[3:]))
    if _c and limit_of(_c[0]) and hold_of(_c[0]): await c.message.answer(think_text(_c[0]))
    await c.message.answer("Ism va familiyangizni yozing:"); await c.answer()

@dp.message(Apply.name)
async def ap_name(m: Message, state: FSMContext):
    if not m.text: return await m.answer("Ismingizni matn bilan yozing:")
    await state.update_data(name=m.text); await state.set_state(Apply.phone)
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📞 Raqamni yuborish", request_contact=True)]], resize_keyboard=True, one_time_keyboard=True)
    await m.answer("Telefon raqamingizni yuboring yoki yozing:", reply_markup=kb)

@dp.message(Apply.phone)
async def ap_phone(m: Message, state: FSMContext):
    phone = m.contact.phone_number if m.contact else m.text
    if not good_phone(phone): return await m.answer("Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67 — yoki tugma orqali yuboring:")
    d = await state.get_data(); await state.clear()
    aid, new = await make_app(d["cid"], m.from_user.model_dump(), d["name"], phone, "Bot")
    if aid == -1: return await m.answer(FULL_ALERT, reply_markup=ReplyKeyboardRemove())
    if aid == -2: return await m.answer("Bu kursga ro'yxatdan o'tish yopilgan.", reply_markup=ReplyKeyboardRemove())
    if not aid:
        return await m.answer("Kurs topilmadi.", reply_markup=ReplyKeyboardRemove())
    a = get_app(aid)
    head = accepted_text(a) if new else "ℹ️ Siz bu kursga allaqachon ariza topshirgansiz."
    note = "" if has_pay(aid, "tasdiqlandi", "kutilmoqda") else hold_note(a, course_of(a["course_id"]))
    if note: head += "\n\n" + note
    await m.answer(head, reply_markup=ReplyKeyboardRemove())
    await m.answer("Keyingi qadamni tanlang:", reply_markup=IM(inline_keyboard=[
        [IB(text="💳 To'lov qilish", callback_data=f"pay:{aid}")], [IB(text="🏠 Bosh menyu", callback_data="home")]]))

# ---- boshqa odam uchun ro'yxatdan o'tish ----
SKIP = "⏭ O'tkazib yuborish"
def skip_kb(): return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=SKIP)]], resize_keyboard=True, one_time_keyboard=True)

@dp.callback_query(F.data.startswith("ao:"))
async def ao(c: CallbackQuery, state: FSMContext):
    cid = int(c.data[3:]); _c = course_of(cid)
    if not _c or not _c["active"]: return await c.answer("Kurs topilmadi", show_alert=True)
    if reg_closed(_c): return await c.answer("Bu kursga ro'yxatdan o'tish yopilgan", show_alert=True)
    if is_full(_c): return await c.answer(FULL_ALERT, show_alert=True)
    await state.set_state(ApplyO.name); await state.update_data(cid=cid)
    if limit_of(_c) and hold_of(_c): await c.message.answer(think_text(_c))
    await c.message.answer("👥 <b>Boshqa odam uchun ro'yxatdan o'tish</b>\n\nKimni yozdirmoqchisiz? Uning ism va familiyasini yozing:"); await c.answer()

@dp.message(ApplyO.name)
async def ao_name(m: Message, state: FSMContext):
    if not m.text: return await m.answer("Ismni matn bilan yozing:")
    await state.update_data(name=m.text.strip()[:80]); await state.set_state(ApplyO.phone)
    await m.answer("📞 Uning telefon raqamini yozing (ixtiyoriy):", reply_markup=skip_kb())

@dp.message(ApplyO.phone)
async def ao_phone(m: Message, state: FSMContext):
    t = (m.contact.phone_number if m.contact else m.text or "").strip()
    if t == SKIP: t = ""
    elif not good_phone(t): return await m.answer("Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67 — yoki o'tkazib yuboring:", reply_markup=skip_kb())
    await state.update_data(phone=t); await state.set_state(ApplyO.nick)
    await m.answer("🔖 Uning Telegram nikini yozing, masalan @ali (ixtiyoriy):", reply_markup=skip_kb())

@dp.message(ApplyO.nick)
async def ao_nick(m: Message, state: FSMContext):
    t = (m.text or "").strip()
    nick = "" if t == SKIP else norm_nick(t)
    if nick is None: return await m.answer("Nik noto'g'ri. Masalan: @ali — yoki o'tkazib yuboring:", reply_markup=skip_kb())
    d = await state.get_data(); await state.clear()
    aid, new = await make_app(d["cid"], m.from_user.model_dump(), d["name"], d.get("phone") or "—", "Bot", other=True, other_un=nick)
    if aid == -1: return await m.answer(FULL_ALERT, reply_markup=ReplyKeyboardRemove())
    if aid == -2: return await m.answer("Bu kursga ro'yxatdan o'tish yopilgan.", reply_markup=ReplyKeyboardRemove())
    if not aid: return await m.answer("Kurs topilmadi.", reply_markup=ReplyKeyboardRemove())
    a = get_app(aid)
    head = (accepted_text(a) + "\n\n" + who_line(a)) if new else "ℹ️ Bu odam shu kursga allaqachon ro'yxatdan o'tkazilgan.\n" + who_line(a)
    note = "" if has_pay(aid, "tasdiqlandi", "kutilmoqda") else hold_note(a, course_of(a["course_id"]))
    if note: head += "\n" + note
    await m.answer(head, reply_markup=ReplyKeyboardRemove())
    await m.answer("Keyingi qadamni tanlang:", reply_markup=IM(inline_keyboard=[
        [IB(text="💳 To'lov qilish", callback_data=f"pay:{aid}")],
        [IB(text="👥 Yana boshqa odam uchun", callback_data=f"ao:{d['cid']}")], [IB(text="🏠 Bosh menyu", callback_data="home")]]))

# ---- o'quvchi: arizalarim va to'lov ----
@dp.callback_query(F.data == "my")
async def my(c: CallbackQuery):
    rs = rows(APP_SQL + "WHERE a.tg_id=? ORDER BY a.id DESC LIMIT 10", (c.from_user.id,))
    if not rs: await c.message.answer("Sizda hali ariza yo'q. «📚 Kurslar» bo'limidan kursni tanlang."); return await c.answer()
    for r in rs:
        p = last_pay(r["id"]); st = p["status"] if p else None
        txt = (f"📚 <b>{E(r['title'] or '?')}</b>\n{who_line(r)}👥 Guruh kodi: <b>{E(r['grp'] or '')}</b>\n🕒 {fdate(r['created'])}\n"
               f"{PAY_ICON[st]} To'lov: {PAY_LABEL[st]}"
               + ("\nKanal havolasi tasdiqlanganda sizga alohida xabarda yuborilgan." if st == "tasdiqlandi" and is_online(r) else ""))
        kb = pay_kb(r["id"]) if st in (None, "rad etildi") else None
        if gone(r):
            txt += f"\n⌛️ Joy bo'shatilgan.\n{ADMIN_LINE}"
            co = course_of(r["course_id"])
            if not co or is_full(co): txt += f"\n⛔️ {FULL_TXT}"; kb = None
            else: kb = IM(inline_keyboard=[[IB(text="✍️ Qayta ro'yxatdan o'tish", callback_data=f"{'ao' if r.get('for_other') else 'ap'}:{r['course_id']}")]])
        elif st in (None, "rad etildi"):
            note = hold_note(r, course_of(r["course_id"]))
            if note: txt += "\n\n" + note
        await c.message.answer(txt, reply_markup=kb)
    await c.answer()

@dp.callback_query(F.data.startswith("pay:"))
async def pay(c: CallbackQuery):
    a = get_app(int(c.data[4:]))
    if not a or a["tg_id"] != c.from_user.id: return await c.answer("Ariza topilmadi", show_alert=True)
    p = last_pay(a["id"])
    if gone(a):
        await c.message.answer("⛔️ " + pay_block(a)); return await c.answer()
    if p and p["status"] == "kutilmoqda":
        await c.message.answer("⏳ To'lovingiz tekshirilmoqda. Tasdiqlangach sizga xabar beramiz."); return await c.answer()
    if p and p["status"] == "tasdiqlandi":
        kb = join_kb(a)
        await c.message.answer("✅ To'lovingiz tasdiqlangan." + (" Kanalga qo'shiling 👇" if kb else ""), reply_markup=kb); return await c.answer()
    why = pay_block(a)
    if why:
        await c.message.answer("⛔️ " + why); return await c.answer()
    cs = cards_for(a["course_id"])
    if not cs:
        await c.message.answer("Hozircha to'lov kartasi qo'shilmagan. Admin tez orada siz bilan bog'lanadi."); return await c.answer()
    t = (f"💳 <b>To'lov</b>\n📚 {E(a['title'] or '')} — guruh <b>{E(a['grp'] or '')}</b>\n💰 Summa: <b>{E(a['price'] or '')}</b>\n\n"
         "Quyidagi kartaga o'tkazing (raqamni bosib nusxalang):\n\n")
    for i, k in enumerate(cs, 1): t += f"<b>{i}.</b> <code>{E(k['number'])}</code>\n👤 {E(k['holder'])}\n\n"
    t += "To'lovdan keyin «To'lov qildim» tugmasini bosing va chek skrinshotini yuboring."
    kb = [[IB(text=("✅ To'lov qildim" if len(cs) == 1 else f"✅ To'lov qildim · {k['holder']}"), callback_data=f"pd:{a['id']}:{k['id']}")] for k in cs]
    await c.message.answer(t, reply_markup=IM(inline_keyboard=kb)); await c.answer()

@dp.callback_query(F.data.startswith("pd:"))
async def pd(c: CallbackQuery, state: FSMContext):
    _, aid, cid = c.data.split(":"); a = get_app(int(aid))
    if not a or a["tg_id"] != c.from_user.id: return await c.answer("Ariza topilmadi", show_alert=True)
    await state.set_state(Pay.shot); await state.update_data(aid=a["id"], cid=int(cid))
    await c.message.answer("📸 To'lov chekining skrinshotini rasm qilib yuboring.\nBekor qilish: /start"); await c.answer()

@dp.message(Pay.shot, F.photo | F.document)
async def pay_shot(m: Message, state: FSMContext):
    f = m.photo[-1] if m.photo else m.document
    if m.document and not (m.document.mime_type or "").startswith("image/"):
        return await m.answer("Iltimos, chekni rasm (skrinshot) qilib yuboring.")
    d = await state.get_data(); await state.clear()
    a = get_app(d["aid"])
    if not a: return await m.answer("Ariza topilmadi.")
    p = last_pay(a["id"])
    if p and p["status"] in ("kutilmoqda", "tasdiqlandi"):
        return await m.answer("Bu ariza uchun to'lov allaqachon yuborilgan.", reply_markup=menu(m.from_user.id))
    why = pay_block(a)
    if why:
        for x in admin_ids():
            with contextlib.suppress(Exception):
                await bot.send_photo(x, f.file_id, caption=f"⚠️ Joy qolmagan, lekin chek yuborildi.\n👤 {E(a['name'])}\n📞 {E(a['phone'])}\n📚 {E(a.get('title') or '')}\n💬 <a href=\"{link(a['username'], a['tg_id'])}\">Telegramdan yozish</a>") if m.photo else \
                    await bot.send_document(x, f.file_id, caption=f"⚠️ Joy qolmagan, lekin chek yuborildi: {E(a['name'])}, {E(a['phone'])}")
        return await m.answer("⛔️ " + why + "\nPul o'tkazib bo'lgan bo'lsangiz, admin siz bilan bog'lanadi.", reply_markup=menu(m.from_user.id))
    pid = make_payment(a, d["cid"])
    try: await bot.download(f, destination=os.path.join(SHOTS, f"{pid}.jpg"))
    except Exception: log.exception("Chekni saqlab bo'lmadi")
    await m.answer("✅ <b>Chek qabul qilindi!</b>\n⏳ Admin tekshiradi. Tasdiqlangach sizga kanal havolasi yuboriladi.", reply_markup=menu(m.from_user.id))
    await notify_payment(pid)

@dp.message(Pay.shot)
async def pay_shot_bad(m: Message): await m.answer("Iltimos, chekni rasm (skrinshot) qilib yuboring.")

# ---- admin (bot) ----
@dp.callback_query(F.data == "notes")
async def my_notes(c: CallbackQuery):
    ns = rows("SELECT * FROM notes WHERE tg_id=? ORDER BY id DESC LIMIT 10", (c.from_user.id,))
    await c.message.answer("🔔 <b>Eslatmalar</b>\n\n" + ("\n\n".join(f"<i>{fts(n['created'])}</i>\n{E(n['text'])}" for n in ns) or "Hozircha eslatma yo'q."))
    await c.answer()

@dp.callback_query.outer_middleware()
async def perm_mw(handler, c, data):
    p = CB_PERM.get((c.data or "").split(":")[0])
    if p and p not in perms_of(c.from_user.id): return await c.answer("Sizda bu bo'limga ruxsat yo'q", show_alert=True)
    return await handler(c, data)

def adm_kb(): return IM(inline_keyboard=[
    [IB(text="➕ Kurs qo'shish", callback_data="nc"), IB(text="📋 Kurslar", callback_data="ac")],
    [IB(text="📥 Arizalar", callback_data="apps"), IB(text="💳 To'lovlar", callback_data="pays")],
    [IB(text="🏦 Kartalar", callback_data="cards"), IB(text="👤 Adminlar", callback_data="adm")],
    [IB(text="💾 Zaxira nusxa", callback_data="bk")]])

@dp.callback_query(F.data == "admin")
async def admin(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer("Ruxsat yo'q")
    await c.message.answer("⚙️ Admin panel:", reply_markup=adm_kb()); await c.answer()

@dp.callback_query(F.data == "nc")
async def nc(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    await state.set_state(NewCourse.title); await c.message.answer("Kurs nomi? (masalan: Korean 1.0)"); await c.answer()

@dp.message(NewCourse.title)
async def nc1(m: Message, state: FSMContext):
    if not m.text: return await m.answer("Matn yozing.")
    await state.update_data(title=m.text); await state.set_state(NewCourse.lang)
    await m.answer("Til?", reply_markup=IM(inline_keyboard=[[IB(text="🇰🇷 Koreys tili", callback_data="l:Koreys tili"), IB(text="🇬🇧 Ingliz tili", callback_data="l:Ingliz tili")]]))

@dp.callback_query(NewCourse.lang, F.data.startswith("l:"))
async def nc2(c: CallbackQuery, state: FSMContext):
    await state.update_data(lang=c.data[2:], i=0); await state.set_state(NewCourse.flow)
    await c.message.answer(FLOW[0][1]); await c.answer()

@dp.message(NewCourse.flow)
async def nc_flow(m: Message, state: FSMContext):
    if not m.text: return await m.answer("Matn yozing.")
    d = await state.get_data(); i = d["i"]; key = FLOW[i][0]; val = m.text.strip()
    if key == "channel":
        val = norm_link(val)
        if val is None: return await m.answer("Havola noto'g'ri. https://t.me/... yoki @kanal yozing, yoki «-» yuboring.")
    if val == "-": val = ""
    if key == "lim":
        val = norm_lim(val)
        if val is None: return await m.answer("Faqat son yozing (masalan: 15) yoki «-».")
    if key in ("info", "learn"): val = fmt_info(val)
    if key in ("starts", "reg_until"): val = norm_date(val)
    if key == "fmt": val = norm_fmt(val)
    d[key] = val
    j = i + 1
    while j < len(FLOW) and ((FLOW[j][0] == "address" and d.get("fmt") == "onlayn") or (FLOW[j][0] == "platform" and d.get("fmt") == "oflayn")): j += 1
    if j < len(FLOW):
        await state.update_data(**{key: val, "i": j}); return await m.answer(FLOW[j][1])
    await state.clear(); d.pop("i", None); d["place"] = place_of(d.get("fmt"), d.get("address"))
    d["id"] = insert_course(d)
    await send_long(m, "✅ Kurs qo'shildi va o'quvchilarga ko'rinadi:\n\n" + card(d), adm_kb())
    spawn_promo(m.chat.id, d["id"])

@dp.callback_query(F.data == "ac")
async def ac(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    cs = rows("SELECT * FROM courses")
    kb = [[IB(text=f"{'🟢' if x['active'] else '⚪️'} {x['title']} · {x['grp']}", callback_data=f"ae:{x['id']}")] for x in cs]
    await c.message.answer("Kurslar:" if cs else "Kurslar yo'q.", reply_markup=IM(inline_keyboard=kb) if cs else None); await c.answer()

@dp.callback_query(F.data.startswith("ae:"))
async def ae(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    i = int(c.data[3:]); r = rows("SELECT * FROM courses WHERE id=?", (i,))
    if not r: return await c.answer("Yo'q")
    kb = IM(inline_keyboard=[[IB(text="✏️ Tahrirlash", callback_data=f"ed:{i}")],
                             [IB(text="📣 E'lon tayyorlash", callback_data=f"pr:{i}"), IB(text="🪑 Joylar", callback_data=f"st:{i}")],
                             [IB(text="👁 Ko'rsatish/Yashirish", callback_data=f"at:{i}"), IB(text="🗑 O'chirish", callback_data=f"ad:{i}")]])
    await send_long(c.message, card(r[0], admin=True) + f"\n\nHolat: {'faol' if r[0]['active'] else 'yashirin'}", kb); await c.answer()

@dp.callback_query(F.data.startswith("at:"))
async def at(c: CallbackQuery):
    if is_admin(c.from_user.id): run("UPDATE courses SET active=1-active WHERE id=?", (int(c.data[3:]),)); await c.answer("Yangilandi")
@dp.callback_query(F.data.startswith("ad:"))
async def ad(c: CallbackQuery):
    if is_admin(c.from_user.id): delete_course(int(c.data[3:])); await c.answer("O'chirildi")

# kursni tahrirlash
@dp.callback_query(F.data.startswith("ed:"))
async def ed(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    i = int(c.data[3:])
    kb = [[IB(text=lab, callback_data=f"ef:{i}:{k}")] for k, lab in FIELDS]
    await c.message.answer("Nimani o'zgartiramiz?", reply_markup=IM(inline_keyboard=kb)); await c.answer()

@dp.callback_query(F.data.startswith("ef:"))
async def ef(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    _, i, k = c.data.split(":")
    if k == "lang":
        kb = [[IB(text=("🇰🇷 " if n == 0 else "🇬🇧 ") + t, callback_data=f"elg:{i}:{n}") for n, t in enumerate(LANGS)]]
        await c.message.answer("Tilni tanlang:", reply_markup=IM(inline_keyboard=kb)); return await c.answer()
    await state.set_state(EditField.val); await state.update_data(i=int(i), k=k)
    hint = "\n(Tozalash uchun «-» yozing)" if k in ("channel", "ltime", "starts", "reg_until", "place", "platform", "schedule", "levels", "lim", "info", "learn", "info_text", "learn_text") else ""
    if k == "hold_min": hint = "\n(Masalan: 1 kun 2 soat 30 daqiqa. «0» — joy bo'shatilmaydi, «-» — 24 soat)"
    await c.message.answer(f"Yangi qiymatni yozing — {dict(FIELDS)[k]}:{hint}"); await c.answer()

@dp.callback_query(F.data.startswith("elg:"))
async def elg(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    _, i, n = c.data.split(":"); run("UPDATE courses SET lang=? WHERE id=?", (LANGS[int(n)], int(i)))
    await c.message.answer("✅ Yangilandi.", reply_markup=adm_kb()); await c.answer()

@dp.message(EditField.val)
async def ef_val(m: Message, state: FSMContext):
    if not m.text: return await m.answer("Matn yozing.")
    d = await state.get_data(); k = d["k"]; v = m.text.strip()
    if k not in CKEYS: return await state.clear()
    if k == "channel":
        v = norm_link(v)
        if v is None: return await m.answer("Havola noto'g'ri. https://t.me/... yoki @kanal yozing, yoki «-».")
    elif k in ("info", "learn"): v = fmt_info(v)
    elif k == "fmt": v = norm_fmt(v)
    elif k == "hold_min":
        v = parse_dur(v)
        if v is None: return await m.answer("Tushunmadim. Masalan: 1 kun 2 soat 30 daqiqa, yoki 0.")
    elif k in ("starts", "reg_until"): v = "" if v == "-" else norm_date(v)
    elif k == "lim":
        v = norm_lim(v)
        if v is None: return await m.answer("Faqat son yozing yoki «-».")
        if k == "lim" and lim_error(d["i"], v): return await m.answer("⛔️ " + lim_error(d["i"], v))
    elif v == "-": v = ""
    await state.clear(); run(f"UPDATE courses SET {k}=? WHERE id=?", (v[:4000], d["i"]))
    if k == "hold_min": drop_holds(d["i"])
    if k in ("fmt", "address"):
        r = rows("SELECT fmt, address FROM courses WHERE id=?", (d["i"],))[0]
        run("UPDATE courses SET place=? WHERE id=?", (place_of(r["fmt"], r["address"]), d["i"]))
    await m.answer("✅ Yangilandi.", reply_markup=adm_kb())

# arizalar
@dp.callback_query(F.data == "apps")
async def apps(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    rs = rows("""SELECT a.*, c.title, c.grp FROM apps a LEFT JOIN courses c ON c.id=a.course_id ORDER BY a.id DESC LIMIT 15""")
    if not rs: await c.message.answer("Hozircha arizalar yo'q."); return await c.answer()
    def one(r):
        p = last_pay(r["id"]); st = p["status"] if p else None
        return (f"{'✅' if r['status'] != 'yangi' else '🆕'} <b>Ariza #{r['id']}</b>\n📚 {E(r['title'] or '?')} — <b>{E(r['grp'] or '')}</b>\n"
                f"{'👥 Boshqa uchun ro' + chr(39) + 'yxatdan o' + chr(39) + 'tkazilgan' + chr(10) if r.get('for_other') else ''}👤 {E(r['name'])}\n📞 {E(r['phone'])}\n🕒 {fdate(r['created'])}\n📲 Manba: {E(cap(r['src']))}\n"
                f"{PAY_ICON[st]} To'lov: {PAY_LABEL[st]}\n{'⌛️ Joy bo‘shatilgan' + chr(10) if gone(r) else ''}💬 <a href=\"{link(r['username'], r['tg_id'])}\">Telegramdan yozish</a>")
    t = ("\n" + LINE + "\n").join(one(r) for r in rs)
    kb = [[IB(text=f"✅ #{r['id']} ko'rildi", callback_data=f"ok:{r['id']}")] for r in rs if r["status"] == "yangi"]
    await c.message.answer(t, reply_markup=IM(inline_keyboard=kb) if kb else None); await c.answer()

@dp.callback_query(F.data.startswith("ok:"))
async def ok(c: CallbackQuery):
    if is_admin(c.from_user.id): run("UPDATE apps SET status='ko''rildi' WHERE id=?", (int(c.data[3:]),)); await c.answer("Belgilandi")

# to'lovlar
@dp.callback_query(F.data == "pays")
async def pays(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    rs = rows("SELECT id FROM payments WHERE status='kutilmoqda' ORDER BY id LIMIT 10")
    if not rs: await c.message.answer("Kutilayotgan to'lov yo'q ✅"); return await c.answer()
    for x in rs: await send_payment_to(c.message.chat.id, x["id"])
    await c.answer()

@dp.callback_query(F.data.startswith("pok:") | F.data.startswith("pno:"))
async def pdec(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    approve = c.data.startswith("pok:")
    if approve:
        w = pay_full(int(c.data[4:]))
        x = rows("SELECT * FROM courses WHERE id=?", (w["course_id"],)) if w else []
        if x and w["status"] == "kutilmoqda" and get_app(w["app_id"])["released"] and is_full(x[0]): return await c.answer(FULL_ADMIN, show_alert=True)
        await state.set_state(ApproveLink.link); await state.update_data(pid=int(c.data[4:]))
        await c.message.answer("📣 Kanal havolasini yuboring, u o'quvchiga botdan yuboriladi.\n(masalan: https://t.me/+abc... yoki @kanal)\nHavolasiz tasdiqlash uchun «-» yozing.")
        return await c.answer()
    p = await decide(int(c.data[4:]), approve)
    if p == "full": return await c.answer(FULL_ADMIN, show_alert=True)
    if not p: return await c.answer("Bu to'lov allaqachon ko'rib chiqilgan", show_alert=True)
    await c.answer("Tasdiqlandi" if approve else "Rad etildi")
    mark = f"\n\n{'✅ Tasdiqlandi' if approve else '❌ Rad etildi'} — {E(c.from_user.full_name)}"
    with contextlib.suppress(Exception):
        if c.message.photo: await c.message.edit_caption(caption=(c.message.html_text or "") + mark, reply_markup=None)
        else: await c.message.edit_text((c.message.html_text or "") + mark, reply_markup=None)

@dp.message(ApproveLink.link)
async def approve_link(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id) or not m.text: return
    ln = norm_link(m.text)
    if ln is None: return await m.answer("Havola noto'g'ri. https://t.me/... yoki @kanal yozing, yoki «-».")
    d = await state.get_data(); await state.clear()
    p = await decide(d["pid"], True, ln)
    if p == "full": return await m.answer("⛔️ " + FULL_ADMIN)
    await m.answer(("✅ Tasdiqlandi" + (" va havola o'quvchiga yuborildi." if ln else ".")) if p else "Bu to'lov allaqachon ko'rib chiqilgan.")

# kartalar
@dp.callback_query(F.data == "cards")
async def cards_menu(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    cs = rows("SELECT k.*, c.title, c.grp FROM cards k LEFT JOIN courses c ON c.id=k.course_id ORDER BY k.id")
    t = "🏦 <b>To'lov kartalari</b>\n\n" + ("\n\n".join(
        f"<code>{E(k['number'])}</code>\n👤 {E(k['holder'])}\n📚 {'Hamma kurslar' if not k['course_id'] else E((k['title'] or '?') + ' — ' + (k['grp'] or ''))}" for k in cs) if cs else "Hali karta qo'shilmagan.")
    kb = [[IB(text=f"🗑 {last4(k['number'])} · {k['holder']}", callback_data=f"cd:{k['id']}")] for k in cs]
    kb.append([IB(text="➕ Karta qo'shish", callback_data="cn")])
    await c.message.answer(t, reply_markup=IM(inline_keyboard=kb)); await c.answer()

@dp.callback_query(F.data == "cn")
async def cn(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    kb = [[IB(text="🌐 Hamma kurslar uchun", callback_data="cc:0")]] + [
        [IB(text=f"{x['title']} · {x['grp']}", callback_data=f"cc:{x['id']}")] for x in rows("SELECT id,title,grp FROM courses")]
    await c.message.answer("Karta qaysi kurs uchun?", reply_markup=IM(inline_keyboard=kb)); await c.answer()

@dp.callback_query(F.data.startswith("cc:"))
async def cc(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    await state.set_state(NewCard.number); await state.update_data(course_id=int(c.data[3:]))
    await c.message.answer("Karta raqamini yozing (16 xonali):"); await c.answer()

@dp.message(NewCard.number)
async def cc1(m: Message, state: FSMContext):
    n = norm_card(m.text)
    if not n: return await m.answer("Karta raqami noto'g'ri. Faqat raqamlarni yozing (16 ta).")
    await state.update_data(number=n); await state.set_state(NewCard.holder)
    await m.answer("Karta egasining ism va familiyasini yozing:")

@dp.message(NewCard.holder)
async def cc2(m: Message, state: FSMContext):
    h = (m.text or "").strip()
    if len(h) < 3: return await m.answer("Ism va familiyani yozing.")
    d = await state.get_data(); await state.clear()
    run("INSERT INTO cards(course_id,number,holder) VALUES(?,?,?)", (d["course_id"], d["number"], h[:60]))
    await m.answer("✅ Karta qo'shildi.", reply_markup=adm_kb())

@dp.callback_query(F.data.startswith("cd:"))
async def cdel(c: CallbackQuery):
    if is_admin(c.from_user.id): run("DELETE FROM cards WHERE id=?", (int(c.data[3:]),)); await c.answer("O'chirildi")

# adminlar
@dp.callback_query(F.data == "adm")
async def adm_list(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    al = admin_list()
    t = "👤 <b>Adminlar</b>\n\n" + "\n".join(
        f"• {E(x['name'] or 'Ismi noma’lum')}{' @' + E(x['username']) if x['username'] else ''} — <code>{x['tg_id']}</code>{' (asosiy)' if x['super'] else ''}" for x in al)
    kb = [[IB(text=f"❌ {x['name'] or x['tg_id']}", callback_data=f"rm:{x['tg_id']}")] for x in al if not x["super"]]
    kb.append([IB(text="➕ Admin qo'shish", callback_data="na")])
    await c.message.answer(t, reply_markup=IM(inline_keyboard=kb)); await c.answer()

@dp.callback_query(F.data.startswith("rm:"))
async def adm_rm(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    i = int(c.data[3:])
    if i == SUPER: return await c.answer("Asosiy adminni olib bo'lmaydi", show_alert=True)
    if not perms_of(i) <= perms_of(c.from_user.id): return await c.answer("Bu adminning ruxsatlari siznikidan ko'p", show_alert=True)
    run("DELETE FROM admins WHERE tg_id=?", (i,)); await c.answer("Olib tashlandi")

@dp.callback_query(F.data == "na")
async def na(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    await state.set_state(NewAdmin.who)
    await c.message.answer("Yangi adminning Telegram ID raqamini yoki @username ini yozing, yoki uning xabarini forward qiling.\n(ID ni @userinfobot orqali bilish mumkin; @username ishlashi uchun u botga /start bosgan bo'lishi kerak)"); await c.answer()

@dp.message(NewAdmin.who)
async def na1(m: Message, state: FSMContext):
    if "adminlar" not in perms_of(m.from_user.id): return await state.clear()
    fo = getattr(m, "forward_origin", None)
    uid = getattr(getattr(fo, "sender_user", None), "id", None) or resolve_user(m.text)
    if not uid: return await m.answer("Topilmadi. ID raqam yozing, @username yozing yoki forward qiling.")
    await state.clear(); run("INSERT OR IGNORE INTO admins(tg_id,perms) VALUES(?,?)", (uid, ",".join(perms_of(m.from_user.id))))
    await m.answer(f"✅ {uid} admin qilindi.", reply_markup=adm_kb())
    with contextlib.suppress(Exception): await bot.send_message(uid, "Siz Haeron Academy botiga admin qilindingiz. /start bosing.")

@dp.error()
async def on_error(e: ErrorEvent):
    log.exception("Handler xatosi: %s", e.exception)
    return True

# ---- joylarni boshqarish ----
def seat_state(a):
    if a["released"] or expired(a): return "off"
    if a.get("src") == "Admin": return "joined"   # admin o'zi qo'shgan: kanalda deb hisoblanadi
    if has_pay(a["id"]): return "joined" if a["joined"] else "paid"
    if has_pay(a["id"], "kutilmoqda"): return "check"
    return "hold"
GROUPS = {"joined": "✅ Kanalda", "check": "🔎 Tekshiruvda", "hold": "❌ To'lamaganlar"}
def group_of(state): return "joined" if state == "paid" else state   # to'laganlar «Kanalda» ro'yxatida
def seat_info(cid):
    c = course_of(cid)
    if not c: return None
    people = []
    for a in holders(cid):
        people.append({"id": a["id"], "name": a["name"], "phone": a["phone"], "state": seat_state(a),
                       "until": fts(a["hold_until"]) if a["hold_until"] and seat_state(a) == "hold" else "",
                       "link": link(a["username"], a["tg_id"])})
    return {"id": cid, "title": c["title"], "grp": c["grp"], "lim": limit_of(c), "hold": hold_of(c),
            "taken": len(people), "left": seats_left(c), "people": people,
            "counts": {k: sum(group_of(x["state"]) == k for x in people) for k in GROUPS}}
def add_seat(cid, nick):
    """Admin qo'shgan foydalanuvchi: joy band bo'ladi, «Kanalda» ro'yxatiga tushadi."""
    c = course_of(cid)
    if not c: return "Kurs topilmadi"
    if is_full(c): return "Limit to'lgan — bo'sh joy qolmadi"
    if any((a.get("username") or "").lower() == nick[1:].lower() for a in holders(cid)): return "Bu nik shu kursda allaqachon bor"
    run("INSERT INTO apps(course_id,tg_id,username,name,phone,src,status,joined) VALUES(?,?,?,?,?,?,?,?)",
        (cid, 0, nick[1:], nick, "—", "Admin", "ko'rildi", 1))
    return ""

async def seat_action(aid, act):
    a = get_app(aid)
    if not a: return "Ariza topilmadi"
    c = course_of(a["course_id"])
    if act == "release":
        return "" if await release(aid, True) else "Bu joy allaqachon bo'shatilgan"
    if gone(a): return "Bu joy allaqachon bo'shatilgan"
    if act == "extend":
        if has_pay(aid, "tasdiqlandi", "kutilmoqda") or not a["hold_until"]: return "Bu arizada muddat yo'q"
        t = a["hold_until"] + hold_of(c) * 60
        run("UPDATE apps SET hold_until=? WHERE id=?", (t, aid))
        await tell(a["tg_id"], f"⏰ To'lov muddatingiz uzaytirildi: <b>{fts(t)}</b> gacha.")
    elif act == "joined":
        if not has_pay(aid): return "Avval to'lovni tasdiqlang"
        run("UPDATE apps SET joined=1 WHERE id=?", (aid,))
    else: return "Noma'lum amal"
    return ""

def seat_view(cid, group=""):
    d = seat_info(cid); n = d["counts"]
    t = (f"🪑 <b>Joylar — {E(d['title'])} ({E(d['grp'])})</b>\n{LINE}\n"
         f"Limit: <b>{d['lim'] or 'belgilanmagan'}</b> · Band: <b>{d['taken']}</b>" + (f" · Bo'sh: <b>{d['left']}</b>" if d["lim"] else ""))
    def btn(k): return IB(text=f"{GROUPS[k]}: {n[k]}", callback_data=f"sg:{cid}:{k}")
    kb = [[btn("joined"), btn("check")], [btn("hold")]]
    if group == "joined": kb.append([IB(text="➕ Qo'shish", callback_data=f"sad:{cid}")])
    if group:
        people = [x for x in d["people"] if group_of(x["state"]) == group]
        t += f"\n{LINE}\n<b>{GROUPS[group]}</b>" + ("" if people else "\nHozircha hech kim yo'q.")
        for i, x in enumerate(people[:25], 1):
            t += f"\n{i}. <b>{E(x['name'])}</b> — {E(x['phone'])}"
            if x["state"] == "paid": t += " (kanalga hali qo'shilmagan)"
            if x["until"]: t += f" · {x['until']} gacha"
            row = [IB(text=f"{i}. Bo'shatish", callback_data=f"sa:{x['id']}:release:{group}")]
            if x["state"] == "hold" and x["until"]: row.append(IB(text="⏰ Uzaytirish", callback_data=f"sa:{x['id']}:extend:{group}"))
            if x["state"] == "paid": row.append(IB(text="✅ Kanalda", callback_data=f"sa:{x['id']}:joined:{group}"))
            kb.append(row)
        if len(people) > 25: t += f"\n… yana {len(people) - 25} ta (hammasi mini ilovada)"
    return t[:4000], IM(inline_keyboard=kb)

async def redraw(c, cid, group=""):
    t, kb = seat_view(cid, group)
    with contextlib.suppress(Exception): await c.message.edit_text(t, reply_markup=kb)

@dp.callback_query(F.data.startswith("sg:"))
async def sg_cb(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    _, cid, group = c.data.split(":")
    if not course_of(int(cid)) or group not in GROUPS: return await c.answer("Topilmadi")
    await c.answer(); await redraw(c, int(cid), group)

@dp.callback_query(F.data.startswith("st:"))
async def st_cb(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    if not course_of(int(c.data[3:])): return await c.answer("Kurs topilmadi")
    t, kb = seat_view(int(c.data[3:])); await c.message.answer(t, reply_markup=kb); await c.answer()

@dp.callback_query(F.data.startswith("sad:"))
async def sad_cb(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    cid = int(c.data[4:])
    if not course_of(cid): return await c.answer("Kurs topilmadi", show_alert=True)
    if is_full(course_of(cid)): return await c.answer("Limit to'lgan — bo'sh joy qolmadi", show_alert=True)
    await state.set_state(AddSeat.nick); await state.update_data(cid=cid)
    await c.message.answer("➕ Qo'shmoqchi bo'lgan foydalanuvchining Telegram nikini yozing (masalan @ali). Bitta nik — bitta joy."); await c.answer()

@dp.message(AddSeat.nick)
async def sad_nick(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id): return await state.clear()
    nick = norm_nick(m.text or "")
    if not nick: return await m.answer("Nik noto'g'ri. Masalan: @ali — qaytadan yozing:")
    d = await state.get_data(); await state.clear()
    e = add_seat(d["cid"], nick)
    if e: return await m.answer("⛔️ " + e)
    t, kb = seat_view(d["cid"], "joined")
    await m.answer(f"✅ {E(nick)} qo'shildi, joy band qilindi.\n\n" + t, reply_markup=kb)

@dp.callback_query(F.data.startswith("sa:"))
async def sa_cb(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    _, aid, act, group = c.data.split(":"); a = get_app(int(aid))
    if not a: return await c.answer("Ariza topilmadi")
    err = await seat_action(int(aid), act)
    await c.answer(err or "Bajarildi", show_alert=bool(err)); await redraw(c, a["course_id"], group)

# o'quvchi kanalga qo'shilganda (bot kanalda admin bo'lishi kerak)
@dp.chat_member(ChatMemberUpdatedFilter(member_status_changed=JOIN_TRANSITION))
async def joined_channel(ev: ChatMemberUpdated):
    uid = ev.new_chat_member.user.id
    cand = rows("SELECT a.id, p.link FROM apps a JOIN payments p ON p.app_id=a.id AND p.status='tasdiqlandi' "
                "WHERE a.tg_id=? AND a.released=0 AND a.joined=0", (uid,))
    used = ev.invite_link.invite_link.rstrip(".…") if ev.invite_link else ""
    match = [x for x in cand if used and x["link"] and x["link"].startswith(used)] or (cand if len(cand) == 1 else [])
    for x in match: run("UPDATE apps SET joined=1 WHERE id=?", (x["id"],))

# ---- e'lon ----
def promo_photo(cid): return os.path.join(SHOTS, f"promo_{int(cid)}.jpg")
def set_photo(cid, raw):
    with open(promo_photo(cid), "wb") as f: f.write(raw)
def taught(c):
    """(sarlavha, bandlar) — rasmda nimalar chiqishi."""
    for key, head in (("learn", "Nimalar o'rgatiladi"), ("info", "Kurs haqida")):
        t = [x for _, x in info_lines(c.get(key, ""))] or [x for _, x in info_lines(c.get(key + "_text", ""))]
        if t: return head, t
    return "", []

async def render(c):
    """E'lon rasmi. Narx, sana va joylar bazadan olinadi."""
    photo = None
    if os.path.exists(promo_photo(c["id"])):
        with open(promo_photo(c["id"]), "rb") as f: photo = f.read()
    me = await bot.me()
    facts = [("Dars kunlari", c.get("schedule")), ("Dars soati", c.get("ltime")),
             ("Daraja", c.get("levels")), ("Format", FMT_L.get(c.get("fmt"), "").split(" (")[0])]
    seats = f"{seats_left(c)} ta joy qoldi" if limit_of(c) else ""
    dl = f"Ro'yxat: {fdm(c['reg_until'])}" if c.get("reg_until") else ""
    return await asyncio.to_thread(promo.poster, c, facts, c.get("price"), seats, dl, me.username, photo,
                                   taught(c), reg_start(c))

def u16(x): return len(x.encode("utf-16-le")) // 2          # Telegram shunday sanaydi
def promo_texts(c, intro, username):
    """(rasm osti matni, qo'shimcha xabarlar). Kurs matni to'liq joylanadi: sig'masa alohida xabarda."""
    intro = intro or f"🎓 {c['title']} — yangi guruhga qabul boshlandi!"
    f = [("🚀 Darslar boshlanadi", fdd(c.get("starts"))), ("🗓 Kunlar", c.get("schedule")), ("⏰ Soat", c.get("ltime")),
         ("🎯 Daraja", c.get("levels")), ("📍 Format", c.get("place")), ("💰 Narx", c.get("price")),
         ("🪑 Bo'sh joy", f"{seats_left(c)} ta" if limit_of(c) else ""), ("📝 Ro'yxat", fdm(c.get("reg_until")))]
    body = E("\n".join(f"{k}: {str(v)[:60]}" for k, v in f if str(v or "").strip()))
    tail = E(f"✍️ Ro'yxatdan o'tish:\nhttps://t.me/{username}?start=c{c['id']}")
    full = "\n\n".join(blocks(c))
    one = "\n\n".join(x for x in (E(intro), full, body, tail) if x)
    if u16(html.unescape(re.sub(r"</?b>", "", one))) <= 1020: return one, []
    room = max(1000 - u16(html.unescape(body + tail)), 0)
    return "\n\n".join((E(intro[:room]), body, tail)), chunks(full + "\n\n" + tail) if full else []

async def send_own(chat_id, c, text, image):
    """Admin o'zi bergan rasm/matn o'zgartirilmaydi, faqat ro'yxatdan o'tish havolasi qo'shiladi."""
    me = await bot.me()
    tail = E(f"✍️ Ro'yxatdan o'tish:\nhttps://t.me/{me.username}?start=c{c['id']}")
    full = "\n\n".join(x for x in (E(text), tail) if x)
    png = image or await render(c)
    short = u16(html.unescape(full)) <= 1020
    await bot.send_photo(chat_id, BufferedInputFile(png, "elon.jpg" if image else "elon.png"), caption=full if short else tail)
    if not short:
        for t in chunks(full): await bot.send_message(chat_id, t)
    await bot.send_message(chat_id, "👆 E'lon tayyor. Kanalga yo'naltiring (forward).")

async def send_promo(chat_id, cid, text="", image=None):
    r = rows("SELECT * FROM courses WHERE id=?", (cid,))
    if not r: return
    c = r[0]
    if text or image:
        try: return await send_own(chat_id, c, text, image)
        except Exception:
            log.exception("E'lon yuborilmadi")
            return await bot.send_message(chat_id, "❌ E'lonni yuborib bo'lmadi. Qayta urinib ko'ring.")
    if is_full(c) or reg_closed(c):
        return await bot.send_message(chat_id, "Bu kursda ro'yxat yopiq yoki joylar tugagan, shuning uchun e'lon tayyorlanmadi.")
    wait = await bot.send_message(chat_id, "⏳ E'lon tayyorlanmoqda...")
    try:
        me = await bot.me()
        png = await render(c)
        cap_, more = promo_texts(c, None, me.username)
        await bot.send_photo(chat_id, BufferedInputFile(png, "elon.png"), caption=cap_)
        for t in more: await bot.send_message(chat_id, t)
        note = "👆 E'lon tayyor. Kanalga yo'naltiring (forward)."
        if more: note += f"\nKurs matni uzun, shuning uchun rasm ostidagidan tashqari yana {len(more)} ta xabar bor — hammasini belgilab yo'naltiring."
        kb = [[IB(text="📷 O'z rasmim bilan", callback_data=f"pp:{cid}")]]
        if os.path.exists(promo_photo(cid)): kb.append([IB(text="🗑 Rasmimni olib tashlash", callback_data=f"px:{cid}")])
        await bot.send_message(chat_id, note, reply_markup=IM(inline_keyboard=kb))
    except Exception:
        log.exception("E'lon tayyorlanmadi")
        await bot.send_message(chat_id, "❌ E'lonni tayyorlab bo'lmadi. Kurslar bo'limidan qayta urinib ko'ring.")
    finally:
        with contextlib.suppress(Exception): await wait.delete()

TASKS = set()
def spawn_promo(chat_id, cid, text="", image=None):
    t = asyncio.create_task(send_promo(chat_id, cid, text, image)); TASKS.add(t); t.add_done_callback(TASKS.discard)

@dp.callback_query(F.data.startswith("pr:"))
async def promo_cb(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    await c.answer(); spawn_promo(c.message.chat.id, int(c.data[3:]))

@dp.callback_query(F.data.startswith("pp:"))
async def promo_ask(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    await state.set_state(Promo.photo); await state.update_data(cid=int(c.data[3:]))
    await c.message.answer("📷 E'londa turadigan rasmni yuboring (yotiq rasm yaxshi chiqadi).\nBekor qilish: /start"); await c.answer()

@dp.callback_query(F.data.startswith("px:"))
async def promo_clear(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    with contextlib.suppress(FileNotFoundError): os.remove(promo_photo(int(c.data[3:])))
    await c.answer(); spawn_promo(c.message.chat.id, int(c.data[3:]))

@dp.message(Promo.photo, F.photo)
async def promo_got(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id): return
    cid = (await state.get_data())["cid"]; await state.clear()
    buf = await bot.download(m.photo[-1])
    set_photo(cid, promo.jpeg(buf.read()))
    spawn_promo(m.chat.id, cid)

# ---- zaxira nusxa ----
async def send_backup(chat_id, why="Zaxira nusxa"):
    tmp = DB + ".bak"
    with contextlib.closing(sqlite3.connect(DB)) as s, contextlib.closing(sqlite3.connect(tmp)) as d:
        s.backup(d)
    try:
        n = rows("SELECT (SELECT COUNT(*) FROM courses) AS c, (SELECT COUNT(*) FROM apps) AS a, (SELECT COUNT(*) FROM payments) AS p")[0]
        await bot.send_document(chat_id, FSInputFile(tmp, filename="academy_backup.db"),
            caption=f"💾 {why}\n📚 Kurslar: {n['c']} · 📥 Arizalar: {n['a']} · 💳 To'lovlar: {n['p']}\n\nTiklash uchun: shu faylni botga \"/restore\" izohi bilan yuboring.")
    finally:
        with contextlib.suppress(OSError): os.remove(tmp)

@dp.callback_query(F.data == "bk")
async def bk(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    await send_backup(c.message.chat.id, "Zaxira nusxa"); await c.answer()

@dp.message(Command("backup"))
async def cmd_backup(m: Message):
    if "zaxira" not in perms_of(m.from_user.id): return
    if is_admin(m.from_user.id): await send_backup(m.chat.id, "Zaxira nusxa")

@dp.message(F.document)
async def cmd_restore(m: Message):
    if "zaxira" not in perms_of(m.from_user.id) or not (m.caption or "").startswith("/restore"): return
    tmp = DB + ".in"
    try:
        await bot.download(m.document, destination=tmp)
        with contextlib.closing(sqlite3.connect(tmp)) as s:
            t = {r[0] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"courses", "apps", "admins"} <= t: raise ValueError("noto'g'ri fayl")
            with contextlib.closing(sqlite3.connect(DB)) as d: s.backup(d)
        init()   # eski nusxada bo'lmagan yangi jadval va ustunlarni qo'shadi
        await m.answer("✅ Ma'lumotlar tiklandi.")
    except Exception:
        log.exception("Tiklashda xato"); await m.answer("❌ Bu fayl yaroqsiz yoki buzilgan.")
    finally:
        with contextlib.suppress(OSError): os.remove(tmp)

async def backup_loop():
    while True:
        await asyncio.sleep(24 * 3600)
        for a in {SUPER} - {0}:
            try: await send_backup(a, "Kunlik zaxira nusxa")
            except Exception: log.exception("Kunlik zaxira xatosi")

# ---------- MINI APP API ----------
@web.middleware
async def mw(r, handler):
    try:
        return await handler(r)
    except web.HTTPException:
        raise
    except (KeyError, ValueError, TypeError):
        return web.json_response({"ok": False, "error": "So'rov noto'g'ri"}, status=400)
    except Exception:
        log.exception("API xatosi: %s", r.path)
        return web.json_response({"ok": False, "error": "Server xatosi"}, status=500)

def auth(r):
    d = dict(parse_qsl(r.headers.get("X-Init", ""), keep_blank_values=True)); h = d.pop("hash", "")
    s = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    k = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    if not h or not hmac.compare_digest(hmac.new(k, s.encode(), hashlib.sha256).hexdigest(), h): raise web.HTTPUnauthorized()
    u = json.loads(d["user"])
    with contextlib.suppress(Exception):
        touch(u["id"], " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x), u.get("username"))
    return u
def adm(r):
    u = auth(r)
    if not is_admin(u["id"]): raise web.HTTPForbidden()
    part = r.path.split("/")[3]
    if part in API_PERM and API_PERM[part] not in perms_of(u["id"]): raise web.HTTPForbidden()
    return u
def ok_(**kw): return web.json_response({"ok": True, **kw})
def err_(msg, status=400): return web.json_response({"ok": False, "error": msg}, status=status)

R = web.RouteTableDef()
@R.get("/")
async def health(r): return web.Response(text="ok")
@R.get("/app")
async def page(r):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "webapp.html"),
                            headers={"Cache-Control": "no-store"})
@R.get("/api/me")
async def me(r):
    u = auth(r)
    return web.json_response({"admin_url": ADMIN_URL, "admin_nick": ADMIN_NICK, "admin": is_admin(u["id"]), "perms": sorted(perms_of(u["id"])), "perm_names": PERMS, "id": u["id"], "name": u.get("first_name", "")})
@R.get("/api/courses")
async def api_courses(r):
    u = auth(r); a = is_admin(u["id"]); every = r.query.get("all") and a
    rs = rows("SELECT * FROM courses" + ("" if every else " WHERE active=1"))
    for x in rs:
        x["lines"] = info_lines(x["info"]); x["info_text"] = x.get("info_text") or ""; x["learn_text"] = x.get("learn_text") or ""; x["learn_lines"] = info_lines(x.get("learn", "")); x["cert"] = os.path.exists(cert_path(x["id"])); x["left"] = reg_left(x); x["closed"] = reg_closed(x); x["seats"] = seats_left(x); x["full"] = x["seats"] == 0; x["hold"] = hold_of(x); x["hold_txt"] = dur_txt(x["hold"])
        mine = rows("SELECT * FROM apps WHERE tg_id=? AND course_id=? AND for_other=0 ORDER BY id DESC LIMIT 1", (u["id"], x["id"]))
        x["mine"] = bool(mine) and not gone(mine[0])
        if a: x["taken"] = taken(x["id"])
        if not a: x.pop("channel", None)      # kanal havolasi faqat adminga ko'rinadi
    return web.json_response(rs)
@R.post("/api/apply")
async def api_apply(r):
    u = auth(r); d = await r.json()
    other = bool(d.get("other"))
    name, phone = str(d["name"]).strip()[:80], str(d.get("phone") or "").strip()[:30]
    if not name: return err_("Ismni yozing")
    if not other and not phone: return err_("Ism va telefonni yozing")
    if phone and not good_phone(phone): return err_("Telefon raqami noto'g'ri")
    nick = norm_nick(d.get("other_un")) if other else ""
    if nick is None: return err_("Telegram nik noto'g'ri. Masalan: @ali")
    aid, new = await make_app(int(d["course_id"]), u, name, phone or "—", "Mini ilova", other=other, other_un=nick)
    if aid == -1: return err_(f"{FULL_TXT}. {ADMIN_LINE}")
    if aid == -2: return err_("Bu kursga ro'yxatdan o'tish yopilgan")
    if not aid: return err_("Kurs topilmadi")
    if new:
        with contextlib.suppress(Exception):
            x = get_app(aid)
            await bot.send_message(u["id"], accepted_text(x) + "\n\n" + who_line(x) + hold_note(x, course_of(x["course_id"])), reply_markup=pay_kb(aid))
    a = get_app(aid)
    until = fts(a["hold_until"]) if a["hold_until"] and not has_pay(aid, "tasdiqlandi", "kutilmoqda") else ""
    return ok_(app_id=aid, new=new, until=until, hold_txt=dur_txt(hold_of(a)))
@R.get("/api/my")
async def api_my(r):
    u = auth(r); out = []
    for x in rows(APP_SQL + "WHERE a.tg_id=? ORDER BY a.id DESC LIMIT 30", (u["id"],)):
        p = last_pay(x["id"]); st = p["status"] if p else None
        ch = ""
        why = pay_block(x) if st in (None, "rad etildi") else ""
        out.append({"id": x["id"], "title": x["title"], "grp": x["grp"], "price": x["price"], "created": fdate(x["created"]),
                    "ltime": x["ltime"], "place": x["place"], "platform": x["platform"], "pay": st, "channel": ch, "block": why, "course_id": x["course_id"], "name": x["name"], "other": bool(x["for_other"]), "released": gone(x), "full": bool(course_of(x["course_id"]) and is_full(course_of(x["course_id"]))), "joined": bool(x["joined"]),
                    "until": fts(x["hold_until"]) if x["hold_until"] else "", "hold_txt": dur_txt(hold_of(x)),
                    "cards": [{"id": k["id"], "number": k["number"], "holder": k["holder"]} for k in cards_for(x["course_id"])] if st in (None, "rad etildi") and not why else []})
    return web.json_response(out)
@R.post("/api/pay")
async def api_pay(r):
    u = auth(r); d = await r.json()
    a = get_app(int(d["app_id"]))
    if not a or a["tg_id"] != u["id"]: raise web.HTTPForbidden()
    p = last_pay(a["id"])
    if p and p["status"] in ("kutilmoqda", "tasdiqlandi"): return err_("Bu ariza uchun to'lov allaqachon yuborilgan")
    img = str(d["image"]); img = img.split(",", 1)[1] if "," in img else img
    raw = base64.b64decode(img)
    if not (1000 < len(raw) < 6_000_000) or not (raw[:2] == b"\xff\xd8" or raw[:4] == b"\x89PNG"): return err_("Rasm noto'g'ri yoki juda katta")
    why = pay_block(a)
    if why: return err_(why)
    pid = make_payment(a, int(d["card_id"]))
    with open(os.path.join(SHOTS, f"{pid}.jpg"), "wb") as f: f.write(raw)
    await notify_payment(pid)
    return ok_()

# --- admin ---
@R.get("/api/admin/counts")
async def api_counts(r):
    adm(r)
    return web.json_response({"apps": rows("SELECT COUNT(*) n FROM apps WHERE status='yangi'")[0]["n"],
                              "pays": rows("SELECT COUNT(*) n FROM payments WHERE status='kutilmoqda'")[0]["n"]})
@R.post("/api/admin/course")
async def api_new(r):
    u = adm(r); d = await r.json()
    v = {k: str(d.get(k, "") or "").strip()[:4000] for k in CKEYS}
    if not v["title"] or not v["grp"]: return err_("Kurs nomi va guruh kodini yozing")
    v["info"] = fmt_info(v["info"]); v["learn"] = fmt_info(v["learn"])
    v["fmt"] = norm_fmt(v["fmt"]) if v["fmt"] else "onlayn"
    if v["fmt"] != "onlayn" and not v["address"]: return err_("Oflayn dars o'tadigan aniq manzilni yozing")
    v["place"] = place_of(v["fmt"], v["address"])
    v["lim"] = norm_lim(v["lim"])
    h = v["hold_min"]
    if v["lim"] is None or (h and not (h.isdigit() and int(h) <= MAX_HOLD)): return err_("Limit va muddatga faqat son yozing (muddat 365 kundan oshmasin)")
    new = not d.get("id")
    if not new and lim_error(int(d["id"]), v["lim"]): return err_(lim_error(int(d["id"]), v["lim"]))
    if not new:
        run("UPDATE courses SET " + ",".join(f"{k}=?" for k in CKEYS) + " WHERE id=?", [v[k] for k in CKEYS] + [int(d["id"])])
    else:
        d["id"] = insert_course(v)
    drop_holds(int(d["id"]))
    save_cert(int(d["id"]), d)
    if new: spawn_promo(u["id"], int(d["id"]))
    return ok_(new=new)
@R.get("/api/cert/{i}")
async def api_cert(r):
    auth(r); path = cert_path(int(r.match_info["i"]))
    if not os.path.exists(path): raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "no-store"})
@R.post("/api/admin/preview")
async def api_preview(r):
    adm(r); d = await r.json()
    return web.json_response({"lines": info_lines(str(d.get("info", ""))[:3000])})
@R.get("/api/admin/seats/{i}")
async def api_seats(r):
    adm(r); d = seat_info(int(r.match_info["i"]))
    if not d: raise web.HTTPNotFound()
    return web.json_response(d)
@R.post("/api/admin/course/{i}/addseat")
async def api_addseat(r):
    adm(r); d = await r.json()
    nick = norm_nick(d.get("nick"))
    if not nick: return err_("Nik noto'g'ri. Masalan: @ali")
    e = add_seat(int(r.match_info["i"]), nick)
    return err_(e) if e else ok_()
@R.post("/api/admin/seat/{i}/{act}")
async def api_seat_act(r):
    adm(r); e = await seat_action(int(r.match_info["i"]), r.match_info["act"])
    return err_(e) if e else ok_()
@R.post("/api/admin/course/{i}/promo")
async def api_promo(r):
    u = adm(r)
    try: d = await r.json()
    except ValueError: d = {}
    image = None
    if d.get("image"):
        try: image = promo.jpeg(base64.b64decode(str(d["image"]).split(",", 1)[-1]))
        except Exception: return err_("Rasm ochilmadi")
    spawn_promo(u["id"], int(r.match_info["i"]), str(d.get("text") or "").strip()[:3500], image); return ok_()
@R.post("/api/admin/course/{i}/toggle")
async def api_tg(r): adm(r); run("UPDATE courses SET active=1-active WHERE id=?", (int(r.match_info["i"]),)); return ok_()
@R.delete("/api/admin/course/{i}")
async def api_del(r): adm(r); delete_course(int(r.match_info["i"])); return ok_()
@R.get("/api/admin/apps")
async def api_apps(r):
    adm(r)
    rs = rows("SELECT a.*, c.title, c.grp FROM apps a LEFT JOIN courses c ON c.id=a.course_id ORDER BY a.created DESC, a.id DESC")
    for x in rs:
        p = last_pay(x["id"])
        x["released"] = gone(x)
        x.update(link=link(x["username"], x["tg_id"]), src=cap(x["src"]), created=fdate(x["created"]), pay=p["status"] if p else None)
    return web.json_response(rs)
@R.post("/api/admin/app/{i}/done")
async def api_done(r): adm(r); run("UPDATE apps SET status='ko''rildi' WHERE id=?", (int(r.match_info["i"]),)); return ok_()
@R.delete("/api/admin/app/{i}")
async def api_app_del(r):
    adm(r); i = int(r.match_info["i"])
    for p in rows("SELECT id FROM payments WHERE app_id=?", (i,)):
        with contextlib.suppress(OSError): os.remove(os.path.join(SHOTS, f"{p['id']}.jpg"))
    run("DELETE FROM payments WHERE app_id=?", (i,)); run("DELETE FROM apps WHERE id=?", (i,))
    return ok_()
@R.get("/api/admin/pays")
async def api_pays(r):
    adm(r); st = r.query.get("status")
    sql = ("SELECT p.*, a.name, a.phone, a.username, c.title, c.grp FROM payments p JOIN apps a ON a.id=p.app_id "
           "LEFT JOIN courses c ON c.id=a.course_id" + (" WHERE p.status=?" if st else "") + " ORDER BY p.id DESC LIMIT 60")
    rs = rows(sql, (st,) if st else ())
    for x in rs:
        x.update(link=link(x["username"], x["tg_id"]), created=fdate(x["created"]), shot=os.path.exists(os.path.join(SHOTS, f"{x['id']}.jpg")))
    return web.json_response(rs)
@R.get("/api/admin/shot/{i}")
async def api_shot(r):
    adm(r); path = os.path.join(SHOTS, f"{int(r.match_info['i'])}.jpg")
    if not os.path.exists(path): raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "private, no-store"})
@R.post("/api/admin/pay/{i}/{act}")
async def api_pay_decide(r):
    adm(r); act = r.match_info["act"]
    if act not in ("ok", "no"): raise web.HTTPNotFound()
    link = ""
    if act == "ok":
        try: link = norm_link(str((await r.json()).get("link", "")))
        except Exception: link = ""
        if link is None: return err_("Havola noto'g'ri. https://t.me/... yoki @kanal yozing")
    p = await decide(int(r.match_info["i"]), act == "ok", link)
    if p == "full": return err_(FULL_ADMIN)
    return ok_() if p else err_("Bu to'lov allaqachon ko'rib chiqilgan")
@R.get("/api/admin/cards")
async def api_cards(r):
    adm(r)
    return web.json_response(rows("SELECT k.*, c.title, c.grp FROM cards k LEFT JOIN courses c ON c.id=k.course_id ORDER BY k.id DESC"))
@R.post("/api/admin/card")
async def api_card_new(r):
    adm(r); d = await r.json()
    n = norm_card(str(d.get("number", ""))); h = str(d.get("holder", "")).strip()[:60]
    if not n: return err_("Karta raqami noto'g'ri (16 ta raqam)")
    if len(h) < 3: return err_("Karta egasining ism va familiyasini yozing")
    run("INSERT INTO cards(course_id,number,holder) VALUES(?,?,?)", (int(d.get("course_id") or 0), n, h))
    return ok_()
@R.delete("/api/admin/card/{i}")
async def api_card_del(r): adm(r); run("DELETE FROM cards WHERE id=?", (int(r.match_info["i"]),)); return ok_()
@R.get("/api/admin/admins")
async def api_admins(r): adm(r); return web.json_response(admin_list())
@R.post("/api/admin/admin")
async def api_adm(r):
    u = adm(r); d = await r.json(); who = str(d.get("who", "")).strip()
    uid = resolve_user(who)
    if not uid: return err_("Admin ID raqamini yozing")
    mine = perms_of(u["id"]); ps = set(d.get("perms") or []) & set(PERMS)
    if uid == SUPER or uid == u["id"]: return err_("Asosiy admin yoki o'zingizning ruxsatlaringizni o'zgartirib bo'lmaydi")
    if not ps: return err_("Kamida bitta ruxsat tanlang")
    if not (ps | perms_of(uid)) <= mine: return err_("O'zingizda yo'q ruxsatni bera yoki o'zgartira olmaysiz")
    new = not is_admin(uid)
    run("INSERT INTO admins(tg_id,perms) VALUES(?,?) ON CONFLICT(tg_id) DO UPDATE SET perms=excluded.perms", (uid, ",".join(sorted(ps))))
    if new: await tell(uid, "Siz Haeron Academy botiga admin qilindingiz. /start bosing.")
    return ok_()
@R.delete("/api/admin/admin/{i}")
async def api_adm_del(r):
    u = adm(r); i = int(r.match_info["i"])
    if i == SUPER: return err_("Asosiy adminni olib bo'lmaydi")
    if not perms_of(i) <= perms_of(u["id"]): return err_("Bu adminning ruxsatlari siznikidan ko'p")
    run("DELETE FROM admins WHERE tg_id=?", (i,)); return ok_()
@R.get("/api/notes")
async def api_my_notes(r):
    u = auth(r)
    return web.json_response([{"text": n["text"], "date": fts(n["created"])} for n in rows("SELECT * FROM notes WHERE tg_id=? ORDER BY id DESC LIMIT 100", (u["id"],))])
@R.get("/api/admin/notes")
async def api_all_notes(r):
    adm(r)
    q = "SELECT n.*, u.name, u.username FROM notes n LEFT JOIN users u ON u.tg_id=n.tg_id ORDER BY n.id DESC LIMIT 100"
    return web.json_response([{"text": n["text"], "date": fts(n["created"]), "sent": n["sent"],
                               "who": n["name"] or ("@" + n["username"] if n["username"] else str(n["tg_id"]))} for n in rows(q)])
def members(cid):
    return [a for a in rows("SELECT * FROM apps WHERE course_id=? AND released=0 AND joined=1 ORDER BY name", (cid,))]
@R.get("/api/admin/send")
async def api_send_list(r):
    adm(r); cs = [c for c in rows("SELECT * FROM courses") if started(c)]
    return web.json_response([{"id": c["id"], "title": c["title"], "grp": c["grp"],
        "students": [{"id": a["id"], "name": a["name"], "username": a["username"] or "", "ok": bool(uid_of(a))} for a in members(c["id"])]} for c in cs])
@R.post("/api/admin/send")
async def api_send(r):
    adm(r); d = await r.json(); c = course_of(int(d["course_id"])); text = str(d.get("text") or "").strip()[:2000]
    if not c or not started(c): return err_("Kurs hali boshlanmagan")
    if not text: return err_("Eslatma matnini yozing")
    pick = {int(x) for x in d.get("ids") or []}
    to = {}
    for a in members(c["id"]):
        if (not pick or a["id"] in pick) and uid_of(a): to[uid_of(a)] = a["id"]
    if not to: return err_("Yuboriladigan o'quvchi topilmadi")
    good = 0
    for uid, aid in to.items():
        good += await notify(uid, aid, c["id"], "admin", f"«{c['title']}»: {text}")
        await asyncio.sleep(0.05)
    return ok_(sent=good, total=len(to))
@R.post("/api/admin/backup")
async def api_backup(r):
    u = adm(r); await send_backup(u["id"], "Zaxira nusxa"); return ok_()

async def main():
    init()
    app = web.Application(middlewares=[mw], client_max_size=8 * 1024 * 1024); app.add_routes(R)
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("Web server ishga tushdi, port %s | baza: %s", PORT, DB)
    if BASE:
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Ilovani ochish", web_app=WebAppInfo(url=BASE + "/app")))
        except Exception:
            log.exception("Menyu tugmasini o'rnatib bo'lmadi")
    if os.environ.get("RAILWAY_PROJECT_ID") and not VOL and SUPER:
        log.warning("Volume ulanmagan: ma'lumotlar yangilanishda o'chadi!")
        try: await bot.send_message(SUPER, "⚠️ Doimiy xotira (Volume) ulanmagan. GitHub'ga yangilanish yuborganingizda kurslar va arizalar o'chib ketadi. Railway'da servisga Volume qo'shing.")
        except Exception: pass
    backup_task = asyncio.create_task(backup_loop())
    sweep_task = asyncio.create_task(sweep_loop())
    remind_task = asyncio.create_task(remind_loop())
    while True:
        try:
            await bot.delete_webhook(drop_pending_updates=False)
            log.info("Polling boshlandi")
            await dp.start_polling(bot)
            break                      # signal bilan to'xtatilgan (deploy/restart)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Polling yiqildi, 5 soniyadan keyin qayta uriniladi")
            await asyncio.sleep(5)
    await runner.cleanup()

asyncio.run(main())
