import os, sqlite3, logging, calendar, re
from datetime import datetime, date, timedelta, timezone
from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as M, ReplyKeyboardMarkup, ReplyKeyboardRemove, KeyboardButton
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters

TOKEN = os.getenv("BOT_TOKEN")
ADMINS = [int(x) for x in os.getenv("ADMIN_CHAT_ID", "").replace(" ", "").split(",") if x]
VOLUME = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
DB = os.getenv("DATABASE_PATH") or (os.path.join(VOLUME, "k_hotel.db") if VOLUME else "k_hotel.db")
TZ = timezone(timedelta(hours=int(os.getenv("UTC_OFFSET", "6"))))
logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # чтобы токен не попадал в логи

SETTINGS = {"phone": "📞 Телефоны", "whatsapp": "💬 WhatsApp", "address": "📍 Адрес", "map": "🗺 Ссылка на карту", "about": "ℹ️ Об отеле"}
FIELDS = {"name": "Название", "price": "Цена", "descr": "Описание и удобства"}
STATUS = {"new": "⏳ ожидает", "ok": "✅ подтверждена", "no": "❌ отклонена", "cancel": "🚫 отменена"}
MONTHS = "Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь".split()

def sql(query, *args):
    c = sqlite3.connect(DB)
    try:
        with c:
            cur = c.execute(query, args)
            return cur.lastrowid if query.startswith("INSERT") else cur.fetchall()
    finally:
        c.close()

def init_db():
    sql("CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, created TEXT, checkin TEXT, checkout TEXT, guests TEXT, room TEXT, name TEXT, phone TEXT, telegram_id INTEGER)")
    if "status" not in [r[1] for r in sql("PRAGMA table_info(bookings)")]:
        sql("ALTER TABLE bookings ADD COLUMN status TEXT DEFAULT 'new'")
    sql("CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY, name TEXT, price TEXT DEFAULT '', descr TEXT DEFAULT '', hidden INTEGER DEFAULT 0)")
    sql("CREATE TABLE IF NOT EXISTS photos(id INTEGER PRIMARY KEY, room_id INTEGER, file_id TEXT)")
    sql("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT)")
    if not sql("SELECT 1 FROM settings WHERE k='seeded'"):
        for n in ("Одноместный", "Двухместный", "Семейный"):
            sql("INSERT INTO rooms(name) VALUES(?)", n)
        sql("INSERT INTO settings VALUES('seeded','1')")

def get(k):
    r = sql("SELECT v FROM settings WHERE k=?", k)
    return r[0][0] if r else ""

def room(rid):
    r = sql("SELECT name,price,descr,hidden FROM rooms WHERE id=?", rid)
    return r[0] if r else None

HOME = [B("🏠 Главное меню", callback_data="home")]

def menu(uid):
    rows = [[B("🛏 Номера и фото", callback_data="rooms")],
            [B("🛎 Забронировать", callback_data="book:0")],
            [B("📋 Мои заявки", callback_data="my")],
            [B("☎️ Контакты", callback_data="contacts"), B("📍 Где мы", callback_data="location")],
            [B("ℹ️ О K Hotel", callback_data="about")]]
    if uid in ADMINS:
        rows.append([B("⚙️ Админ-панель", callback_data="adm")])
    return M(rows)

async def send(ctx, chat, text, rows=None, photo=None):
    kb = M(rows) if rows else None
    if photo:
        await ctx.bot.send_photo(chat, photo, caption=text[:1024], reply_markup=kb)
    else:
        await ctx.bot.send_message(chat, text[:4096], reply_markup=kb)

async def start(u: Update, ctx):
    ctx.user_data.clear()
    await u.message.reply_text("✨ Добро пожаловать в K Hotel!", reply_markup=ReplyKeyboardRemove())
    await u.message.reply_text("Выберите действие 👇", reply_markup=menu(u.effective_user.id))

