import os, re, json, hmac, hashlib, sqlite3, asyncio, html, logging, contextlib, base64
from datetime import datetime, timezone, timedelta
from urllib.parse import parse_qsl
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (ErrorEvent, FSInputFile, MenuButtonWebApp, Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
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
    for col in ("ltime", "place", "platform", "channel", "starts", "reg_until", "fmt", "address", "learn"): add_col("courses", col, "TEXT DEFAULT ''")
    run("CREATE TABLE IF NOT EXISTS admins(tg_id INTEGER PRIMARY KEY)")
    run("""CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY, course_id INTEGER, tg_id INTEGER, username TEXT,
        name TEXT, phone TEXT, src TEXT, status TEXT DEFAULT 'yangi', created TEXT DEFAULT CURRENT_TIMESTAMP)""")
    run("""CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, course_id INTEGER DEFAULT 0, number TEXT, holder TEXT,
        created TEXT DEFAULT CURRENT_TIMESTAMP)""")
    run("""CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, app_id INTEGER, tg_id INTEGER, card_info TEXT, amount TEXT,
        status TEXT DEFAULT 'kutilmoqda', created TEXT DEFAULT CURRENT_TIMESTAMP, decided TEXT)""")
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
        out.append({"tg_id": i, "name": u.get("name") or "", "username": u.get("username") or "", "super": i == SUPER})
    return out
def resolve_user(txt):
    t = (txt or "").strip()
    if t.isdigit(): return int(t)
    if t.startswith("@"):
        r = rows("SELECT tg_id FROM users WHERE lower(username)=?", (t[1:].lower(),))
        return r[0]["tg_id"] if r else None
    return None
def link(username, uid): return f"https://t.me/{username}" if username else f"tg://user?id={uid}"

CKEYS = ["title", "lang", "levels", "grp", "price", "schedule", "ltime", "starts", "reg_until", "place", "platform", "fmt", "address", "info", "learn"]
FIELDS = [("title", "Kurs nomi"), ("lang", "Til"), ("levels", "Daraja"), ("grp", "Guruh kodi"), ("price", "Narx"),
          ("schedule", "Dars kunlari"), ("ltime", "Dars soati"), ("starts", "Boshlanish sanasi"), ("reg_until", "Ro'yxat oxirgi sanasi"), ("fmt", "Dars formati"), ("address", "Manzil"), ("platform", "Platforma"),
          ("info", "Kurs haqida ma'lumot"), ("learn", "Kursda nimalar o'rgatiladi")]
LANGS = ["Koreys tili", "Ingliz tili"]
def insert_course(d):
    return run(f"INSERT INTO courses({','.join(CKEYS)}) VALUES({','.join('?' * len(CKEYS))})", [str(d.get(k) or "")[:1500] for k in CKEYS])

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
LINE = "━━━━━━━━━━━━━━━"
def kv(e, k, v): return f"{e} {k}: {E(str(v))}\n" if str(v or "").strip() else ""
def card(c, admin=False):
    fl = "🇰🇷" if "koreys" in (c.get("lang") or "").lower() else "🇬🇧"
    t = f"📚 <b>{E(c['title'])}</b>\n{fl} {E(c.get('lang') or '')}  ·  👥 Guruh: <b>{E(c['grp'])}</b>\n"
    lt = left_txt(c)
    if lt: t += f"<b>{lt}</b>\n"
    t += LINE + "\n"
    t += kv("🎯", "Daraja", c.get("levels")) + kv("🗓", "Kunlar", c.get("schedule")) + kv("⏰", "Soat", c.get("ltime"))
    t += kv("🧭", "Format", FMT_L.get(c.get("fmt"), "")) + (kv("📍", "Manzil", c.get("address")) if c.get("fmt") in ("oflayn", "aralash") else "")
    t += kv("🚀", "Boshlanadi", fdd(c.get("starts"))) + kv("📝", "Ro'yxat", fdm(c.get("reg_until")))
    t += kv("🖥", "Platforma", c.get("platform"))
    if c.get("price"): t += f"💰 Narx: <b>{E(c['price'])}</b>\n"
    inf, lrn = info_html(c.get("info")), info_html(c.get("learn"))
    if inf: t += f"\n{LINE}\n<b>📋 KURS HAQIDA</b>\n\n" + inf + "\n"
    if lrn: t += f"\n{LINE}\n<b>🎓 KURSDA NIMALAR O'RGATILADI</b>\n\n" + lrn + "\n"
    return t

APP_SQL = ("SELECT a.*, c.title, c.grp, c.price, c.channel, c.ltime, c.place, c.platform, c.starts, c.fmt, c.address "
           "FROM apps a LEFT JOIN courses c ON c.id=a.course_id ")
def get_app(aid):
    r = rows(APP_SQL + "WHERE a.id=?", (aid,)); return r[0] if r else None
def last_pay(aid):
    r = rows("SELECT * FROM payments WHERE app_id=? ORDER BY id DESC LIMIT 1", (aid,)); return r[0] if r else None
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

async def make_app(course_id, user, name, phone, src):
    """(ariza_id, yangi_mi). Bir kursga ikkinchi marta ariza yaratmaydi."""
    c = rows("SELECT * FROM courses WHERE id=?", (course_id,))
    if not c: return 0, False
    c = c[0]
    old = rows("SELECT id FROM apps WHERE tg_id=? AND course_id=? ORDER BY id DESC LIMIT 1", (user["id"], course_id))
    if old:
        run("UPDATE apps SET name=?, phone=? WHERE id=?", (name, phone, old[0]["id"]))
        return old[0]["id"], False
    un = user.get("username")
    aid = run("INSERT INTO apps(course_id,tg_id,username,name,phone,src) VALUES(?,?,?,?,?,?)",
              (course_id, user["id"], un, name, phone, src))
    txt = (f"🆕 <b>Yangi ariza #{aid}</b> ({E(src)})\n📚 {E(c['title'])} — {E(c['grp'])}\n"
           f"👤 {E(name)}\n📞 {E(phone)}\n🕒 {now_s()}\n💬 <a href=\"{link(un, user['id'])}\">Telegramdan yozish</a>")
    for a in admin_ids():
        try: await bot.send_message(a, txt)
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
    if not run_n("UPDATE payments SET status=?, decided=CURRENT_TIMESTAMP WHERE id=? AND status='kutilmoqda'", (st, pid)): return None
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
                                   "Chekni qayta yuboring 👇", reply_markup=IM(inline_keyboard=[[IB(text="💳 Qayta to'lov qilish", callback_data=f"pay:{p['app_id']}")]]))
    except Exception:
        log.exception("O'quvchiga xabar yuborilmadi")
    return p
