import os, json, hmac, hashlib, sqlite3, asyncio, html, logging, contextlib
from urllib.parse import parse_qsl
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (ErrorEvent, Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove, InlineKeyboardMarkup as IM, InlineKeyboardButton as IB, WebAppInfo)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("hambit")

def env(k, d=""):
    # probel, yangi qator va qo'shtirnoqlarni olib tashlaydi
    return os.environ.get(k, d).strip().strip("\"'").strip()

TOKEN = env("BOT_TOKEN")
BASE = env("WEBAPP_URL").rstrip("/")   # masalan https://xxx.up.railway.app
SUPER = int(env("SUPER_ADMIN_ID", "0") or 0)
DB = env("DB_PATH", "academy.db")
PORT = int(env("PORT", "8080"))
bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()
E = html.escape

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
def init():
    d = os.path.dirname(DB)
    if d: os.makedirs(d, exist_ok=True)
    run("PRAGMA journal_mode=WAL")
    run("""CREATE TABLE IF NOT EXISTS courses(id INTEGER PRIMARY KEY, title TEXT, lang TEXT, levels TEXT,
        grp TEXT, price TEXT, schedule TEXT, info TEXT, active INTEGER DEFAULT 1)""")
    run("CREATE TABLE IF NOT EXISTS admins(tg_id INTEGER PRIMARY KEY)")
    run("""CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY, course_id INTEGER, tg_id INTEGER, username TEXT,
        name TEXT, phone TEXT, src TEXT, status TEXT DEFAULT 'yangi', created TEXT DEFAULT CURRENT_TIMESTAMP)""")
def is_admin(uid): return uid == SUPER or bool(rows("SELECT 1 FROM admins WHERE tg_id=?", (uid,)))
def admin_ids(): return {SUPER, *[r["tg_id"] for r in rows("SELECT tg_id FROM admins")]} - {0}
def link(username, uid): return f"https://t.me/{username}" if username else f"tg://user?id={uid}"
def card(c):
    return (f"📚 <b>{E(c['title'])}</b> ({E(c['lang'])})\n🎯 Daraja: {E(c['levels'])}\n👥 Guruh: {E(c['grp'])}\n"
            f"💰 Narx: {E(c['price'])}\n🕒 Jadval: {E(c['schedule'])}\n\n{E(c['info'])}")

async def make_app(course_id, user, name, phone, src):
    c = rows("SELECT * FROM courses WHERE id=?", (course_id,))
    if not c: return False
    un = user.get("username")
    aid = run("INSERT INTO apps(course_id,tg_id,username,name,phone,src) VALUES(?,?,?,?,?,?)",
              (course_id, user["id"], un, name, phone, src))
    txt = (f"🆕 <b>Yangi ariza #{aid}</b> ({src})\n📚 {E(c[0]['title'])} — {E(c[0]['grp'])}\n"
           f"👤 {E(name)}\n📞 {E(phone)}\n💬 <a href=\"{link(un, user['id'])}\">Telegramdan yozish</a>")
    for a in admin_ids():
        try: await bot.send_message(a, txt)
        except Exception: pass
    return True

# ---------- BOT ----------
class Apply(StatesGroup): name = State(); phone = State()
class NewCourse(StatesGroup): title = State(); lang = State(); levels = State(); grp = State(); price = State(); schedule = State(); info = State()
class NewAdmin(StatesGroup): who = State()

def menu(uid):
    b = [[IB(text="📚 Kurslar", callback_data="courses")]]
    if BASE: b.append([IB(text="🚀 Mini ilova", web_app=WebAppInfo(url=BASE + "/app"))])
    if is_admin(uid): b.append([IB(text="⚙️ Admin panel", callback_data="admin")])
    return IM(inline_keyboard=b)

@dp.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Assalomu alaykum! 👋 Hambit Academy botiga xush kelibsiz.\nKoreys va ingliz tili kurslari haqida bilib oling va ro'yxatdan o'ting.", reply_markup=menu(m.from_user.id))

