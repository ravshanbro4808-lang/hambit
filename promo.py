"""E'lon tayyorlash: rasm (Pillow) + matn (Gemini). Rasmdagi faktlar bazadan olinadi."""
import io, os, re, json, base64, logging
import aiohttp
from PIL import Image, ImageDraw, ImageFont, ImageOps

log = logging.getLogger("promo")
HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1080, 1350
NAVY, BLUE, RED, WHITE = (22, 37, 106), (43, 63, 166), (224, 65, 75), (255, 255, 255)
INK, MUT, LINE = (15, 26, 58), (91, 103, 138), (220, 226, 240)
KOR = re.compile(r"[\u3131-\u318E\uAC00-\uD7A3]")

def font(size, wght=700):
    f = ImageFont.truetype(os.path.join(HERE, "font.ttf"), size)
    f.set_variation_by_axes([wght])
    return f

def kfont(size): return ImageFont.truetype(os.path.join(HERE, "font_kr.otf"), size)

def clean(s):
    # emoji va shriftda yo'q belgilar rasmda kvadrat bo'lib chiqmasligi uchun olib tashlanadi
    s = re.sub(r"[^\w\s.,:;!?'\"()+\-–—/&%№#@ʻʼ‘’“”«»•·]", "", str(s or ""))
    return " ".join(s.split())

def runs(text, size, wght):
    """Koreyscha bo'laklar alohida shriftda chiziladi."""
    out = []
    for ch in text:
        k = bool(KOR.match(ch))
        if out and out[-1][0] == k: out[-1][1] += ch
        else: out.append([k, ch])
    return [(t, kfont(size) if k else font(size, wght)) for k, t in out]

def width(d, text, size, wght): return sum(d.textlength(t, font=f) for t, f in runs(text, size, wght))

def write(d, x, y, text, size, wght=700, fill=WHITE):
    # y — qatorning asos chizig'i
    for t, f in runs(text, size, wght):
        d.text((x, y), t, font=f, fill=fill, anchor="ls"); x += d.textlength(t, font=f)

def wrap(d, text, size, wght, maxw):
    lines = [""]
    for w in text.split():
        t = (lines[-1] + " " + w).strip()
        if width(d, t, size, wght) <= maxw or not lines[-1]: lines[-1] = t
        else: lines.append(w)
    return lines

def fit(d, text, maxw, size, wght=800, max_lines=1, low=22):
    while True:
        ls = wrap(d, text, size, wght, maxw)
        if (len(ls) <= max_lines and all(width(d, l, size, wght) <= maxw for l in ls)) or size <= low: break
        size -= 2
    ls = ls[:max_lines]
    for i, l in enumerate(ls):
        if width(d, l, size, wght) > maxw:
            while l and width(d, l + "…", size, wght) > maxw: l = l[:-1]
            ls[i] = l + "…"
    return ls, size

def gradient(size, a, b):
    g = Image.linear_gradient("L").rotate(35, expand=True).crop((90, 90, 266, 266)).resize(size)
    return Image.composite(Image.new("RGB", size, b), Image.new("RGB", size, a), g)

