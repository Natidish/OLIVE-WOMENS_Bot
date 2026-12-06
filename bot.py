"""
OLIVE WOMEN'S WELLNESS — Telegram Mini App Bot
Stack: Python + aiogram 3 + aiohttp + SQLite (ነፃ) | Deploy: Render Web Service
"""
import os, hmac, hashlib, json, sqlite3, asyncio, logging, csv, io, re
from urllib.parse import parse_qsl
from datetime import datetime, timedelta
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.types import (InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo,
                           CallbackQuery, Message, BufferedInputFile, FSInputFile, MenuButtonWebApp)

logging.basicConfig(level=logging.INFO)

# ───────────── Environment variables (Render ላይ ይሞላሉ) ─────────────
TOKEN    = os.environ["BOT_TOKEN"]
OWNER_ID = int(os.environ["OWNER_ID"])          # የ bot ባለቤት Telegram ID
BASE_URL = (os.environ.get("RENDER_EXTERNAL_URL") or os.environ["BASE_URL"]).strip().rstrip("/")               # https://olive-bot.onrender.com
DB_PATH  = os.environ.get("DB_PATH", "olive.db")
ADMIN_ENV = {int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip().isdigit()}  # ተጨማሪ admins (ቋሚ)

# ───────────── የጂሙ መረጃ (እዚህ ቀይር ወይም በ Render env ሙላ) ─────────────
GYM = {
    "name":    "OLIVE WOMEN'S WELLNESS",
    "tagline": "Premium All-Female Transformation Studio",
    "phone":   os.environ.get("GYM_PHONE", "+251911000000"),
    "address": os.environ.get("GYM_ADDRESS", "Addis Ababa, Ethiopia"),
    "map":     os.environ.get("GYM_MAP", "https://maps.google.com/?q=9.0108,38.7613"),
    "support": os.environ.get("SUPPORT_USERNAME", "your_username").strip().lstrip("@"),   # ያለ @
}
PAYMENTS = [   # የባንክ / Telebirr መረጃ
    {"bank": "CBE",      "name": "የሂሳብ ባለቤት ስም", "acc": "1000XXXXXXXXX"},
    {"bank": "Telebirr", "name": "የሂሳብ ባለቤት ስም", "acc": "09XXXXXXXX"},
]

PACKAGES = {
  "group": {
    "title": "Sisterhood Group Classes", "icon": "🌸", "badge": "★ MOST POPULAR",
    "desc": "Energetic, supportive, expert-guided training focused on Core Reconnection, Posture & Glute Sculpting.",
    "prices": {1: 16000, 3: 39000, 6: 66000, 12: 108000},
    "short": "💃 ለሴቶች ብቻ የቡድን ስፖርት፣ የአመጋገብ መመሪያ እና ሳምንታዊ ክትትል — በሚደጋገፍ ማህበረሰብ ውስጥ።",
    "notes": {1: "ለመሞከር ተስማሚ", 3: "ውጤት ለማየት ምርጥ ✨", 6: "ቋሚ ለውጥ", 12: "ምርጥ ዋጋ 💎"},
    "features": ["Specialized Female Fitness Group Classes", "Initial Physical & Lifestyle Assessment",
                 "Structured Female-Focused Meal Plan Guidance", "Weekly Progress & Measurement Check-Ins",
                 "100% Female Privacy & Supportive Women's Community"]},
  "vip": {
    "title": "VIP All-Inclusive Personal Training", "icon": "👑", "badge": "1-on-1 PT",
    "desc": "Fully customized transformation program for your body type and goals. Includes Gym Access + Personal Trainer Fee.",
    "prices": {1: 28000, 3: 75000},
    "short": "👑 የራስዎ ግል አሰልጣኝ፣ ለሰውነትዎ አይነት የተበጀ ፕሮግራም እና አመጋገብ።",
    "notes": {1: "ለመጀመር ተስማሚ", 3: "የተሻለ ዋጋ • ጥልቅ ለውጥ ✨"},
    "sessions": {1: 12, 3: 36},
    "features": ["Dedicated 1-on-1 Personal Trainer", "Tailored Meal Plan Guidance (adjusted to your progress)",
                 "Weekly Deep Body Measurement & Progress Tracking", "1-on-1 Mindset & Lifestyle Habit Coaching",
                 "Core Stabilization, Posture Alignment & Body Sculpting"]},
  "open": {
    "title": "Freedom Open Gym", "icon": "🏋🏼‍♀️", "badge": "",
    "desc": "Access all gym facilities and train independently at your own pace.",
    "prices": {1: 12000, 3: 30000, 6: 51000, 12: 84000},
    "short": "🏋🏼‍♀️ በራስዎ ፍጥነት፣ በነፃነት ይለማመዱ — ሁሉም መሳሪያዎች ለእርስዎ።",
    "notes": {1: "ለመሞከር ተስማሚ", 3: "ተወዳጅ ምርጫ", 6: "ቋሚ ልምድ", 12: "ምርጥ ዋጋ 💎"},
    "features": ["Full gym facility access", "Initial Assessment", "Monthly Progress Check"]},
}
GROUP_DISCOUNT_PCT = 10            # 5+ አባላት ሲመዘገቡ
GROUP_MIN_PEOPLE = 5
GROUP_DISCOUNT_PACKAGES = {"group", "open"}   # VIP (1-on-1) ላይ አይተገበርም — ከፈለግህ "vip" ጨምር