@dp.callback_query(F.data == "home")
async def home(c: CallbackQuery, state: FSMContext):
    await state.clear(); await c.message.answer("Bosh menyu:", reply_markup=menu(c.from_user.id)); await c.answer()

@dp.callback_query(F.data == "courses")
async def courses(c: CallbackQuery):
    cs = rows("SELECT * FROM courses WHERE active=1")
    if not cs: await c.message.answer("Hozircha kurslar yo'q. Keyinroq qaytib keling."); return await c.answer()
    kb = [[IB(text=f"{x['title']} · {x['grp']}", callback_data=f"c:{x['id']}")] for x in cs]
    await c.message.answer("Kursni tanlang:", reply_markup=IM(inline_keyboard=kb)); await c.answer()

@dp.callback_query(F.data.startswith("c:"))
async def course(c: CallbackQuery):
    r = rows("SELECT * FROM courses WHERE id=?", (int(c.data[2:]),))
    if not r: return await c.answer("Kurs topilmadi")
    kb = IM(inline_keyboard=[[IB(text="✍️ Ro'yxatdan o'tish", callback_data=f"ap:{r[0]['id']}")], [IB(text="⬅️ Orqaga", callback_data="courses")]])
    await c.message.answer(card(r[0]), reply_markup=kb); await c.answer()

@dp.callback_query(F.data.startswith("ap:"))
async def ap(c: CallbackQuery, state: FSMContext):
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
    ok = await make_app(d["cid"], m.from_user.model_dump(), d["name"], phone, "bot")
    await m.answer("✅ Arizangiz qabul qilindi! Tez orada admin siz bilan bog'lanadi." if ok else "Kurs topilmadi.", reply_markup=ReplyKeyboardRemove())
    await m.answer("Bosh menyu:", reply_markup=menu(m.from_user.id))

# ---- admin (bot) ----
def adm_kb(): return IM(inline_keyboard=[
    [IB(text="➕ Kurs qo'shish", callback_data="nc"), IB(text="📋 Kurslar", callback_data="ac")],
    [IB(text="📥 Arizalar", callback_data="apps"), IB(text="👤 Admin qo'shish", callback_data="na")]])