async def my_id(u: Update, ctx):
    await u.message.reply_text(f"Ваш ID: {u.effective_user.id}")

async def show_room(ctx, chat, rid, i):
    r = room(rid)
    if not r or r[3]:
        return await send(ctx, chat, "Этот номер сейчас недоступен.", [HOME])
    pics = sql("SELECT file_id FROM photos WHERE room_id=? ORDER BY id", rid)
    text = f"🛏 {r[0]}\n💰 {r[1] or 'Цену уточняйте у администратора'}\n\n{r[2][:800]}"
    rows = []
    if len(pics) > 1:
        i %= len(pics)
        rows.append([B("◀️", callback_data=f"room:{rid}:{i-1}"), B(f"📷 {i+1}/{len(pics)}", callback_data="noop"), B("▶️", callback_data=f"room:{rid}:{i+1}")])
    rows += [[B("🛎 Забронировать этот номер", callback_data=f"book:{rid}")],
             [B("☎️ Позвонить / написать", callback_data="contacts")],
             [B("⬅️ Все номера", callback_data="rooms")], HOME]
    await send(ctx, chat, text, rows, pics[i % len(pics)][0] if pics else None)

async def show_calendar(ctx, chat, y, mo):
    d = ctx.user_data
    today = datetime.now(TZ).date()
    first = date.fromisoformat(d["checkin"]) + timedelta(1) if "checkin" in d else today
    empty = B(" ", callback_data="noop")
    rows = [[B(x, callback_data="noop") for x in "Пн Вт Ср Чт Пт Сб Вс".split()]]
    for week in calendar.monthcalendar(y, mo):
        rows.append([B(str(n), callback_data=f"day:{date(y, mo, n)}") if n and date(y, mo, n) >= first else empty for n in week])
    prev = date(y, mo, 1) - timedelta(1)
    nxt = date(y, mo, 28) + timedelta(7)
    rows.append([B("◀️", callback_data=f"month:{prev.year}:{prev.month}") if (prev.year, prev.month) >= (first.year, first.month) else empty,
                 B("▶️", callback_data=f"month:{nxt.year}:{nxt.month}")])
    rows.append(HOME)
    title = "выезда" if "checkin" in d else "заезда"
    await send(ctx, chat, f"📅 Выберите дату {title}: {MONTHS[mo-1]} {y}", rows)

def fmt(d):
    return date.fromisoformat(d).strftime("%d.%m.%Y") if re.fullmatch(r"\d{4}-\d\d-\d\d", d) else d

def summary(d):
    nights = (date.fromisoformat(d["checkout"]) - date.fromisoformat(d["checkin"])).days
    return (f"🛏 {d['room']}\n📅 {fmt(d['checkin'])} — {fmt(d['checkout'])} (ночей: {nights})\n"
            f"👥 Гостей: {d['guests']}\n👤 {d['name']}\n☎️ {d['phone']}\n📝 {d.get('wish') or 'без пожеланий'}")

async def notify(ctx, text, rows=None):
    for a in ADMINS:
        try:
            await send(ctx, a, text, rows)
        except Exception:
            logging.exception("Не удалось уведомить администратора")

async def admin_room(ctx, chat, rid):
    r = room(rid)
    if not r:
        return await send(ctx, chat, "Номер удалён.", [HOME])
    n = sql("SELECT COUNT(*) FROM photos WHERE room_id=?", rid)[0][0]
    rows = [[B(f"✏️ {v}", callback_data=f"edit:{k}:{rid}")] for k, v in FIELDS.items()]
    rows += [[B("📷 Добавить фото", callback_data=f"addpic:{rid}"), B("🧹 Удалить фото", callback_data=f"clear:{rid}")],
             [B("👁 Показать" if r[3] else "🙈 Скрыть", callback_data=f"hide:{rid}"), B("👀 Как видит гость", callback_data=f"room:{rid}:0")],
             [B("⬅️ Админ-панель", callback_data="adm")]]
    await send(ctx, chat, f"{r[0]}\nЦена: {r[1] or '—'}\nФото: {n}\n{'Скрыт' if r[3] else 'Виден гостям'}\n\n{r[2][:800]}", rows)