def make_payment(a, card_id):
    k = rows("SELECT * FROM cards WHERE id=?", (card_id,))
    info = f"{k[0]['holder']} · •••• {last4(k[0]['number'])}" if k else "—"
    return run("INSERT INTO payments(app_id,tg_id,card_info,amount) VALUES(?,?,?,?)", (a["id"], a["tg_id"], info, a.get("price") or ""))

# ---------- BOT ----------
class Apply(StatesGroup): name = State(); phone = State()
class NewCourse(StatesGroup): title = State(); lang = State(); flow = State()
class NewAdmin(StatesGroup): who = State()
class NewCard(StatesGroup): number = State(); holder = State()
class ApproveLink(StatesGroup): link = State()
class Pay(StatesGroup): shot = State()
class EditField(StatesGroup): val = State()

FLOW = [("levels", "Qaysi darajalarga mos? (masalan: TOPIK 1-2 / A1-A2)"),
        ("grp", "Guruh kodi? (masalan: KB1, GB1, KBGB1 — o'zingiz yozasiz)"),
        ("price", "Narxi? (masalan: 400 000 so'm/oy)"),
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
    if BASE: b.append([IB(text="🚀 Mini ilovani ochish", web_app=WebAppInfo(url=BASE + "/app"))])
    if is_admin(uid): b.append([IB(text="⚙️ Admin panel", callback_data="admin")])
    return IM(inline_keyboard=b)

@dp.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Assalomu alaykum! 👋\n<b>Haeron Academy</b> botiga xush kelibsiz.\n\n🇰🇷 Koreys va 🇬🇧 ingliz tili kurslari haqida bilib oling va ro'yxatdan o'ting 👇", reply_markup=menu(m.from_user.id))

@dp.callback_query(F.data == "home")
async def home(c: CallbackQuery, state: FSMContext):
    await state.clear(); await c.message.answer("🏠 <b>Bosh menyu</b>", reply_markup=menu(c.from_user.id)); await c.answer()

@dp.callback_query(F.data == "courses")
async def courses(c: CallbackQuery):
    cs = rows("SELECT * FROM courses WHERE active=1")
    if not cs: await c.message.answer("Hozircha kurslar yo'q. Keyinroq qaytib keling."); return await c.answer()
    kb = [[IB(text=f"{'🇰🇷' if 'koreys' in (x['lang'] or '').lower() else '🇬🇧'} {x['title']} · {x['grp']}", callback_data=f"c:{x['id']}")] for x in cs]
    await c.message.answer("📚 <b>Kursni tanlang:</b>", reply_markup=IM(inline_keyboard=kb)); await c.answer()

@dp.callback_query(F.data.startswith("c:"))
async def course(c: CallbackQuery):
    r = rows("SELECT * FROM courses WHERE id=?", (int(c.data[2:]),))
    if not r: return await c.answer("Kurs topilmadi")
    rowsb = [[IB(text="🔒 Ro'yxat yopilgan", callback_data="closed")] if reg_closed(r[0]) else [IB(text="✍️ Ro'yxatdan o'tish", callback_data=f"ap:{r[0]['id']}")]]
    if os.path.exists(cert_path(r[0]["id"])): rowsb.append([IB(text="👨‍🏫 O'qituvchi sertifikati", callback_data=f"cert:{r[0]['id']}")])
    rowsb.append([IB(text="⬅️ Kurslar ro'yxati", callback_data="courses")])
    await c.message.answer(card(r[0]), reply_markup=IM(inline_keyboard=rowsb)); await c.answer()

@dp.callback_query(F.data.startswith("cert:"))
async def cert(c: CallbackQuery):
    path = cert_path(int(c.data[5:]))
    if not os.path.exists(path): return await c.answer("Sertifikat topilmadi", show_alert=True)
    await c.message.answer_photo(FSInputFile(path), caption="👨‍🏫 O'qituvchi sertifikati"); await c.answer()

@dp.callback_query(F.data == "closed")
async def closed_cb(c: CallbackQuery): await c.answer("Bu kursga ro'yxatdan o'tish yopilgan", show_alert=True)

@dp.callback_query(F.data.startswith("ap:"))
async def ap(c: CallbackQuery, state: FSMContext):
    _c = rows("SELECT * FROM courses WHERE id=?", (int(c.data[3:]),))
    if _c and reg_closed(_c[0]): return await c.answer("Bu kursga ro'yxatdan o'tish yopilgan", show_alert=True)
    await state.set_state(Apply.name); await state.update_data(cid=int(c.data[3:]))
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
    if not phone: return await m.answer("Telefon raqamingizni yozing yoki tugma orqali yuboring:")
    d = await state.get_data(); await state.clear()
    aid, new = await make_app(d["cid"], m.from_user.model_dump(), d["name"], phone, "Bot")
    if not aid:
        return await m.answer("Kurs topilmadi.", reply_markup=ReplyKeyboardRemove())
    a = get_app(aid)
    head = accepted_text(a) if new else "ℹ️ Siz bu kursga allaqachon ariza topshirgansiz."
    await m.answer(head, reply_markup=ReplyKeyboardRemove())
    await m.answer("Keyingi qadamni tanlang:", reply_markup=IM(inline_keyboard=[
        [IB(text="💳 To'lov qilish", callback_data=f"pay:{aid}")], [IB(text="🏠 Bosh menyu", callback_data="home")]]))

# ---- o'quvchi: arizalarim va to'lov ----
@dp.callback_query(F.data == "my")
async def my(c: CallbackQuery):
    rs = rows(APP_SQL + "WHERE a.tg_id=? ORDER BY a.id DESC LIMIT 10", (c.from_user.id,))
    if not rs: await c.message.answer("Sizda hali ariza yo'q. «📚 Kurslar» bo'limidan kursni tanlang."); return await c.answer()
    for r in rs:
        p = last_pay(r["id"]); st = p["status"] if p else None
        txt = (f"📚 <b>{E(r['title'] or '?')}</b>\n👥 Guruh kodi: <b>{E(r['grp'] or '')}</b>\n🕒 {fdate(r['created'])}\n"
               f"{PAY_ICON[st]} To'lov: {PAY_LABEL[st]}"
               + ("\nKanal havolasi tasdiqlanganda sizga alohida xabarda yuborilgan." if st == "tasdiqlandi" and is_online(r) else ""))
        kb = pay_kb(r["id"]) if st in (None, "rad etildi") else None
        await c.message.answer(txt, reply_markup=kb)
    await c.answer()

@dp.callback_query(F.data.startswith("pay:"))
async def pay(c: CallbackQuery):
    a = get_app(int(c.data[4:]))
    if not a or a["tg_id"] != c.from_user.id: return await c.answer("Ariza topilmadi", show_alert=True)
    p = last_pay(a["id"])
    if p and p["status"] == "kutilmoqda":
        await c.message.answer("⏳ To'lovingiz tekshirilmoqda. Tasdiqlangach sizga xabar beramiz."); return await c.answer()
    if p and p["status"] == "tasdiqlandi":
        kb = join_kb(a)
        await c.message.answer("✅ To'lovingiz tasdiqlangan." + (" Kanalga qo'shiling 👇" if kb else ""), reply_markup=kb); return await c.answer()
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
    pid = make_payment(a, d["cid"])
    try: await bot.download(f, destination=os.path.join(SHOTS, f"{pid}.jpg"))
    except Exception: log.exception("Chekni saqlab bo'lmadi")
    await m.answer("✅ <b>Chek qabul qilindi!</b>\n⏳ Admin tekshiradi. Tasdiqlangach sizga kanal havolasi yuboriladi.", reply_markup=menu(m.from_user.id))
    await notify_payment(pid)

@dp.message(Pay.shot)
async def pay_shot_bad(m: Message): await m.answer("Iltimos, chekni rasm (skrinshot) qilib yuboring.")

# ---- admin (bot) ----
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
    if key in ("info", "learn"): val = fmt_info(val)
    if key == "fmt": val = norm_fmt(val)
    d[key] = val
    j = i + 1
    while j < len(FLOW) and ((FLOW[j][0] == "address" and d.get("fmt") == "onlayn") or (FLOW[j][0] == "platform" and d.get("fmt") == "oflayn")): j += 1
    if j < len(FLOW):
        await state.update_data(**{key: val, "i": j}); return await m.answer(FLOW[j][1])
    await state.clear(); d.pop("i", None); d["place"] = place_of(d.get("fmt"), d.get("address"))
    insert_course(d)
    await m.answer("✅ Kurs qo'shildi va o'quvchilarga ko'rinadi:\n\n" + card(d), reply_markup=adm_kb())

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
                             [IB(text="👁 Ko'rsatish/Yashirish", callback_data=f"at:{i}"), IB(text="🗑 O'chirish", callback_data=f"ad:{i}")]])
    await c.message.answer(card(r[0], admin=True) + f"\n\nHolat: {'faol' if r[0]['active'] else 'yashirin'}", reply_markup=kb); await c.answer()