@dp.callback_query(F.data == "admin")
async def admin(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer("Ruxsat yo'q")
    await c.message.answer("⚙️ Admin panel:", reply_markup=adm_kb()); await c.answer()

@dp.callback_query(F.data == "nc")
async def nc(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    await state.set_state(NewCourse.title); await c.message.answer("Kurs nomi? (masalan: Korean Beginner)"); await c.answer()

@dp.message(NewCourse.title)
async def nc1(m: Message, state: FSMContext):
    if not m.text: return await m.answer("Matn yozing.")
    await state.update_data(title=m.text); await state.set_state(NewCourse.lang)
    await m.answer("Til?", reply_markup=IM(inline_keyboard=[[IB(text="🇰🇷 Koreys tili", callback_data="l:Koreys tili"), IB(text="🇬🇧 Ingliz tili", callback_data="l:Ingliz tili")]]))

@dp.callback_query(NewCourse.lang, F.data.startswith("l:"))
async def nc2(c: CallbackQuery, state: FSMContext):
    await state.update_data(lang=c.data[2:]); await state.set_state(NewCourse.levels)
    await c.message.answer("Qaysi darajalarga mos? (masalan: TOPIK 1-2 / A1-A2)"); await c.answer()

async def step(m, state, key, nxt, ask):
    if not m.text: return await m.answer("Matn yozing.")
    await state.update_data(**{key: m.text}); await state.set_state(nxt); await m.answer(ask)
@dp.message(NewCourse.levels)
async def nc3(m: Message, state: FSMContext): await step(m, state, "levels", NewCourse.grp, "Guruh kodi? (masalan: KB1, GB1, KBGB1 — o'zingiz yozasiz)")
@dp.message(NewCourse.grp)
async def nc4(m: Message, state: FSMContext): await step(m, state, "grp", NewCourse.price, "Narxi? (masalan: 400 000 so'm/oy)")
@dp.message(NewCourse.price)
async def nc5(m: Message, state: FSMContext): await step(m, state, "price", NewCourse.schedule, "Dars jadvali? (masalan: Du-Chor-Juma, 19:00)")
@dp.message(NewCourse.schedule)
async def nc6(m: Message, state: FSMContext): await step(m, state, "schedule", NewCourse.info, "Kurs haqida qisqacha ma'lumot yozing:")

@dp.message(NewCourse.info)
async def nc7(m: Message, state: FSMContext):
    if not m.text: return await m.answer("Matn yozing.")
    d = await state.get_data(); await state.clear()
    run("INSERT INTO courses(title,lang,levels,grp,price,schedule,info) VALUES(?,?,?,?,?,?,?)",
        (d["title"], d["lang"], d["levels"], d["grp"], d["price"], d["schedule"], m.text))
    await m.answer("✅ Kurs qo'shildi va o'quvchilarga ko'rinadi.", reply_markup=adm_kb())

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
    kb = IM(inline_keyboard=[[IB(text="👁 Ko'rsatish/Yashirish", callback_data=f"at:{i}"), IB(text="🗑 O'chirish", callback_data=f"ad:{i}")]])
    await c.message.answer(card(r[0]) + f"\n\nHolat: {'faol' if r[0]['active'] else 'yashirin'}", reply_markup=kb); await c.answer()

@dp.callback_query(F.data.startswith("at:"))
async def at(c: CallbackQuery):
    if is_admin(c.from_user.id): run("UPDATE courses SET active=1-active WHERE id=?", (int(c.data[3:]),)); await c.answer("Yangilandi")
@dp.callback_query(F.data.startswith("ad:"))
async def ad(c: CallbackQuery):
    if is_admin(c.from_user.id): run("DELETE FROM courses WHERE id=?", (int(c.data[3:]),)); await c.answer("O'chirildi")

@dp.callback_query(F.data == "apps")
async def apps(c: CallbackQuery):
    if not is_admin(c.from_user.id): return await c.answer()
    rs = rows("""SELECT a.*, c.title, c.grp FROM apps a LEFT JOIN courses c ON c.id=a.course_id ORDER BY a.id DESC LIMIT 15""")
    if not rs: await c.message.answer("Hozircha arizalar yo'q."); return await c.answer()
    t = "\n\n".join(f"<b>#{r['id']}</b> {'✅' if r['status']!='yangi' else '🆕'} {E(r['title'] or '?')} — {E(r['grp'] or '')}\n"
        f"👤 {E(r['name'])} · 📞 {E(r['phone'])} · {r['src']}\n💬 <a href=\"{link(r['username'], r['tg_id'])}\">Telegramdan yozish</a>" for r in rs)
    kb = [[IB(text=f"✅ #{r['id']} ko'rildi", callback_data=f"ok:{r['id']}")] for r in rs if r["status"] == "yangi"]
    await c.message.answer(t, reply_markup=IM(inline_keyboard=kb) if kb else None); await c.answer()

@dp.callback_query(F.data.startswith("ok:"))
async def ok(c: CallbackQuery):
    if is_admin(c.from_user.id): run("UPDATE apps SET status='ko''rildi' WHERE id=?", (int(c.data[3:]),)); await c.answer("Belgilandi")

@dp.callback_query(F.data == "na")
async def na(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id): return await c.answer()
    await state.set_state(NewAdmin.who)
    await c.message.answer("Yangi adminning Telegram ID raqamini yozing yoki uning xabarini forward qiling.\n(ID ni @userinfobot orqali bilish mumkin)"); await c.answer()

@dp.message(NewAdmin.who)
async def na1(m: Message, state: FSMContext):
    fo = getattr(m, "forward_origin", None)
    uid = getattr(getattr(fo, "sender_user", None), "id", None) or (int(m.text.strip()) if (m.text or "").strip().isdigit() else None)
    if not uid: return await m.answer("ID raqam yozing yoki forward qiling.")
    await state.clear(); run("INSERT OR IGNORE INTO admins VALUES(?)", (uid,))
    await m.answer(f"✅ {uid} admin qilindi.", reply_markup=adm_kb())

@dp.error()
async def on_error(e: ErrorEvent):
    log.exception("Handler xatosi: %s", e.exception)
    return True

# ---------- MINI APP API ----------
@web.middleware
async def mw(r, handler):
    try:
        return await handler(r)
    except web.HTTPException:
        raise
    except (KeyError, ValueError, TypeError):
        return web.json_response({"ok": False, "error": "bad request"}, status=400)
    except Exception:
        log.exception("API xatosi: %s", r.path)
        return web.json_response({"ok": False}, status=500)

def auth(r):
    d = dict(parse_qsl(r.headers.get("X-Init", ""), keep_blank_values=True)); h = d.pop("hash", "")
    s = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    k = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    if not h or not hmac.compare_digest(hmac.new(k, s.encode(), hashlib.sha256).hexdigest(), h): raise web.HTTPUnauthorized()
    return json.loads(d["user"])
def adm(r):
    u = auth(r)
    if not is_admin(u["id"]): raise web.HTTPForbidden()
    return u
R = web.RouteTableDef()
@R.get("/")
async def health(r): return web.Response(text="ok")
@R.get("/app")
async def page(r):
    return web.FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "webapp.html"),
                            headers={"Cache-Control": "no-store"})