async def admin(ctx, chat, act, args):
    d = ctx.user_data
    if act == "adm":
        d.clear()
        rows = [[B(f"🛏 {n}", callback_data=f"aroom:{i}")] for i, n in sql("SELECT id,name FROM rooms ORDER BY id")]
        rows.append([B("➕ Новый номер", callback_data="newroom")])
        rows += [[B(v, callback_data=f"set:{k}")] for k, v in SETTINGS.items()]
        rows += [[B("📨 Новые заявки", callback_data="new")], HOME]
        await send(ctx, chat, "⚙️ Админ-панель", rows)
    elif act == "aroom":
        d.clear()
        await admin_room(ctx, chat, args[0])
    elif act in ("newroom", "set", "edit", "addpic"):
        d.clear()
        d["step"], d["arg"] = act, args
        prompt = {"newroom": "Напишите название номера.", "addpic": "Отправляйте фото по одному или альбомом. Когда закончите, нажмите «Готово»."}.get(act, "Отправьте новый текст одним сообщением.")
        back = f"aroom:{args[-1]}" if act in ("edit", "addpic") else "adm"
        await send(ctx, chat, prompt, [[B("✅ Готово" if act == "addpic" else "✖️ Отмена", callback_data=back)]])
    elif act == "clear":
        sql("DELETE FROM photos WHERE room_id=?", args[0])
        await admin_room(ctx, chat, args[0])
    elif act == "hide":
        sql("UPDATE rooms SET hidden=1-hidden WHERE id=?", args[0])
        await admin_room(ctx, chat, args[0])
    elif act == "new":
        items = sql("SELECT id,room,checkin,checkout,name,phone FROM bookings WHERE status='new' ORDER BY id DESC LIMIT 10")
        if not items:
            await send(ctx, chat, "Новых заявок нет.", [[B("⬅️ Админ-панель", callback_data="adm")]])
        for i, rm, a, b, name, phone in items:
            await send(ctx, chat, f"№{i}: {rm}\n{fmt(a)} — {fmt(b)}\n{name}, {phone}",
                       [[B("✅ Подтвердить", callback_data=f"ok:{i}"), B("❌ Отклонить", callback_data=f"no:{i}")]])
    elif act in ("ok", "no"):
        found = sql("SELECT telegram_id,status FROM bookings WHERE id=?", args[0])
        if not found or found[0][1] != "new":
            return await send(ctx, chat, "Эта заявка уже обработана.")
        sql("UPDATE bookings SET status=? WHERE id=?", act, args[0])
        await send(ctx, chat, f"Заявка №{args[0]}: {STATUS[act]}")
        try:
            await send(ctx, found[0][0], f"Ваша заявка №{args[0]} {STATUS[act]}.", [[B("☎️ Контакты", callback_data="contacts")], HOME])
        except Exception:
            await send(ctx, chat, "Гостю сообщение не доставлено, позвоните ему.")