@dp.callback_query(F.data.startswith("at:"))
async def at(c: CallbackQuery):
    if is_admin(c.from_user.id): run("UPDATE courses SET active=1-active WHERE id=?", (int(c.data[3:]),)); await c.answer("Yangilandi")
@dp.callback_query(F.data.startswith("ad:"))
async def ad(c: CallbackQuery):
    if is_admin(c.from_user.id): run("DELETE FROM courses WHERE id=?", (int(c.data[3:]),)); await c.answer("O'chirildi")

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
    hint = "\n(Tozalash uchun «-» yozing)" if k in ("channel", "ltime", "starts", "reg_until", "place", "platform", "schedule", "levels") else ""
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
    elif v == "-": v = ""
    await state.clear(); run(f"UPDATE courses SET {k}=? WHERE id=?", (v[:1500], d["i"]))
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
                f"👤 {E(r['name'])}\n📞 {E(r['phone'])}\n🕒 {fdate(r['created'])}\n📲 Manba: {E(cap(r['src']))}\n"
                f"{PAY_ICON[st]} To'lov: {PAY_LABEL[st]}\n💬 <a href=\"{link(r['username'], r['tg_id'])}\">Telegramdan yozish</a>")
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
        await state.set_state(ApproveLink.link); await state.update_data(pid=int(c.data[4:]))
        await c.message.answer("📣 Kanal havolasini yuboring, u o'quvchiga botdan yuboriladi.\n(masalan: https://t.me/+abc... yoki @kanal)\nHavolasiz tasdiqlash uchun «-» yozing.")
        return await c.answer()
    p = await decide(int(c.data[4:]), approve)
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
    run("DELETE FROM admins WHERE tg_id=?", (i,)); await c.answer("Olib tashlandi")