@R.get("/api/me")
async def me(r): return web.json_response({"admin": is_admin(auth(r)["id"])})
@R.get("/api/courses")
async def api_courses(r):
    u = auth(r); every = r.query.get("all") and is_admin(u["id"])
    return web.json_response(rows("SELECT * FROM courses" + ("" if every else " WHERE active=1")))
@R.post("/api/apply")
async def api_apply(r):
    u = auth(r); d = await r.json()
    ok = await make_app(int(d["course_id"]), u, str(d["name"])[:80], str(d["phone"])[:30], "mini ilova")
    return web.json_response({"ok": ok})
@R.post("/api/admin/course")
async def api_new(r):
    adm(r); d = await r.json(); f = ["title", "lang", "levels", "grp", "price", "schedule", "info"]
    run("INSERT INTO courses(title,lang,levels,grp,price,schedule,info) VALUES(?,?,?,?,?,?,?)", [str(d.get(k, ""))[:1500] for k in f])
    return web.json_response({"ok": True})
@R.post("/api/admin/course/{i}/toggle")
async def api_tg(r): adm(r); run("UPDATE courses SET active=1-active WHERE id=?", (int(r.match_info["i"]),)); return web.json_response({"ok": True})
@R.delete("/api/admin/course/{i}")
async def api_del(r): adm(r); run("DELETE FROM courses WHERE id=?", (int(r.match_info["i"]),)); return web.json_response({"ok": True})
@R.get("/api/admin/apps")
async def api_apps(r):
    adm(r)
    rs = rows("SELECT a.*, c.title, c.grp FROM apps a LEFT JOIN courses c ON c.id=a.course_id ORDER BY a.id DESC LIMIT 100")
    for x in rs: x["link"] = link(x["username"], x["tg_id"])
    return web.json_response(rs)
@R.post("/api/admin/app/{i}/done")
async def api_done(r): adm(r); run("UPDATE apps SET status='ko''rildi' WHERE id=?", (int(r.match_info["i"]),)); return web.json_response({"ok": True})
@R.post("/api/admin/admin")
async def api_adm(r):
    adm(r); d = await r.json(); run("INSERT OR IGNORE INTO admins VALUES(?)", (int(d["tg_id"]),)); return web.json_response({"ok": True})

async def main():
    init()
    app = web.Application(middlewares=[mw]); app.add_routes(R)
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("Web server ishga tushdi, port %s", PORT)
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