async def click(u: Update, ctx):
    q = u.callback_query
    await q.answer()
    if q.data == "noop":
        return
    act, *args = q.data.split(":")
    chat, uid, d = q.message.chat.id, q.from_user.id, ctx.user_data
    if act in ("ok", "no"):  # карточку заявки оставляем в чате
        if uid in ADMINS or chat in ADMINS:
            await admin(ctx, chat, act, args)
        return
    try:
        await q.message.delete()
    except Exception:
        pass
    if act in ("adm", "aroom", "newroom", "set", "edit", "addpic", "clear", "hide", "new"):
        if uid in ADMINS:
            await admin(ctx, chat, act, args)
    elif act == "home":
        d.clear()
        await send(ctx, chat, "Главное меню 👇", menu(uid).inline_keyboard)
    elif act == "rooms":
        d.clear()
        rows = [[B(f"{n}{' · ' + p if p else ''}", callback_data=f"room:{i}:0")] for i, n, p in sql("SELECT id,name,price FROM rooms WHERE hidden=0 ORDER BY id")]
        await send(ctx, chat, "🛏 Выберите номер, чтобы посмотреть фото и условия:", rows + [HOME])
    elif act == "room":
        await show_room(ctx, chat, args[0], int(args[1]))
    elif act == "book":
        d.clear()
        r = room(args[0])
        d["room"] = r[0] if r else "Пока не знаю"
        today = datetime.now(TZ)
        await show_calendar(ctx, chat, today.year, today.month)
    elif act in ("month", "day", "guests", "skip", "send") and "room" not in d:
        await send(ctx, chat, "Заявка устарела, начните заново.", [[B("🛎 Забронировать", callback_data="book:0")], HOME])
    elif act == "month":
        await show_calendar(ctx, chat, int(args[0]), int(args[1]))
    elif act == "day":
        day = date.fromisoformat(args[0])
        if "checkin" not in d:
            d["checkin"] = args[0]
            nxt = day + timedelta(1)
            await show_calendar(ctx, chat, nxt.year, nxt.month)
        else:
            d["checkout"] = args[0]
            rows = [[B(str(n), callback_data=f"guests:{n}") for n in range(1, 4)], [B(str(n), callback_data=f"guests:{n}") for n in (4, 5)] + [B("6+", callback_data="guests:6+")], HOME]
            await send(ctx, chat, "👥 Сколько будет гостей?", rows)
    elif act == "guests":
        d["guests"], d["step"] = args[0], "name"
        await send(ctx, chat, "👤 Напишите ваше имя и фамилию.", [HOME])
    elif act == "skip" and "phone" in d:
        d.pop("step", None)
        await confirm(ctx, chat)
    elif act == "send" and "phone" in d:
        bid = sql("INSERT INTO bookings(created,checkin,checkout,guests,room,name,phone,telegram_id,status) VALUES(?,?,?,?,?,?,?,?,'new')",
                  datetime.now(TZ).isoformat(timespec="minutes"), d["checkin"], d["checkout"], d["guests"], d["room"], f"{d['name']}", d["phone"], uid)
        text = f"📩 Новая заявка №{bid}\n\n{summary(d)}\nTelegram ID: {uid}"
        d.clear()
        await notify(ctx, text, [[B("✅ Подтвердить", callback_data=f"ok:{bid}"), B("❌ Отклонить", callback_data=f"no:{bid}")]])
        await send(ctx, chat, f"✅ Заявка №{bid} отправлена! Это ещё не подтверждённая бронь: администратор проверит наличие и ответит.", [HOME])
    elif act == "my":
        items = sql("SELECT id,room,checkin,checkout,status FROM bookings WHERE telegram_id=? ORDER BY id DESC LIMIT 5", uid)
        text = "\n\n".join(f"№{i}: {rm}\n{fmt(a)} — {fmt(b)}\n{STATUS.get(s, s)}" for i, rm, a, b, s in items) or "У вас пока нет заявок."
        rows = [[B(f"Отменить №{i}", callback_data=f"cancel:{i}")] for i, _, _, _, s in items if s in ("new", "ok")]
        await send(ctx, chat, text, rows + [HOME])
    elif act == "cancel":
        if sql("SELECT 1 FROM bookings WHERE id=? AND telegram_id=? AND status IN ('new','ok')", args[0], uid):
            sql("UPDATE bookings SET status='cancel' WHERE id=?", args[0])
            await notify(ctx, f"🚫 Гость отменил заявку №{args[0]}")
        await send(ctx, chat, "Заявка отменена.", [HOME])
    elif act == "contacts":
        text = f"☎️ Контакты K Hotel\n\n{get('phone') or 'Телефон скоро появится.'}"
        digits = re.sub(r"\D", "", get("whatsapp"))
        rows = [[B("💬 Написать в WhatsApp", url=f"https://wa.me/{digits}")]] if digits else []
        await send(ctx, chat, text, rows + [HOME])
    elif act == "location":
        url = get("map")
        rows = [[B("🗺 Открыть карту", url=url)]] if url.startswith("https://") else []
        await send(ctx, chat, f"📍 {get('address') or 'Адрес скоро появится.'}", rows + [HOME])
    elif act == "about":
        await send(ctx, chat, get("about") or "✨ Добро пожаловать в K Hotel!", [HOME])