@dp.callback_query(F.data == "na")
async def na(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    await state.set_state(NewAdmin.who)
    await c.message.answer("Yangi adminning Telegram ID raqamini yoki @username ini yozing, yoki uning xabarini forward qiling.\n(ID ni @userinfobot orqali bilish mumkin; @username ishlashi uchun u botga /start bosgan bo'lishi kerak)"); await c.answer()

@dp.message(NewAdmin.who)
async def na1(m: Message, state: FSMContext):
    fo = getattr(m, "forward_origin", None)
    uid = getattr(getattr(fo, "sender_user", None), "id", None) or resolve_user(m.text)
    if not uid: return await m.answer("Topilmadi. ID raqam yozing, @username yozing yoki forward qiling.")
    await state.clear(); run("INSERT OR IGNORE INTO admins VALUES(?)", (uid,))
    await m.answer(f"✅ {uid} admin qilindi.", reply_markup=adm_kb())
    with contextlib.suppress(Exception): await bot.send_message(uid, "Siz Haeron Academy botiga admin qilindingiz. /start bosing.")

@dp.error()
async def on_error(e: ErrorEvent):
    log.exception("Handler xatosi: %s", e.exception)
    return True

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
    if is_admin(m.from_user.id): await send_backup(m.chat.id, "Zaxira nusxa")

@dp.message(F.document)
async def cmd_restore(m: Message):
    if not is_admin(m.from_user.id) or not (m.caption or "").startswith("/restore"): return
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
    return web.json_response({"admin": is_admin(u["id"]), "id": u["id"], "name": u.get("first_name", "")})
@R.get("/api/courses")
async def api_courses(r):
    u = auth(r); a = is_admin(u["id"]); every = r.query.get("all") and a
    rs = rows("SELECT * FROM courses" + ("" if every else " WHERE active=1"))
    for x in rs:
        x["lines"] = info_lines(x["info"]); x["learn_lines"] = info_lines(x.get("learn", "")); x["cert"] = os.path.exists(cert_path(x["id"])); x["left"] = reg_left(x); x["closed"] = reg_closed(x)
        if not a: x.pop("channel", None)      # kanal havolasi faqat adminga ko'rinadi
    return web.json_response(rs)
@R.post("/api/apply")
async def api_apply(r):
    u = auth(r); d = await r.json()
    _c = rows("SELECT * FROM courses WHERE id=?", (int(d["course_id"]),))
    if _c and reg_closed(_c[0]): return err_("Bu kursga ro'yxatdan o'tish yopilgan")
    name, phone = str(d["name"]).strip()[:80], str(d["phone"]).strip()[:30]
    if not name or not phone: return err_("Ism va telefonni yozing")
    aid, new = await make_app(int(d["course_id"]), u, name, phone, "Mini ilova")
    if not aid: return err_("Kurs topilmadi")
    if new:
        with contextlib.suppress(Exception):
            await bot.send_message(u["id"], accepted_text(get_app(aid)), reply_markup=pay_kb(aid))
    return ok_(app_id=aid, new=new)
@R.get("/api/my")
async def api_my(r):
    u = auth(r); out = []
    for x in rows(APP_SQL + "WHERE a.tg_id=? ORDER BY a.id DESC LIMIT 30", (u["id"],)):
        p = last_pay(x["id"]); st = p["status"] if p else None
        ch = ""
        out.append({"id": x["id"], "title": x["title"], "grp": x["grp"], "price": x["price"], "created": fdate(x["created"]),
                    "ltime": x["ltime"], "place": x["place"], "platform": x["platform"], "pay": st, "channel": ch,
                    "cards": [{"id": k["id"], "number": k["number"], "holder": k["holder"]} for k in cards_for(x["course_id"])] if st in (None, "rad etildi") else []})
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
    adm(r); d = await r.json()
    v = {k: str(d.get(k, "") or "").strip()[:3000] for k in CKEYS}
    if not v["title"] or not v["grp"]: return err_("Kurs nomi va guruh kodini yozing")
    v["info"] = fmt_info(v["info"]); v["learn"] = fmt_info(v["learn"])
    v["fmt"] = norm_fmt(v["fmt"]) if v["fmt"] else "onlayn"
    if v["fmt"] != "onlayn" and not v["address"]: return err_("Oflayn dars o'tadigan aniq manzilni yozing")
    v["place"] = place_of(v["fmt"], v["address"])
    if d.get("id"):
        run("UPDATE courses SET " + ",".join(f"{k}=?" for k in CKEYS) + " WHERE id=?", [v[k] for k in CKEYS] + [int(d["id"])])
    else:
        d["id"] = insert_course(v)
    save_cert(int(d["id"]), d)
    return ok_()
@R.get("/api/cert/{i}")
async def api_cert(r):
    auth(r); path = cert_path(int(r.match_info["i"]))
    if not os.path.exists(path): raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "no-store"})