def poster(c, facts, price, seats, deadline, username, photo=None, taught=("", []), start=(None, "")):
    """c — kurs; facts — [(nom, qiymat)]; taught — (sarlavha, bandlar); start — (kun, oy). PNG baytlari."""
    korean = "koreys" in (c.get("lang") or "").lower()
    head, items = taught
    items = [t for t in (clean(x) for x in items) if t][:6]
    PALE, PINK, SOFT = (205, 212, 245), (255, 190, 194), (240, 243, 252)
    img = gradient((W, H), NAVY, BLUE).convert("RGBA")
    if photo:
        ph = ImageOps.exif_transpose(Image.open(io.BytesIO(photo))).convert("RGB")
        ph = ImageOps.fit(ph, (W, 560)).convert("RGBA")
        shade = Image.linear_gradient("L").resize((W, 560)).point(lambda v: 120 + v * 135 // 255)
        img.paste(Image.composite(Image.new("RGBA", (W, 560), NAVY + (255,)), ph, shade), (0, 0))
    else:
        deco = Image.new("RGBA", (W, H)); dd = ImageDraw.Draw(deco)
        for r, a in ((430, 12), (320, 14), (210, 18)):
            dd.ellipse((1010 - r, 120 - r, 1010 + r, 120 + r), fill=(255, 255, 255, a))
        dd.text((W - 30, 455), "한글" if korean else "Aa", font=kfont(190) if korean else font(230, 800),
                fill=(255, 255, 255, 22), anchor="rs")
        img = Image.alpha_composite(img, deco)
    d = ImageDraw.Draw(img)

    # muhr va markaz nomi
    d.rounded_rectangle((60, 50, 154, 144), 26, fill=RED)
    d.text((107, 97), "한" if korean else "En", font=kfont(56) if korean else font(44, 800), fill=WHITE, anchor="mm")
    write(d, 176, 93, "Haeron Academy", 36, 800)
    write(d, 176, 132, clean(c.get("lang")) or "Til kurslari", 26, 500, PALE)

    # sarlavha (chapda) va boshlanish sanasi varaqasi (o'ngda)
    day, month = start
    has_cal = day is not None
    tw = 660 if has_cal else W - 120
    title, ts = fit(d, clean(c.get("title")) or "Yangi kurs", tw, 92, 800, 2, 44)
    y = 290 - (len(title) - 1) * int(ts * .54)
    for l in title:
        write(d, 60, y, l, ts, 800); y += int(ts * 1.08)
    sub = "Yangi guruhga qabul" + (f"  •  {clean(c['grp'])}" if c.get("grp") else "")
    t, sz = fit(d, sub, tw, 32, 600); write(d, 62, y - int(ts * .2) + 24, t[0], sz, 600, PINK)
    if has_cal:
        d.rounded_rectangle((764, 176, 1028, 468), 34, fill=(8, 14, 48))
        d.rounded_rectangle((756, 164, 1020, 456), 34, fill=WHITE)
        d.rounded_rectangle((756, 164, 1020, 250), 34, fill=RED); d.rectangle((756, 216, 1020, 250), fill=RED)
        for x in (816, 960): d.rounded_rectangle((x - 9, 144, x + 9, 190), 9, fill=PALE)
        d.text((888, 212), "Darslar", font=font(34, 800), fill=WHITE, anchor="mm")
        d.text((888, 322), str(day), font=font(130, 800), fill=INK, anchor="mm")
        d.text((888, 406), f"{month}dan", font=font(36, 800), fill=RED, anchor="mm")
    elif month:
        t, sz = fit(d, f"Darslar boshlanishi: {clean(month)}", W - 120, 34, 800)
        write(d, 62, 470, t[0], sz, 800)

    # oq varaq: nimalar o'rgatiladi
    top, bottom = 500, 1176
    d.rounded_rectangle((40, top, W - 40, bottom), 44, fill=WHITE)
    fy = 1010                       # pastki ma'lumot chizig'i
    if items:
        d.rounded_rectangle((80, top + 40, 92, top + 92), 6, fill=RED)
        write(d, 114, top + 82, head, 42, 800, INK)
        area = fy - (top + 112) - 14
        rh = min(area // len(items), 96)
        for i, v in enumerate(items):
            ry = top + 112 + i * rh
            d.rounded_rectangle((76, ry + 4, W - 76, ry + rh - 6), 20, fill=SOFT)
            cy = ry + (rh - 2) // 2
            d.ellipse((96, cy - 22, 140, cy + 22), fill=RED if i % 2 else BLUE)
            d.line((107, cy + 1, 115, cy + 9, 130, cy - 8), fill=WHITE, width=6, joint="curve")
            ls, vs = fit(d, v, W - 260, 34, 700, 2 if rh >= 90 else 1, 24)
            base = cy + vs * .36 - (len(ls) - 1) * vs * .6
            for j, l in enumerate(ls): write(d, 164, base + j * vs * 1.2, l, vs, 700, INK)
    else:
        t, sz = fit(d, f"{clean(c.get('lang')) or 'Til'} — noldan natijagacha birga o'rganamiz", W - 180, 58, 800, 3, 34)
        for j, l in enumerate(t): d.text((W / 2, 700 + j * sz * 1.3), l, font=font(sz, 800), fill=INK, anchor="mm")

    facts = [(k, clean(v)) for k, v in facts if clean(v)][:4]
    d.line((76, fy, W - 76, fy), fill=LINE, width=3)
    if facts:
        cw = (W - 152) / len(facts)
        for i, (k, v) in enumerate(facts):
            cx = 76 + cw * i + cw / 2
            d.text((cx, fy + 34), k, font=font(22, 600), fill=MUT, anchor="mm")
            ls, vs = fit(d, v, int(cw) - 20, 29, 800, 2, 20)
            for j, l in enumerate(ls):
                d.text((cx, fy + 74 + j * vs * 1.2), l, font=font(vs, 800), fill=INK, anchor="mm")
            if i: d.line((76 + cw * i, fy + 22, 76 + cw * i, fy + 120), fill=LINE, width=3)

    # narx va joylar
    y0 = 1188
    write(d, 62, y0 + 26, "Kurs narxi", 24, 600, PALE)
    p, ps = fit(d, clean(price) or "Kelishiladi", 590, 56, 800)
    write(d, 60, y0 + 86, p[0], ps, 800)
    if seats:
        d.rounded_rectangle((690, y0, W - 50, y0 + 92), 30, fill=RED)
        t, sz = fit(d, seats, 310, 34, 800)
        d.text((860, y0 + 46), t[0], font=font(sz, 800), fill=WHITE, anchor="mm")
    foot = (deadline + "   •   " if deadline else "") + (f"@{username}" if username else "Botimizda ro'yxatdan o'ting")
    t, sz = fit(d, foot, W - 120, 28, 600)
    d.text((W / 2, 1322), t[0], font=font(sz, 600), fill=PALE, anchor="mm")
    out = io.BytesIO(); img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()

async def gemini(key, model, parts, config=None, timeout=60):
    """Gemini javobining bo'laklari. Xato bo'lsa RuntimeError (o'zbekcha izoh bilan)."""
    if not key: raise RuntimeError("Railway'da GEMINI_API_KEY qo'shilmagan")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"role": "user", "parts": parts}]}
    if config: body["generationConfig"] = config
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
            async with s.post(url, headers={"x-goog-api-key": key}, json=body) as r:
                status, j = r.status, await r.json(content_type=None)
    except Exception as e:
        log.warning("Gemini ulanish xatosi: %s", e)
        raise RuntimeError("Gemini javob bermadi, birozdan keyin qayta urinib ko'ring")
    if status != 200:
        log.warning("Gemini %s %s: %s", model, status, str(j)[:300])
        why = {429: "limit tugagan yoki to'lov (billing) yoqilmagan", 403: "kalitga ruxsat yo'q yoki billing yoqilmagan",
               404: "model topilmadi", 400: "so'rov yoki API kalit noto'g'ri"}.get(status, "server xatosi")
        raise RuntimeError(f"Gemini: {why} ({status}, {model})")
    try: return [p for p in j["candidates"][0]["content"]["parts"] if not p.get("thought")]
    except (KeyError, IndexError, TypeError): raise RuntimeError("Gemini bu so'rovga javob bermadi, boshqacha yozib ko'ring")