def final_price(pkg: str, months: int, people: int):
    base = PACKAGES.get(pkg, {}).get("prices", {}).get(months)
    if not base: return None
    if people >= GROUP_MIN_PEOPLE and pkg in GROUP_DISCOUNT_PACKAGES:
        return round(base * (100 - GROUP_DISCOUNT_PCT) / 100)
    return base

# ───────────── Database (SQLite) ─────────────
bot = Bot(TOKEN)
dp = Dispatcher()
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS members(
  tg_id INTEGER PRIMARY KEY, name TEXT, phone TEXT, age INTEGER, username TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER, pkg TEXT, months INTEGER, people INTEGER,
  price INTEGER, status TEXT, receipt_hash TEXT UNIQUE, created TEXT, expires TEXT);
CREATE TABLE IF NOT EXISTS admins(tg_id INTEGER PRIMARY KEY);
""")
for col in ("receipt BLOB", "reminded INTEGER DEFAULT 0"):      # ለድሮ DB
    try: db.execute(f"ALTER TABLE orders ADD COLUMN {col}")
    except sqlite3.OperationalError: pass
db.commit()

def q1(sql, *a): return db.execute(sql, a).fetchone()[0]
def admins(): return {OWNER_ID} | ADMIN_ENV | {r[0] for r in db.execute("select tg_id from admins")}
def is_admin(uid): return uid in admins()
IsAdmin = F.from_user.id.func(is_admin)
IsOwner = F.from_user.id == OWNER_ID
ORDER_SQL = "select o.*,m.name,m.phone,m.age,m.username from orders o left join members m on m.tg_id=o.tg_id"

async def notify(text):
    for a in admins():
        try: await bot.send_message(a, text)
        except Exception as e: logging.warning("notify %s failed: %s", a, e)

async def backup(caption="🗄 Database backup"):
    try:
        db.commit()
        await bot.send_document(OWNER_ID, FSInputFile(DB_PATH), caption=caption)
    except Exception as e:
        logging.warning("backup failed: %s", e)

def verify(init: str):
    d = dict(parse_qsl(init)); h = d.pop("hash", "")
    s = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(key, s.encode(), hashlib.sha256).hexdigest(), h):
        return None
    return json.loads(d["user"])

def cap(o):
    d = f" (🎁 {GROUP_DISCOUNT_PCT}% Group Discount)" if o["people"] >= GROUP_MIN_PEOPLE and o["pkg"] in GROUP_DISCOUNT_PACKAGES else ""
    return (f"🆕 ትዕዛዝ #{o['id']}\n👤 {o['name']}\n📞 {o['phone']}\n🎂 እድሜ: {o['age']}\n👥 ሰዎች: {o['people']}\n"
            f"📦 {PACKAGES[o['pkg']]['title']} • {o['months']} ወር\n💰 {o['price']:,} ብር{d}\n"
            f"🔗 @{o['username'] or '-'} ({o['tg_id']})\n\nደረሰኙን ያረጋግጡ 👇")

def decision_kb(oid):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ ትክክል", callback_data=f"ok:{oid}"),
                                                  InlineKeyboardButton(text="❌ ውድቅ", callback_data=f"no:{oid}")]])

async def send_order(o, to=None):
    """ደረሰኙን ለ admins (ወይም ለአንድ admin) ይልካል። ቢያንስ ለአንዱ ከደረሰ True"""
    ok = False
    for a in ([to] if to else admins()):
        try:
            if o["receipt"]:
                await bot.send_photo(a, BufferedInputFile(o["receipt"], "receipt.jpg"), caption=cap(o), reply_markup=decision_kb(o["id"]))
            else:
                await bot.send_message(a, cap(o), reply_markup=decision_kb(o["id"]))
            ok = True
        except Exception as e:
            logging.error("send_order to %s failed (OWNER_ID ትክክል ነው? /start ብለዋል?): %s", a, e)
    return ok

# ───────────── Customer handlers ─────────────
def app_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌿 OLIVE ን ክፈት", web_app=WebAppInfo(url=BASE_URL))],
        [InlineKeyboardButton(text="📋 ምዝገባዬ", callback_data="me"),
         InlineKeyboardButton(text="🛟 ድጋፍ", url=f"https://t.me/{GYM['support']}")],
        [InlineKeyboardButton(text="📍 አድራሻ", url=GYM["map"])]])

@dp.message(CommandStart())
async def start(m: Message):
    await m.answer(f"🌿 <b>{GYM['name']}</b>\n<i>{GYM['tagline']}</i>\n\n"
                   "እንኳን በደህና መጡ! ፓኬጅዎን ለመምረጥና ለመመዝገብ ከታች ይጫኑ 👇\n"
                   "🎁 ለአዲስ አባላት የመጀመሪያ ቀን Body & Nutrition Consultation ነፃ ነው!",
                   reply_markup=app_kb(), parse_mode="HTML")

def status_text(uid):
    o = db.execute("select * from orders where tg_id=? and status='approved' order by expires desc limit 1", (uid,)).fetchone()
    if not o: return "ንቁ ምዝገባ የለዎትም። ለመመዝገብ /start ይጫኑ 🌿"
    left = (datetime.fromisoformat(o["expires"]) - datetime.now()).days
    pk = PACKAGES[o["pkg"]]
    if left < 0: return f"⌛ ምዝገባዎ በ {o['expires'][:10]} አብቅቷል። ለማደስ /start ይጫኑ 🌿"
    return f"📋 {pk['icon']} {pk['title']}\n📅 እስከ {o['expires'][:10]} ({left} ቀን ቀርቷል) 💪"

@dp.message(Command("status"))
async def status(m: Message): await m.answer(status_text(m.from_user.id))

@dp.message(Command("id"))
async def my_id(m: Message):
    await m.answer(f"🆔 የእርስዎ Telegram ID: <code>{m.from_user.id}</code>", parse_mode="HTML")

@dp.callback_query(F.data == "me")
async def me(c: CallbackQuery):
    await c.message.answer(status_text(c.from_user.id)); await c.answer()

# ───────────── Admin handlers ─────────────
@dp.message(Command("help"), IsAdmin)
async def help_(m: Message):
    await m.answer("🛠 <b>Admin ትዕዛዞች</b>\n/stats ስታቲስቲክስ\n/pending ያልተረጋገጡ ደረሰኞች\n/members ንቁ አባላት\n"
                   "/find ስም_ወይም_ስልክ\n/export CSV ፋይል\n/broadcast መልዕክት — ለሁሉም አባላት\n/backup\n"
                   "/admins ዝርዝር\n/addadmin ID (ባለቤት)\n/removeadmin ID (ባለቤት)\n/cleardata (ባለቤት — የሙከራ ዳታ ለመሰረዝ)", parse_mode="HTML")

@dp.message(Command("stats"), IsAdmin)
async def stats(m: Message):
    mon = datetime.now().strftime("%Y-%m")
    await m.answer(
        f"📊 <b>Stats</b>\n👥 አባላት: {q1('select count(*) from members')}\n"
        f"✅ ንቁ: {q1('select count(*) from orders where status=? and expires>?', 'approved', datetime.now().isoformat())}\n"
        f"⏳ በመጠባበቅ: {q1('select count(*) from orders where status=?', 'pending')}\n"
        f"💰 የዚህ ወር ገቢ: {q1('select coalesce(sum(price),0) from orders where status=? and created like ?', 'approved', mon + '%'):,} ብር\n"
        f"💰 ጠቅላላ ገቢ: {q1('select coalesce(sum(price),0) from orders where status=?', 'approved'):,} ብር", parse_mode="HTML")

@dp.message(Command("pending"), IsAdmin)
async def pending(m: Message):
    rows = db.execute(ORDER_SQL + " where o.status='pending' order by o.id").fetchall()
    if not rows: return await m.answer("✅ በመጠባበቅ ላይ ያለ ደረሰኝ የለም")
    for o in rows: await send_order(o, to=m.from_user.id)

@dp.message(Command("members"), IsAdmin)
async def members(m: Message):
    rows = db.execute("""select m.name,m.phone,o.pkg,o.months,o.expires from orders o join members m on m.tg_id=o.tg_id
                         where o.status='approved' and o.expires>? order by o.expires limit 50""", (datetime.now().isoformat(),)).fetchall()
    await m.answer("👥 <b>ንቁ አባላት</b>\n" + "\n".join(f"• {r['name']} | {r['phone']} | {r['pkg']} {r['months']}ወር | እስከ {r['expires'][:10]}" for r in rows)
                   if rows else "ንቁ አባል የለም", parse_mode="HTML")

@dp.message(Command("find"), IsAdmin)
async def find(m: Message, command: CommandObject):
    if not command.args: return await m.answer("አጠቃቀም: /find ስም ወይም ስልክ")
    rows = db.execute("select * from members where name like ? or phone like ? limit 10", (f"%{command.args}%",) * 2).fetchall()
    await m.answer("\n".join(f"👤 {r['name']} | 📞 {r['phone']} | @{r['username'] or '-'}\n   " + status_text(r["tg_id"]).replace("\n", " ")
                             for r in rows) or "አልተገኘም")

@dp.message(Command("export"), IsAdmin)
async def export(m: Message):
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["name", "phone", "age", "username", "package", "months", "price", "status", "created", "expires"])
    for r in db.execute("select m.name,m.phone,m.age,m.username,o.pkg,o.months,o.price,o.status,o.created,o.expires from orders o join members m on m.tg_id=o.tg_id order by o.id desc"):
        w.writerow(list(r))
    await m.answer_document(BufferedInputFile(buf.getvalue().encode("utf-8-sig"), "olive_members.csv"))

@dp.message(Command("broadcast"), IsAdmin)
async def broadcast(m: Message, command: CommandObject):
    if not command.args: return await m.answer("አጠቃቀም: /broadcast መልዕክት")
    n = 0
    for r in db.execute("select tg_id from members").fetchall():
        try: await bot.send_message(r[0], f"🌿 <b>OLIVE</b>\n{command.args}", parse_mode="HTML"); n += 1
        except Exception: pass
        await asyncio.sleep(0.05)
    await m.answer(f"📣 ለ {n} አባላት ተልኳል")

@dp.message(Command("backup"), IsAdmin)
async def cmd_backup(m: Message): await backup()

@dp.message(Command("admins"), IsAdmin)
async def list_admins(m: Message): await m.answer("🛠 Admins:\n" + "\n".join(f"• {a}{' (ባለቤት)' if a == OWNER_ID else ''}" for a in sorted(admins())))

@dp.message(Command("addadmin"), IsOwner)
async def add_admin(m: Message, command: CommandObject):
    if not (command.args or "").strip().isdigit(): return await m.answer("አጠቃቀም: /addadmin 123456789\n(አዲሱ admin መጀመሪያ bot ን /start ማለት አለበት። ID ከ @userinfobot ያገኛል)")
    db.execute("insert or ignore into admins values(?)", (int(command.args),)); db.commit()
    await m.answer(f"✅ Admin {command.args} ተጨምሯል")
    try: await bot.send_message(int(command.args), "🛠 የ OLIVE bot admin ሆነዋል። /help ይጫኑ።")
    except Exception: await m.answer("⚠️ መልዕክት አልደረሰውም — bot ን /start እንዲል ንገረው")

@dp.message(Command("removeadmin"), IsOwner)
async def rm_admin(m: Message, command: CommandObject):
    if (command.args or "").strip().isdigit():
        db.execute("delete from admins where tg_id=?", (int(command.args),)); db.commit()
    await m.answer("✅ ተወግዷል")

@dp.message(F.document, IsOwner, F.caption == "/restore")
async def restore(m: Message):
    await bot.download(m.document, "restore.db")
    src = sqlite3.connect("restore.db"); src.backup(db); src.close()
    await m.answer("✅ Database ተመልሷል። /stats ይሞክሩ።")

@dp.message(Command("cleardata"), IsOwner)
async def cleardata(m: Message, command: CommandObject):
    if (command.args or "").strip() != "YES":
        return await m.answer("⚠️ ሁሉንም አባላት እና ትዕዛዞች ይሰርዛል (admins አይነኩም)።\nለመቀጠል: /cleardata YES")
    await backup("🗄 ከመሰረዝ በፊት backup")
    db.execute("delete from orders"); db.execute("delete from members"); db.commit()
    await m.answer("🧹 Database ጸድቷል። አዲስ ለመጀመር ዝግጁ ነው።")

@dp.callback_query(F.data.regexp(r"^(ok|no):\d+$"))
async def decide(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("ፈቃድ የለዎትም", show_alert=True)
    act, oid = c.data.split(":")
    o = db.execute("select * from orders where id=?", (oid,)).fetchone()
    if not o or o["status"] != "pending":
        return await c.answer("ቀድሞ ተወስኗል")
    pk = PACKAGES[o["pkg"]]
    if act == "ok":
        exp = datetime.now() + timedelta(days=30 * o["months"])
        db.execute("update orders set status='approved', expires=?, reminded=0 where id=?", (exp.isoformat(), oid)); db.commit()
        msg = (f"🎉 <b>ክፍያዎ ተረጋግጧል!</b>\n\n{pk['icon']} {pk['title']}\n📅 {o['months']} ወር — እስከ <b>{exp:%d/%m/%Y}</b>\n\n"
               "🎁 የመጀመሪያ ቀንዎ ነፃ Body & Nutrition Consultation ያካትታል።\n"
               f"እንኳን ወደ OLIVE ቤተሰብ በደህና መጡ 🌿💚\n📞 {GYM['phone']}")
        note = f"✅ ጸድቋል (እስከ {exp:%d/%m/%Y})"
    else:
        db.execute("update orders set status='rejected' where id=?", (oid,)); db.commit()
        msg = f"😔 ደረሰኝዎ ሊረጋገጥ አልቻለም።\nእባክዎ ያነጋግሩን: @{GYM['support']} ወይም {GYM['phone']}"
        note = "❌ ውድቅ ተደርጓል"
    try: await bot.send_message(o["tg_id"], msg, parse_mode="HTML")
    except Exception as e: logging.warning("customer notify failed: %s", e)
    try: await c.message.edit_caption(caption=(c.message.caption or "") + f"\n\n{note}")
    except Exception: pass
    await c.answer("ተፈጸመ")
    await notify(f"📝 ትዕዛዝ #{oid}: {note} — {c.from_user.full_name}")
    await backup(f"🗄 Backup (ትዕዛዝ #{oid})")

# ───────────── Web API (Mini App) ─────────────
async def api_config(_):
    return web.json_response({
        "gym": GYM, "payments": PAYMENTS, "packages": PACKAGES,
        "discount": {"pct": GROUP_DISCOUNT_PCT, "min": GROUP_MIN_PEOPLE, "packages": list(GROUP_DISCOUNT_PACKAGES)}})

async def api_order(req: web.Request):
    try:
        f = await req.post()
        u = verify(f.get("initData", ""))
        if not u: return web.json_response({"ok": False, "error": "auth"}, status=403)
        try:
            pkg, months = f["pkg"], int(f["months"]); people = max(1, min(int(f.get("people") or 1), 50))
            name, phone, age = f["name"].strip()[:60], f["phone"].strip()[:20], int(f.get("age") or 0)
            img = f["receipt"].file.read()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid"}, status=400)
        price = final_price(pkg, months, people)
        if not price or not name or not (1000 < len(img) < 8_000_000):
            return web.json_response({"ok": False, "error": "invalid"}, status=400)
        h = hashlib.sha256(img).hexdigest()
        if db.execute("select 1 from orders where receipt_hash=?", (h,)).fetchone():   # አውቶ ቼክ፦ ተደጋጋሚ ደረሰኝ
            return web.json_response({"ok": False, "error": "duplicate"}, status=409)
        now = datetime.now().isoformat()
        db.execute("insert or replace into members values(?,?,?,?,?,?)", (u["id"], name, phone, age, u.get("username"), now))
        oid = db.execute("insert into orders(tg_id,pkg,months,people,price,status,receipt_hash,created,receipt,reminded) values(?,?,?,?,?,?,?,?,?,0)",
                         (u["id"], pkg, months, people, price, "pending", h, now, img)).lastrowid
        db.commit()
        # ደረሰኙ ለ admins ይላካል። ባይደርስም ትዕዛዙ ተቀምጧል (/pending ላይ ይታያል)
        await send_order(db.execute(ORDER_SQL + " where o.id=?", (oid,)).fetchone())
        try: await bot.send_message(u["id"], "🌿 ደረሰኝዎ ደርሶናል! ባለቤቱ አረጋግጦ በቅርቡ መልዕክት ይልክልዎታል። አመሰግናለሁ 🙏")
        except Exception: pass
        return web.json_response({"ok": True})
    except Exception:
        logging.exception("api_order failed")
        return web.json_response({"ok": False, "error": "server"}, status=500)

async def reminders():
    """በየ 3 ሰዓቱ ይፈትሻል፦ ሊያልቅ 3 ቀን ሲቀር እና ሲያልቅ ለአባሉ ይልካል (አንዴ ብቻ)"""
    while True:
        try:
            now = datetime.now()
            for o in db.execute(ORDER_SQL + " where o.status='approved' and o.reminded=0 and o.expires<=? and o.expires>?",
                                ((now + timedelta(days=3)).isoformat(), now.isoformat())).fetchall():
                try:
                    await bot.send_message(o["tg_id"], f"⏰ ሰላም {o['name']}! የ{PACKAGES[o['pkg']]['title']} ምዝገባዎ በ {o['expires'][:10]} (በ3 ቀን ውስጥ) ያበቃል።\n"
                                           "ስፖርትዎ እንዳይቋረጥ አሁኑኑ ያድሱ 🌿💪", reply_markup=app_kb())
                except Exception as e: logging.warning("reminder failed: %s", e)
                db.execute("update orders set reminded=1 where id=?", (o["id"],)); db.commit()
                await notify(f"⏰ {o['name']} ({o['phone']}) ምዝገባ በ 3 ቀን ውስጥ ያበቃል")
            for o in db.execute(ORDER_SQL + " where o.status='approved' and o.reminded<2 and o.expires<=?", (now.isoformat(),)).fetchall():
                try: await bot.send_message(o["tg_id"], "⌛ ምዝገባዎ አብቅቷል። ለማደስ ከታች ይጫኑ 🌿", reply_markup=app_kb())
                except Exception as e: logging.warning("expiry notice failed: %s", e)
                db.execute("update orders set reminded=2 where id=?", (o["id"],)); db.commit()
                await notify(f"⌛ {o['name']} ({o['phone']}) ምዝገባ አብቅቷል")
        except Exception: logging.exception("reminders error")
        await asyncio.sleep(3 * 3600)

async def daily_backup():
    while True:
        await asyncio.sleep(86400); await backup("🗄 Daily backup")

async def index_page(_):
    """ከ webapp/index.html እና index.html አዲሱን ስሪት (UI:n) ራሱ ይመርጣል፤ cache አይደረግም"""
    best, ver = None, -1
    for p in ("webapp/index.html", "index.html"):
        if os.path.exists(p):
            t = open(p, encoding="utf-8").read()
            mm = re.search(r"UI:(\d+)", t); v = int(mm.group(1)) if mm else 0
            if v > ver: best, ver = t, v
    return web.Response(text=best or "index.html not found", content_type="text/html", headers={"Cache-Control": "no-store"})

async def main():
    app = web.Application(client_max_size=12 * 1024 * 1024)
    app.add_routes([web.get("/", index_page),
                    web.get("/health", lambda r: web.Response(text="ok")),
                    web.get("/api/config", api_config), web.post("/api/order", api_order)])
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 8080))).start()
    logging.info("BASE_URL = %s", BASE_URL)
    try:  # የታች "Olive" ቁልፍ URL ከ BASE_URL ጋር ተመሳሳይ እንዲሆን
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Olive", web_app=WebAppInfo(url=BASE_URL)))
    except Exception as e: logging.warning("menu button: %s", e)
    asyncio.create_task(reminders()); asyncio.create_task(daily_backup())
    await notify("🤖 Bot ተነስቷል። /help" + ("\n\n⚠️ Database ባዶ ነው። ዳታ ከጠፋ የመጨረሻውን backup ፋይል በ caption «/restore» ይላኩ።"
                                         if q1("select count(*) from members") == 0 else ""))
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