@R.post("/api/admin/preview")
async def api_preview(r):
    adm(r); d = await r.json()
    return web.json_response({"lines": info_lines(str(d.get("info", ""))[:3000])})
@R.post("/api/admin/course/{i}/toggle")
async def api_tg(r): adm(r); run("UPDATE courses SET active=1-active WHERE id=?", (int(r.match_info["i"]),)); return ok_()
@R.delete("/api/admin/course/{i}")
async def api_del(r): adm(r); run("DELETE FROM courses WHERE id=?", (int(r.match_info["i"]),)); return ok_()
@R.get("/api/admin/apps")
async def api_apps(r):
    adm(r)
    rs = rows("SELECT a.*, c.title, c.grp FROM apps a LEFT JOIN courses c ON c.id=a.course_id ORDER BY a.id DESC LIMIT 100")
    for x in rs:
        p = last_pay(x["id"])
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
    adm(r); d = await r.json(); uid = resolve_user(str(d.get("who", "")))
    if not uid: return err_("Topilmadi. ID raqam yozing yoki @username (u botga /start bosgan bo'lsin)")
    run("INSERT OR IGNORE INTO admins VALUES(?)", (uid,))
    with contextlib.suppress(Exception): await bot.send_message(uid, "Siz Haeron Academy botiga admin qilindingiz. /start bosing.")
    return ok_()
@R.delete("/api/admin/admin/{i}")
async def api_adm_del(r):
    adm(r); i = int(r.match_info["i"])
    if i == SUPER: return err_("Asosiy adminni olib bo'lmaydi")
    run("DELETE FROM admins WHERE tg_id=?", (i,)); return ok_()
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