def img_part(raw):
    mime = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode()}}

async def ask_json(key, model, prompt, image=None):
    parts = [{"text": prompt}] + ([img_part(image)] if image else [])
    out = await gemini(key, model, parts, {"responseMimeType": "application/json"})
    t = "".join(p.get("text", "") for p in out).strip()
    t = re.sub(r"^```(?:json)?|```$", "", t).strip()
    try: j = json.loads(t)
    except ValueError: j = None
    if not isinstance(j, dict): raise RuntimeError("Gemini javobini o'qib bo'lmadi, qayta urinib ko'ring")
    return j

async def make_image(key, model, prompt, image=None):
    """Rasmni ko'rsatma bo'yicha o'zgartiradi (rasm berilmasa, yangisini chizadi). JPEG baytlari."""
    parts = ([img_part(image)] if image else []) + [{"text": prompt}]
    out = await gemini(key, model, parts, {"responseModalities": ["TEXT", "IMAGE"]}, 150)
    for p in out:
        d = p.get("inlineData") or p.get("inline_data")
        if d: return jpeg(base64.b64decode(d["data"]))
    raise RuntimeError("Gemini rasm qaytarmadi. " + "".join(p.get("text", "") for p in out)[:200])

def jpeg(raw, side=1600):
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    im.thumbnail((side, side)); out = io.BytesIO(); im.save(out, "JPEG", quality=90)
    return out.getvalue()

async def ai_text(key, model, c):
    """Sarlavha va qisqa tanishtiruv. Kalit yo'q yoki xato bo'lsa None."""
    if not key: return None
    prompt = (
        "Sen o'quv markazining SMM mutaxassisisan. Telegram kanali uchun kurs e'lonining kirish qismini "
        "o'zbek tilida (lotin yozuvida) yoz: 1-qator diqqat tortadigan qisqa sarlavha, keyin bo'sh qator va "
        "2-3 jumlali jonli tanishtiruv. 350 belgidan oshmasin, 2-4 ta emoji bo'lsin. Narx, sana, vaqt, joy soni, "
        "havola yozma (ularni tizim o'zi qo'shadi). Berilmagan narsani (chegirma, kafolat, natija, o'qituvchi "
        "tajribasi) to'qima. Markdown va HTML ishlatma.\n\n"
        f"Markaz: Haeron Academy\nKurs: {c.get('title')}\nTil: {c.get('lang')}\nDaraja: {c.get('levels')}\n"
        f"Kurs haqida: {c.get('info_text')}\n{c.get('info')}\nO'rgatiladi: {c.get('learn_text')}\n{c.get('learn')}")
    try:
        parts = await gemini(key, model, [{"text": prompt}], timeout=45)
        return "".join(p.get("text", "") for p in parts).replace("**", "").strip()[:450] or None
    except RuntimeError: return None