async def confirm(ctx, chat):
    await send(ctx, chat, f"Проверьте заявку:\n\n{summary(ctx.user_data)}",
               [[B("✅ Отправить", callback_data="send")], [B("✖️ Отмена", callback_data="home")]])

async def message(u: Update, ctx):
    m, d = u.message, ctx.user_data
    chat, uid, step = m.chat.id, u.effective_user.id, d.get("step")
    text = (m.text or "").strip()
    if uid in ADMINS and step in ("addpic", "set", "edit", "newroom"):
        args = d["arg"]
        if step == "addpic":
            if m.photo:
                sql("INSERT INTO photos(room_id,file_id) VALUES(?,?)", args[0], m.photo[-1].file_id)
                await m.reply_text("Фото сохранено ✅", reply_markup=M([[B("✅ Готово", callback_data=f"aroom:{args[0]}")]]))
            return
        if not text:
            return await m.reply_text("Нужен текст.")
        d.clear()
        if step == "newroom":
            rid = sql("INSERT INTO rooms(name) VALUES(?)", text[:50])
            return await admin_room(ctx, chat, rid)
        if step == "edit":
            field, rid = args
            if field in FIELDS:
                sql(f"UPDATE rooms SET {field}=? WHERE id=?", text[:50 if field != "descr" else 800], rid)
            return await admin_room(ctx, chat, rid)
        sql("INSERT OR REPLACE INTO settings VALUES(?,?)", args[0], text[:1000])
        return await send(ctx, chat, "Сохранено ✅", [[B("⬅️ Админ-панель", callback_data="adm")]])
    if step == "name" and text:
        d["name"], d["step"] = text[:80], "phone"
        kb = ReplyKeyboardMarkup([[KeyboardButton("📱 Отправить мой номер", request_contact=True)]], resize_keyboard=True, one_time_keyboard=True)
        await m.reply_text("☎️ Нажмите кнопку ниже или напишите номер телефона.", reply_markup=kb)
    elif step == "phone":
        phone = m.contact.phone_number if m.contact else text
        if not re.fullmatch(r"\+?[\d\s()\-]{7,20}", phone):
            return await m.reply_text("Проверьте номер, например: +996 555 123 456")
        d["phone"], d["step"] = phone, "wish"
        await m.reply_text("Номер принят ✅", reply_markup=ReplyKeyboardRemove())
        await send(ctx, chat, "📝 Есть пожелания? Напишите их или пропустите.", [[B("Пропустить", callback_data="skip")]])
    elif step == "wish" and text:
        d["wish"] = text[:300]
        d.pop("step")
        await confirm(ctx, chat)
    else:
        await m.reply_text("Выберите действие 👇", reply_markup=menu(uid))

def main():
    if not TOKEN:
        raise RuntimeError("Set BOT_TOKEN environment variable")
    init_db()
    app = Application.builder().token(TOKEN).build()
    private = filters.ChatType.PRIVATE
    app.add_handler(CommandHandler(["start", "help", "cancel"], start, filters=private))
    app.add_handler(CommandHandler("id", my_id))
    app.add_handler(CallbackQueryHandler(click))
    app.add_handler(MessageHandler(private & (filters.TEXT | filters.PHOTO | filters.CONTACT) & ~filters.COMMAND, message))
    app.run_polling()

if __name__ == "__main__":
    main()
