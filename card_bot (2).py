#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ФУТБОЛЬНЫЙ КАРТОЧНЫЙ БОТ. Python 3.9+, без сторонних библиотек.
Запуск:  python card_bot.py

ТЗ (промпт), по которому собран бот:
  • паки за монеты и за Telegram Stars, честные шансы видны игроку;
  • карточка из пака: продать или оставить в инвентаре;
  • торговая площадка между игроками (комиссия 5%);
  • состав и матчи (доступны только с полным составом), рейтинг;
  • сезоны с автосбросом карт, монет и рейтинга;
  • админ-панель: карточки, фото, цены, монеты, баны, рассылка, возвраты;
  • крафт: 5 карт одной редкости -> 1 карта редкостью выше;
  • простая навигация: постоянное меню внизу экрана;
  • /card: бесплатная карта раз в час + напоминание;
  • рейтинги задаёт админ по текущему сезону: обычные карты до 91,
    выше только карты событий (с новым сезоном убираются из паков);
  • обмена монет на звёзды НЕТ.
"""
import html, json, os, random, sqlite3, threading, time, traceback
import urllib.request, urllib.error
from datetime import datetime, timezone

# ───────────────────────── НАСТРОЙКИ ─────────────────────────
TOKEN = os.getenv("BOT_TOKEN") or "9139070725:AAHt5BNLIa2ZIVdZR2uAU6yIRsVP3NTneSU"
OWNER_ID = 7723458412
DB_PATH = os.getenv("DB_PATH") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "cards.db")

START_COINS = 2000
MAX_BASE = 91  # потолок рейтинга обычной карты
DAILY_BONUS = 300
SEASON_DAYS = 45
MATCHES_PER_DAY = 10
HOUR = 3600
HOUR_WEIGHTS = {"bronze": 80, "silver": 17, "gold": 2.8, "legend": 0.2}  # карта часа
REWARDS = {"win": (200, 3), "draw": (80, 1), "loss": (30, 0)}  # монеты, очки
MARKET_FEE = 5            # %
MARKET_MAX_MULT = 20      # макс. цена = цена продажи * N (защита от перекачки монет)
MARKET_MIN_AGE = 24 * 3600  # покупать на рынке можно через сутки (защита от твинков)
MARKET_LIMIT = 10         # лотов на игрока
PAGE = 6

RARITY = {  # код: (значок, название, цена продажи)
    "bronze": ("🟫", "Бронза", 50),
    "silver": ("⬜", "Серебро", 150),
    "gold":   ("🟨", "Золото", 500),
    "legend": ("🟪", "Легенда", 2000),
    "event":  ("🔥", "Событие", 3000),
}
PACKS = {  # код: (название, монеты, звёзды, карт, веса редкостей)
    "bronze": ("🥉 Бронзовый пак", 500, 15, 3, {"bronze": 70, "silver": 25, "gold": 4.5, "legend": 0.5, "event": 0.2}),
    "silver": ("🥈 Серебряный пак", 1500, 40, 3, {"bronze": 20, "silver": 55, "gold": 22, "legend": 3, "event": 1}),
    "gold":   ("🥇 Золотой пак", 4000, 100, 3, {"silver": 30, "gold": 60, "legend": 10, "event": 4}),
}
COIN_SHOP = {1000: 25, 5000: 100, 15000: 250}  # монеты: звёзды
POS = {"GK": "Вратарь", "DEF": "Защитник", "MID": "Полузащитник", "FWD": "Нападающий"}
FORMATIONS = {5: ["GK", "DEF", "MID", "MID", "FWD"],
              11: ["GK"] + ["DEF"] * 4 + ["MID"] * 3 + ["FWD"] * 3}
SEED = [  # стартовый набор, фото добавляются через /photo
    ("Роналду", "legend", 86, "FWD"), ("Месси", "legend", 89, "FWD"), ("Мбаппе", "gold", 91, "FWD"),
    ("Холанд", "gold", 91, "FWD"), ("Левандовски", "silver", 86, "FWD"), ("Жиру", "bronze", 79, "FWD"),
    ("Беллингем", "gold", 90, "MID"), ("Де Брёйне", "gold", 89, "MID"), ("Модрич", "silver", 86, "MID"),
    ("Педри", "silver", 86, "MID"), ("Каземиро", "bronze", 81, "MID"), ("Хендерсон", "bronze", 77, "MID"),
    ("Ван Дейк", "gold", 89, "DEF"), ("Диаш", "silver", 87, "DEF"), ("Хакими", "silver", 85, "DEF"),
    ("Маркиньос", "silver", 85, "DEF"), ("Стоунз", "bronze", 81, "DEF"), ("Магуайр", "bronze", 76, "DEF"),
    ("Уокер", "bronze", 80, "DEF"), ("Куртуа", "gold", 89, "GK"), ("Алиссон", "silver", 88, "GK"),
    ("Пикфорд", "bronze", 80, "GK"),
]

# ───────────────────────── БАЗА ДАННЫХ ───────────────────────
db = None

def init_db(path=DB_PATH):
    global db
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, coins INTEGER, points INTEGER DEFAULT 0,
      wins INTEGER DEFAULT 0, draws INTEGER DEFAULT 0, losses INTEGER DEFAULT 0, banned INTEGER DEFAULT 0,
      joined INTEGER, daily INTEGER DEFAULT 0, mday TEXT DEFAULT '', mcount INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, name TEXT, key TEXT UNIQUE, rarity TEXT,
      rating INTEGER, pos TEXT, photo TEXT, active INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, card INTEGER);
    CREATE TABLE IF NOT EXISTS squad(uid INTEGER, slot INTEGER, item INTEGER UNIQUE, PRIMARY KEY(uid, slot));
    CREATE TABLE IF NOT EXISTS market(item INTEGER PRIMARY KEY, seller INTEGER, price INTEGER);
    CREATE TABLE IF NOT EXISTS payments(n INTEGER PRIMARY KEY, charge TEXT UNIQUE, uid INTEGER, stars INTEGER,
      payload TEXT, items TEXT, season INTEGER, refunded INTEGER DEFAULT 0, ts INTEGER);
    CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    """)
    have = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
    for col in ("hourly", "remind", "notified"):
        if col not in have:
            db.execute(f"ALTER TABLE users ADD COLUMN {col} INTEGER DEFAULT 0")
    if "event" not in {r["name"] for r in db.execute("PRAGMA table_info(cards)")}:
        db.execute("ALTER TABLE cards ADD COLUMN event TEXT DEFAULT ''")
    with db:
        x("UPDATE cards SET rating=? WHERE event='' AND rating>?", MAX_BASE, MAX_BASE)
        if not get("season_no"):
            put("season_no", 1)
            put("season_end", int(time.time()) + SEASON_DAYS * 86400)
            put("squad_size", 5)
            for name, rar, rating, pos in SEED:
                add_card(name, rar, rating, pos)

def q(sql, *a):
    return db.execute(sql, a).fetchall()

def q1(sql, *a):
    return db.execute(sql, a).fetchone()

def x(sql, *a):
    return db.execute(sql, a)

def get(k, default=None):
    r = q1("SELECT v FROM settings WHERE k=?", k)
    return r["v"] if r else default

def put(k, v):
    x("INSERT OR REPLACE INTO settings VALUES(?,?)", k, str(v))

def card_key(name, event=""):
    return f"{name}|{event}".casefold() if event else name.casefold()

def add_card(name, rarity, rating, pos, event=""):
    x("INSERT INTO cards(name,key,rarity,rating,pos,event) VALUES(?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
      "name=excluded.name, rarity=excluded.rarity, rating=excluded.rating, pos=excluded.pos, "
      "event=excluded.event, active=1",
      name, card_key(name, event), rarity, rating, pos, event)

def card_by_name(text):
    """«Имя» - обычная карта, «Имя | Событие» - карта события."""
    name, _, event = text.partition("|")
    return q1("SELECT * FROM cards WHERE key=?", card_key(name.strip(), event.strip()))

def pack(code):
    name, coins, stars, n, w = PACKS[code]
    return name, int(get(f"coins_{code}", coins)), int(get(f"stars_{code}", stars)), n, w

ITEM_SQL = "SELECT i.id item, i.uid, c.* FROM items i JOIN cards c ON c.id=i.card "

def item(iid):
    return q1(ITEM_SQL + "WHERE i.id=?", iid)

def listed(iid):
    return q1("SELECT 1 FROM market WHERE item=?", iid) is not None

# ───────────────────────── TELEGRAM API ──────────────────────
def api(method, _timeout=30, **params):
    """Возвращает result или None при ошибке."""
    data = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
    for _ in range(3):
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data,
                                         {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=_timeout) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            body = json.loads(e.read() or b"{}")
            if e.code == 429:
                time.sleep(body.get("parameters", {}).get("retry_after", 2) + 1)
                continue
            if "not modified" not in body.get("description", ""):
                print("API", method, body.get("description"))
            return None
        except Exception as e:  # сеть: токен в лог не пишем
            print("Сеть:", method, type(e).__name__)
            return None
    return None

# ───────────────────────── ОФОРМЛЕНИЕ ────────────────────────
def fancy(s):
    """Жирный unicode-шрифт (только латиница и цифры, для кириллицы такого нет)."""
    out = ""
    for ch in str(s):
        if "A" <= ch <= "Z": ch = chr(0x1D5D4 + ord(ch) - 65)
        elif "a" <= ch <= "z": ch = chr(0x1D5EE + ord(ch) - 97)
        elif "0" <= ch <= "9": ch = chr(0x1D7EC + ord(ch) - 48)
        out += ch
    return out

def esc(s):
    return html.escape(str(s), quote=False)

def title(t):
    return f"<b>{t}</b>\n\n"

def btn(text, data, style=None):
    b = {"text": text, "callback_data": data}
    if style:  # primary - синяя, success - зелёная, danger - красная
        b["style"] = style
    return b

BACK = [btn("⬅️ Меню", "menu")]

def show(chat, text, kb=None, photo=None, msg=None):
    """Отправить экран или заменить предыдущий."""
    markup = {"inline_keyboard": kb} if kb else None
    if msg:
        if not photo and "photo" not in msg:
            api("editMessageText", chat_id=chat, message_id=msg["message_id"], text=text,
                parse_mode="HTML", reply_markup=markup)
            return
        api("deleteMessage", chat_id=chat, message_id=msg["message_id"])
    if photo and api("sendPhoto", chat_id=chat, photo=photo, caption=text, parse_mode="HTML", reply_markup=markup):
        return
    api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", reply_markup=markup)

def full_name(c):
    return f"{c['name']} · {c['event']}" if c["event"] else c["name"]

def label(c):
    return f"{RARITY[c['rarity']][0]} {full_name(c)} · {c['rating']}"

def card_text(c):
    icon, rname, price = RARITY[c["rarity"]]
    return (f"{icon} <b>{esc(full_name(c))}</b>\n\n⭐ {fancy(c['rating'])} · {fancy(c['pos'])} · {rname}\n"
            f"💰 {price} 🪙")

def pager(prefix, page, total):
    row = []
    if page > 0: row.append(btn("◀️", f"{prefix}:{page - 1}", "primary"))
    if (page + 1) * PAGE < total: row.append(btn("▶️", f"{prefix}:{page + 1}", "primary"))
    return [row] if row else []

# ───────────────────────── ИГРА ──────────────────────────────
def register(f):
    name = (f.get("first_name") or "Игрок")[:30]
    with db:
        x("INSERT OR IGNORE INTO users(id,name,coins,joined) VALUES(?,?,?,?)", f["id"], name, START_COINS, int(time.time()))
        x("UPDATE users SET name=? WHERE id=?", name, f["id"])
    return q1("SELECT * FROM users WHERE id=?", f["id"])

NAV = {"🃏 Карта часа": "hour", "🎁 Паки": "shop", "🎒 Мои карты": "inv", "⚔️ Матч": "match",
       "👥 Состав": "squad", "🛒 Рынок": "mkt", "🏠 Меню": "menu"}
CRAFT = {"bronze": "silver", "silver": "gold", "gold": "legend"}
CRAFT_NEED = 5

def bottom_keyboard(uid):
    """Постоянные кнопки под полем ввода."""
    def key(text, style=None):
        return {"text": text, **({"style": style} if style else {})}
    rows = [[key("🃏 Карта часа", "success")],
            [key("🎁 Паки", "success"), key("🎒 Мои карты", "primary")],
            [key("⚔️ Матч", "danger"), key("👥 Состав", "primary")],
            [key("🛒 Рынок"), key("🏠 Меню")]]
    if uid == OWNER_ID:
        rows.append([key("🛠 Админ")])
    return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}

def next_step(u):
    if not q1("SELECT 1 FROM items WHERE uid=?", u["id"]):
        return "Возьми первую карту"
    if len(squad_of(u["id"])) < len(formation()):
        return "Собери состав"
    return "Играй матч"

def active_events():
    return [r["event"] for r in q("SELECT DISTINCT event FROM cards WHERE active=1 AND event!=''")]

def menu(u, msg=None):
    days = max(0, (int(get("season_end")) - int(time.time())) // 86400)
    text = (title(f"⚽ {fancy('FOOTBALL CARDS')}") +
            f"💰 {fancy(u['coins'])}    🏆 {fancy(u['points'])}\n\n"
            f"📅 Сезон {get('season_no')} · {days} дн.\n\n" +
            "".join(f"🔥 {esc(e)}\n\n" for e in active_events()) + f"👉 <i>{next_step(u)}</i>")
    kb = [[btn("🃏 Карта часа", "hour", "success")],
          [btn("🎉 Бонус", "daily", "success"), btn("🔥 Крафт", "craft", "danger")],
          [btn("🏆 Топ", "top", "primary"), btn("⭐ Монеты", "coins", "primary")],
          [btn("❓ Помощь", "help")]]
    show(u["id"], text, kb, msg=msg)

HELP = (title("❓ ПОМОЩЬ") +
        "🃏 /card — карта раз в час\n\n🎁 Паки — новые карты\n\n👥 Состав → ⚔️ Матч\n\n"
        f"🔥 Крафт — {CRAFT_NEED} карт → 1 лучше\n\n🛒 Рынок — торговля\n\n🔥 События — особые карты в паках\n\n/terms")

# ─────────────────────── КАРТА ЧАСА ──────────────────────────
def remind_btn(u):
    return btn("🔕 Не напоминать", "remind") if u["remind"] else btn("🔔 Напомнить", "remind", "primary")

def hour_card(u, msg=None):
    left = u["hourly"] + HOUR - int(time.time())
    if left > 0:
        return show(u["id"], title("🃏 КАРТА ЧАСА") + f"⏳ Через {(left + 59) // 60} мин",
                    [[remind_btn(u)], BACK], msg=msg)
    with db:
        ids = draw(u["id"], 1, HOUR_WEIGHTS)
        if ids:
            x("UPDATE users SET hourly=?, notified=0 WHERE id=?", int(time.time()), u["id"])
    if ids:
        reveal(u["id"], ids, 0, msg)
    else:
        show(u["id"], "Карт пока нет", [BACK], msg=msg)

def remind_ready():
    """Одно напоминание, когда карта снова доступна."""
    rows = q("SELECT id FROM users WHERE remind=1 AND notified=0 AND banned=0 AND hourly<=? LIMIT 20",
             int(time.time()) - HOUR)
    for r in rows:
        with db:
            x("UPDATE users SET notified=1 WHERE id=?", r["id"])
        show(r["id"], "🃏 Новая карта готова", [[btn("Открыть", "hour", "success")]])

# ───────────────────────── КРАФТ ─────────────────────────────
def free_cards(uid, rarity):
    """Свободные карты (не в составе и не на рынке): сначала лишние дубликаты, потом слабые."""
    rows = q(ITEM_SQL + "WHERE i.uid=? AND c.rarity=? AND i.id NOT IN (SELECT item FROM market) "
             "AND i.id NOT IN (SELECT item FROM squad) ORDER BY c.rating, i.id", uid, rarity)
    seen, extra, single = set(), [], []
    for c in rows:
        (extra if c["id"] in seen else single).append(c)
        seen.add(c["id"])
    return extra + single

def craft_menu(u, msg):
    kb = []
    for low, high in CRAFT.items():
        have = len(free_cards(u["id"], low))
        kb.append([btn(f"{RARITY[low][0]} → {RARITY[high][0]} {RARITY[high][1]} ({have}/{CRAFT_NEED})",
                       f"cf:{low}", "success" if have >= CRAFT_NEED else None)])
    show(u["id"], title("🔥 КРАФТ КАРТ") + f"{CRAFT_NEED} карт → 1 лучше", kb + [BACK], msg=msg)

def craft_preview(u, low, msg):
    cards = free_cards(u["id"], low)[:CRAFT_NEED]
    if len(cards) < CRAFT_NEED:
        return f"Нужно {CRAFT_NEED} свободных карт, есть {len(cards)}"
    ids = "-".join(str(c["item"]) for c in cards)
    show(u["id"], title("🔥 ЭТИ КАРТЫ СГОРЯТ") + "\n".join(esc(label(c)) for c in cards) +
         f"\n\n➡️ <b>{RARITY[CRAFT[low]][1]}</b>",
         [[btn("🔥 Скрафтить", f"cd:{low}:{ids}", "danger")], [btn("⬅️ Назад", "craft")]], msg=msg)

def craft(uid, low, ids, msg):
    if low not in CRAFT or len(set(ids)) != CRAFT_NEED or not set(ids) <= {c["item"] for c in free_cards(uid, low)}:
        return "Этих карт уже нет, открой крафт заново"
    pool = q("SELECT id FROM cards WHERE active=1 AND rarity=?", CRAFT[low])
    if not pool:
        return "Карт такой редкости пока нет"
    with db:
        for iid in ids:
            x("DELETE FROM items WHERE id=?", iid)
        new = x("INSERT INTO items(uid,card) VALUES(?,?)", uid, random.choice(pool)["id"]).lastrowid
    c = item(new)
    show(uid, title("✨ НОВАЯ КАРТА") + card_text(c),
         [[btn("🔥 Ещё крафт", "craft", "danger"), btn("🎒 Мои карты", "inv:0", "primary")]], c["photo"], msg)

def chances(weights):
    have = {r["rarity"] for r in q("SELECT DISTINCT rarity FROM cards WHERE active=1")}
    w = {k: v for k, v in weights.items() if k in have}
    total = sum(w.values())
    return {k: v / total for k, v in w.items()} if total else {}

def shop(u, msg):
    text = title("🎁 ПАКИ") + f"💰 {u['coins']}"
    kb = []
    for code in PACKS:
        name, coins, stars, n, w = pack(code)
        odds = " ".join(f"{RARITY[r][0]}{p * 100:.3g}%" for r, p in chances(w).items())
        text += f"\n\n<b>{name}</b> · {n} шт.\n{odds}"
        kb.append([btn(f"{name.split()[0]} {coins} 🪙", f"buy:{code}", "success"),
                   btn(f"{name.split()[0]} {stars} ⭐", f"star:{code}", "primary")])
    text += "\n\n<i>Сгорает в конце сезона</i>"
    show(u["id"], text, kb + [BACK], msg=msg)

def draw(uid, n, weights):
    """Создаёт n случайных карт. Вызывать внутри транзакции."""
    ch = chances(weights)
    if not ch:
        return []
    ids = []
    for _ in range(n):
        rar = random.choices(list(ch), list(ch.values()))[0]
        c = random.choice(q("SELECT id FROM cards WHERE active=1 AND rarity=?", rar))
        ids.append(x("INSERT INTO items(uid,card) VALUES(?,?)", uid, c["id"]).lastrowid)
    return ids

def open_pack(uid, code):
    _, _, _, n, w = pack(code)
    return draw(uid, n, w)

def reveal(uid, ids, idx, msg=None):
    while idx < len(ids):
        c = item(ids[idx])
        if c and c["uid"] == uid and not listed(c["item"]):
            break
        idx += 1
    if idx >= len(ids):
        u = q1("SELECT * FROM users WHERE id=?", uid)
        first = [remind_btn(u)] if len(ids) == 1 else [btn("🎁 Ещё пак", "shop", "success")]
        show(uid, "✅ Готово", [first, [btn("🎒 Мои карты", "inv:0", "primary")], BACK], msg=msg)
        return
    s = "-".join(map(str, ids))
    kb = [[btn(f"💰 +{RARITY[c['rarity']][2]}", f"rs:{s}:{idx}", "danger"),
           btn("📥 Оставить", f"rk:{s}:{idx}", "success")]]
    if idx + 1 < len(ids):
        kb.append([btn("📦 Оставить все", f"rk:{s}:{len(ids)}", "primary")])
    head = "🃏 КАРТА ЧАСА" if len(ids) == 1 else f"✨ {idx + 1} / {len(ids)}"
    show(uid, title(head) + card_text(c), kb, c["photo"], msg)

def sell(uid, iid):
    c = item(iid)
    if not c or c["uid"] != uid or listed(iid):
        return "Эту карту продать нельзя"
    price = RARITY[c["rarity"]][2]
    with db:
        x("DELETE FROM squad WHERE item=?", iid)
        x("DELETE FROM items WHERE id=?", iid)
        x("UPDATE users SET coins=coins+? WHERE id=?", price, uid)
    return f"Продано: +{price} 🪙"

def inventory(u, page, msg):
    rows = q(ITEM_SQL + "WHERE i.uid=? ORDER BY c.rating DESC, i.id", u["id"])
    page = max(0, min(page, (len(rows) - 1) // PAGE))
    mark = {r["item"]: " 🛒" for r in q("SELECT item FROM market WHERE seller=?", u["id"])}
    mark.update({r["item"]: " ✅" for r in q("SELECT item FROM squad WHERE uid=?", u["id"])})
    kb = [[btn(label(c) + mark.get(c["item"], ""), f"card:{c['item']}")] for c in rows[page * PAGE:(page + 1) * PAGE]]
    text = title("🎒 МОИ КАРТЫ") + (f"Всего: {len(rows)}\n\n✅ состав · 🛒 рынок" if rows else "Пусто")
    show(u["id"], text, kb + pager("inv", page, len(rows)) + [BACK], msg=msg)

def view_item(u, iid, msg):
    c = item(iid)
    if not c or c["uid"] != u["id"]:
        return inventory(u, 0, msg)
    if listed(iid):
        kb = [[btn("❌ Снять с рынка", f"unlist:{iid}", "danger")]]
    else:
        base = RARITY[c["rarity"]][2]
        kb = [[btn(f"💰 Продать +{base}", f"sell:{iid}", "danger")],
              [btn(f"🛒 {base * m} 🪙", f"list:{iid}:{base * m}", "primary") for m in (2, 4, 8)],
              [btn("✏️ Своя цена", f"price:{iid}", "primary")]]
    show(u["id"], card_text(c), kb + [[btn("⬅️ Инвентарь", "inv:0")]], c["photo"], msg)

def list_item(uid, iid, price):
    c = item(iid)
    if not c or c["uid"] != uid or listed(iid):
        return "Эту карту выставить нельзя"
    base = RARITY[c["rarity"]][2]
    if not base <= price <= base * MARKET_MAX_MULT:
        return f"Цена должна быть от {base} до {base * MARKET_MAX_MULT}"
    if q1("SELECT COUNT(*) n FROM market WHERE seller=?", uid)["n"] >= MARKET_LIMIT:
        return f"Максимум лотов: {MARKET_LIMIT}"
    with db:
        x("DELETE FROM squad WHERE item=?", iid)
        x("INSERT INTO market VALUES(?,?,?)", iid, uid, price)
    return "Карта выставлена на рынок ✅"

def market(u, page, msg):
    total = q1("SELECT COUNT(*) n FROM market")["n"]
    page = max(0, min(page, (total - 1) // PAGE))
    rows = q("SELECT m.price, m.seller, i.id item, c.* FROM market m JOIN items i ON i.id=m.item "
             "JOIN cards c ON c.id=i.card ORDER BY c.rating DESC, m.price LIMIT ? OFFSET ?", PAGE, page * PAGE)
    kb = [[btn(f"{label(r)} — {r['price']}🪙" + (" (твой)" if r["seller"] == u["id"] else ""), f"lot:{r['item']}")] for r in rows]
    text = title("🛒 РЫНОК") + f"💰 {u['coins']}\n\nЛотов: {total} · комиссия {MARKET_FEE}%"
    show(u["id"], text, kb + pager("mkt", page, total) + [BACK], msg=msg)

def view_lot(u, iid, msg):
    lot, c = q1("SELECT * FROM market WHERE item=?", iid), item(iid)
    if not lot or not c:
        return market(u, 0, msg)
    mine = lot["seller"] == u["id"]
    kb = [[btn("❌ Снять с рынка", f"unlist:{iid}", "danger") if mine else
           btn(f"✅ Купить за {lot['price']} 🪙", f"take:{iid}:{lot['price']}", "success")],
          [btn("⬅️ Рынок", "mkt:0")]]
    show(u["id"], card_text(c) + f"\n🏷 Цена: <b>{lot['price']}</b> 🪙", kb, c["photo"], msg)

def buy_lot(u, iid, price):
    lot = q1("SELECT * FROM market WHERE item=?", iid)
    if not lot or lot["price"] != price: return "Лот уже недоступен"
    if lot["seller"] == u["id"]: return "Это твой лот"
    if time.time() - u["joined"] < MARKET_MIN_AGE: return "Покупки на рынке открываются через 24 часа после старта"
    if u["coins"] < price: return "Не хватает монет"
    income = price - price * MARKET_FEE // 100
    with db:
        x("DELETE FROM market WHERE item=?", iid)
        x("UPDATE items SET uid=? WHERE id=?", u["id"], iid)
        x("UPDATE users SET coins=coins-? WHERE id=?", price, u["id"])
        x("UPDATE users SET coins=coins+? WHERE id=?", income, lot["seller"])
    api("sendMessage", chat_id=lot["seller"], text=f"💸 Твоя карта «{item(iid)['name']}» продана: +{income} 🪙")
    return "Куплено! Карта в инвентаре ✅"

# ───────────────────── СОСТАВ И МАТЧИ ────────────────────────
def formation():
    return FORMATIONS[int(get("squad_size", 5))]

def squad_of(uid):
    return {r["slot"]: item(r["item"]) for r in q("SELECT slot,item FROM squad WHERE uid=?", uid)}

def squad_view(u, msg):
    sq, f = squad_of(u["id"]), formation()
    kb = [[btn(f"{p} · {label(sq[i])}" if i in sq else f"➕ {POS[p]}", f"slot:{i}", None if i in sq else "primary")]
          for i, p in enumerate(f)]
    avg = sum(c["rating"] for c in sq.values()) / len(f)
    text = title("👥 СОСТАВ") + f"{len(sq)} / {len(f)}\n\nСила: {avg:.1f}"
    kb.append([btn("⚡ Авто-состав", "auto", "success"), btn("🗑 Очистить", "clear", "danger")])
    show(u["id"], text, kb + [BACK], msg=msg)

def candidates(uid, slot):
    """Свободные карты нужной позиции; одного игрока дважды ставить нельзя."""
    used = {c["name"].casefold() for i, c in squad_of(uid).items() if i != slot}
    seen, out = set(), []
    for c in q(ITEM_SQL + "WHERE i.uid=? AND c.pos=? AND i.id NOT IN (SELECT item FROM market) "
               "ORDER BY c.rating DESC", uid, formation()[slot]):
        player = c["name"].casefold()
        if player not in used and player not in seen:
            seen.add(player)
            out.append(c)
    return out

def set_slot(uid, slot, iid):
    if not 0 <= slot < len(formation()) or iid not in [c["item"] for c in candidates(uid, slot)]:
        return "Нельзя поставить эту карту"
    with db:
        x("DELETE FROM squad WHERE item=? OR (uid=? AND slot=?)", iid, uid, slot)
        x("INSERT INTO squad VALUES(?,?,?)", uid, slot, iid)
    return "Игрок в составе ✅"

def auto_squad(uid):
    with db:
        x("DELETE FROM squad WHERE uid=?", uid)
    for slot in range(len(formation())):
        c = candidates(uid, slot)
        if c:
            set_slot(uid, slot, c[0]["item"])

def play(u, msg):
    f, sq = formation(), squad_of(u["id"])
    if len(sq) < len(f):
        return show(u["id"], title("⚔️ МАТЧ") + f"Нужен полный состав: {len(sq)} / {len(f)}",
                    [[btn("⚡ Собрать и играть", "autoplay", "success")], [btn("👥 К составу", "squad", "primary")]], msg=msg)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    count = u["mcount"] if u["mday"] == today else 0
    if count >= MATCHES_PER_DAY:
        return show(u["id"], title("⚔️ МАТЧ") + "Лимит на сегодня", [BACK], msg=msg)
    mine = sum(c["rating"] for c in sq.values()) / len(f)
    rivals = q("SELECT u.id, u.name, AVG(c.rating) power FROM squad s JOIN users u ON u.id=s.uid "
               "JOIN items i ON i.id=s.item JOIN cards c ON c.id=i.card WHERE u.id!=? AND u.banned=0 "
               "GROUP BY u.id HAVING COUNT(*)=?", u["id"], len(f))
    if rivals:
        rv = random.choice(rivals)
        rname, power = rv["name"], rv["power"]
    else:
        rname, power = "Бот-соперник", mine + random.uniform(-5, 5)
    p = 1 / (1 + 10 ** ((power - mine) / 15))
    attackers = [c for c in sq.values() if c["pos"] in ("FWD", "MID")] or list(sq.values())
    goals, me, him = [], 0, 0
    for minute in sorted(random.sample(range(1, 91), 10)):
        if random.random() > 0.3:
            continue
        if random.random() < p:
            me += 1
            goals.append(f"⚽ {minute}' {esc(random.choice(attackers)['name'])}")
        else:
            him += 1
            goals.append(f"🥅 {minute}' гол соперника")
    res = "win" if me > him else "loss" if me < him else "draw"
    coins, pts = REWARDS[res]
    col = {"win": "wins", "draw": "draws", "loss": "losses"}[res]
    with db:
        x(f"UPDATE users SET coins=coins+?, points=points+?, {col}={col}+1, mday=?, mcount=? WHERE id=?",
          coins, pts, today, count + 1, u["id"])
    head = {"win": "🏆 ПОБЕДА", "draw": "🤝 НИЧЬЯ", "loss": "💔 ПОРАЖЕНИЕ"}[res]
    text = (title(head) + f"<b>{esc(u['name'])}</b> {fancy(me)} : {fancy(him)} <b>{esc(rname)}</b>\n"
            f"\n{chr(10).join(goals) or 'Без голов'}\n\n"
            f"+{coins} 🪙 · +{pts} 🏆\n\n{count + 1} / {MATCHES_PER_DAY}")
    show(u["id"], text, [[btn("⚔️ Ещё матч", "match", "danger")], BACK], msg=msg)

def top_text(limit=10):
    rows = q("SELECT * FROM users WHERE banned=0 AND points>0 ORDER BY points DESC, wins DESC LIMIT ?", limit)
    medals = ["🥇", "🥈", "🥉"]
    return "\n".join(f"{medals[i] if i < 3 else str(i + 1) + '.'} {esc(r['name'])} — <b>{r['points']}</b>"
                     for i, r in enumerate(rows)) or "Пока никого. Будь первым!"

# ───────────────────────── СЕЗОНЫ ────────────────────────────
def broadcast(text):
    ids = [r["id"] for r in q("SELECT id FROM users WHERE banned=0")]
    def run():
        for uid in ids:
            api("sendMessage", chat_id=uid, text=text, parse_mode="HTML")
            time.sleep(0.05)
    threading.Thread(target=run, daemon=True).start()

def new_season():
    n = int(get("season_no"))
    winners = top_text(3)
    with db:
        for t in ("items", "squad", "market"):
            x(f"DELETE FROM {t}")
        x("UPDATE cards SET active=0 WHERE event!=''")
        x("UPDATE users SET coins=?, points=0, wins=0, draws=0, losses=0, daily=0, mday='', mcount=0, hourly=0, notified=0", START_COINS)
        put(f"winners_{n}", winners)
        put("season_no", n + 1)
        put("season_end", int(time.time()) + SEASON_DAYS * 86400)
    broadcast(title(f"🏁 СЕЗОН {n} ЗАВЕРШЁН") + winners + f"\n\n🚀 Начался сезон {n + 1}. Всё с нуля!")

# ───────────────────────── ЗВЁЗДЫ ────────────────────────────
def price_of(payload):
    """payload: pack:код:сезон или coins:кол-во:сезон -> цена в звёздах или None."""
    try:
        kind, val, season = payload.split(":")
        if season != get("season_no"): return None
        if kind == "pack": return pack(val)[2] if chances(PACKS[val][4]) else None
        return COIN_SHOP[int(val)] if kind == "coins" else None
    except (KeyError, ValueError):
        return None

def invoice(uid, kind, val):
    payload = f"{kind}:{val}:{get('season_no')}"
    stars = price_of(payload)
    if not stars:
        return
    name = pack(val)[0] if kind == "pack" else f"{val} монет"
    api("sendInvoice", chat_id=uid, title=name, payload=payload, currency="XTR", provider_token="",
        description="Цифровой товар в игре. Сгорает в конце сезона. Обмена на звёзды нет.",
        prices=[{"label": name, "amount": stars}])

def precheckout(p):
    u = q1("SELECT banned FROM users WHERE id=?", p["from"]["id"])
    ok = bool(u) and not u["banned"] and p["currency"] == "XTR" and price_of(p["invoice_payload"]) == p["total_amount"]
    api("answerPreCheckoutQuery", pre_checkout_query_id=p["id"], ok=ok,
        error_message=None if ok else "Счёт устарел. Открой магазин заново.")

def paid(u, sp):
    charge, payload = sp["telegram_payment_charge_id"], sp["invoice_payload"]
    if q1("SELECT 1 FROM payments WHERE charge=?", charge):
        return  # повторная доставка: не начисляем дважды
    kind, val, _ = payload.split(":")
    ids = []
    with db:
        if kind == "pack":
            ids = open_pack(u["id"], val)
        else:
            x("UPDATE users SET coins=coins+? WHERE id=?", int(val), u["id"])
        x("INSERT INTO payments(charge,uid,stars,payload,items,season,ts) VALUES(?,?,?,?,?,?,?)",
          charge, u["id"], sp["total_amount"], payload, json.dumps(ids), int(get("season_no")), int(time.time()))
    if ids:
        reveal(u["id"], ids, 0)
    else:
        show(u["id"], f"✅ Начислено <b>{val}</b> 🪙", [BACK])

def revoke(charge):
    """Забрать товар после возврата звёзд."""
    p = q1("SELECT * FROM payments WHERE charge=? AND refunded=0", charge)
    if not p:
        return
    kind, val, _ = p["payload"].split(":")
    with db:
        x("UPDATE payments SET refunded=1 WHERE charge=?", charge)
        if p["season"] != int(get("season_no")):
            return
        if kind == "coins":
            x("UPDATE users SET coins=MAX(0,coins-?) WHERE id=?", int(val), p["uid"])
        for iid in json.loads(p["items"]):
            c = item(iid)
            if c and c["uid"] == p["uid"]:
                for t, col in (("squad", "item"), ("market", "item"), ("items", "id")):
                    x(f"DELETE FROM {t} WHERE {col}=?", iid)
            else:  # карту уже продали: списываем её стоимость монетами
                x("UPDATE users SET coins=MAX(0,coins-?) WHERE id=?", pack(val)[1] // pack(val)[3], p["uid"])

# ───────────────────────── АДМИНКА ───────────────────────────
ADMIN_HELP = f"""<b>Команды админа</b>
<blockquote><code>/addcard Имя | редкость | рейтинг | позиция</code>
Редкость: bronze silver gold legend
Позиция: GK DEF MID FWD
Рейтинг до {MAX_BASE}
<code>/rating Имя 88</code> — можно списком, по строке на игрока
<code>/addevent Имя | Событие | 94</code> — карта события
<code>/endevent Событие</code> — убрать из паков
<code>/events</code>
<code>/photo Роналду</code> — подписью к фото, ответом на фото или командой, а фото следом
<code>/delcard Имя</code> или <code>Имя | Событие</code> — убрать из паков
<code>/setprice gold 4000 100</code> — монеты и звёзды
<code>/give ID сумма</code>
<code>/givecard ID Имя</code>
<code>/ban ID</code> · <code>/unban ID</code>
<code>/msg ID текст</code>
<code>/broadcast текст</code>
<code>/setseason дни</code>
<code>/squadsize 5</code> или <code>11</code>
<code>/payments</code> · <code>/refund номер</code></blockquote>"""
waiting_photo = {}  # uid -> id карты
waiting_price = {}  # uid -> id предмета

def admin_panel(uid, msg=None):
    kb = [[btn("📊 Статистика", "a:stats", "primary"), btn("🃏 Карты", "a:cards:0", "primary")],
          [btn("📖 Команды", "a:help", "success")],
          [btn("🔁 Сбросить сезон", "a:reset", "danger")]]
    show(uid, title("🛠 АДМИН-ПАНЕЛЬ"), kb, msg=msg)

def admin_cb(uid, parts, msg):
    back = [[btn("⬅️ Админ", "a:menu")]]
    what = parts[1]
    if what == "menu":
        admin_panel(uid, msg)
    elif what == "help":
        show(uid, ADMIN_HELP, back, msg=msg)
    elif what == "stats":
        n = lambda s: q1(s)[0] or 0
        show(uid, title("📊 СТАТИСТИКА") + f"Игроков: {n('SELECT COUNT(*) FROM users')}\n"
             f"Карт на руках: {n('SELECT COUNT(*) FROM items')}\nЛотов: {n('SELECT COUNT(*) FROM market')}\n"
             f"Монет в игре: {n('SELECT SUM(coins) FROM users')}\n"
             f"Получено ⭐: {n('SELECT SUM(stars) FROM payments WHERE refunded=0')}", back, msg=msg)
    elif what == "cards":
        page = int(parts[2])
        rows = q("SELECT * FROM cards WHERE active=1 ORDER BY rating DESC")
        lines = [f"{label(c)} {c['pos']} {'🖼' if c['photo'] else '▫️'}" for c in rows[page * 20:(page + 1) * 20]]
        nav = [btn(t, f"a:cards:{p}", "primary") for t, p in (("◀️", page - 1), ("▶️", page + 1))
               if 0 <= p and p * 20 < len(rows)]
        show(uid, title(f"🃏 КАРТЫ ({len(rows)})") + esc("\n".join(lines)), ([nav] if nav else []) + back, msg=msg)
    elif what == "reset":
        show(uid, "⚠️ <b>Удалить все карты, монеты и очки и начать новый сезон?</b>",
             [[btn("Да, сбросить", f"a:doreset:{get('season_no')}", "danger")]] + back, msg=msg)
    elif what == "doreset" and parts[2] == get("season_no"):
        new_season()
        show(uid, "✅ Новый сезон начат", back, msg=msg)

def set_photo(uid, cid, file_id):
    with db:
        x("UPDATE cards SET photo=? WHERE id=?", file_id, cid)
    c = q1("SELECT * FROM cards WHERE id=?", cid)
    show(uid, "✅ Фото сохранено\n\n" + card_text(c), photo=file_id)

def admin_cmd(m, cmd, arg):
    uid = m["from"]["id"]
    say = lambda t: api("sendMessage", chat_id=uid, text=t)
    a = arg.split()
    try:
        if cmd == "/admin":
            admin_panel(uid)
        elif cmd == "/addcard":
            name, rar, rating, pos = [s.strip() for s in arg.split("|")]
            rar, pos, rating = rar.lower(), pos.upper(), int(rating)
            if not (0 < len(name) <= 30 and rar in RARITY and rar != "event" and pos in POS):
                raise ValueError
            if not 1 <= rating <= MAX_BASE:
                return say(f"Обычная карта: рейтинг 1–{MAX_BASE}. Выше — /addevent")
            with db:
                add_card(name, rar, rating, pos)
            say(f"✅ Карта «{name}» сохранена. Добавь фото: /photo {name}")
        elif cmd == "/addevent":
            name, event, rating = [s.strip() for s in arg.split("|")]
            rating, base = int(rating), card_by_name(name)
            if not base:
                return say("Сначала создай обычную карту: /addcard")
            if not (0 < len(event) <= 20 and base["rating"] < rating <= 99):
                return say(f"Событие до 20 символов, рейтинг {base['rating'] + 1}–99")
            with db:
                add_card(base["name"], "event", rating, base["pos"], event)
            say(f"🔥 Добавлено. Фото: /photo {base['name']} | {event}")
        elif cmd == "/rating":
            done, bad = 0, []
            for line in filter(None, map(str.strip, arg.splitlines())):
                name, _, value = line.rpartition(" ")
                c = card_by_name(name)
                top = 99 if c and c["event"] else MAX_BASE
                if c and value.isdecimal() and 1 <= int(value) <= top:
                    with db:
                        x("UPDATE cards SET rating=? WHERE id=?", int(value), c["id"])
                    done += 1
                else:
                    bad.append(line)
            say(f"✅ Обновлено: {done}" + ("\n❌ " + "\n❌ ".join(bad[:20]) if bad else ""))
        elif cmd == "/endevent":
            ids = [r["id"] for r in q("SELECT id, event FROM cards WHERE active=1 AND event!=''")
                   if r["event"].casefold() == arg.casefold()]
            with db:
                for cid in ids:
                    x("UPDATE cards SET active=0 WHERE id=?", cid)
            say(f"✅ Убрано карт: {len(ids)}")
        elif cmd == "/events":
            say("\n".join(active_events()) or "Активных событий нет")
        elif cmd == "/photo":
            c = card_by_name(arg)
            if not c:
                return say("Карта не найдена. Сначала /addcard")
            src = m if m.get("photo") else m.get("reply_to_message", {})
            if src.get("photo"):
                set_photo(uid, c["id"], src["photo"][-1]["file_id"])
            else:
                waiting_photo[uid] = c["id"]
                say(f"Пришли фото для «{c['name']}»")
        elif cmd == "/delcard":
            c = card_by_name(arg)
            if c:
                with db:
                    x("UPDATE cards SET active=0 WHERE id=?", c["id"])
            say("✅ Убрана из паков" if c else "Карта не найдена")
        elif cmd == "/setprice":
            code, coins, stars = a[0], int(a[1]), int(a[2])
            if code not in PACKS or coins < 1 or not 1 <= stars <= 10000:
                raise ValueError
            with db:
                put(f"coins_{code}", coins)
                put(f"stars_{code}", stars)
            say("✅ Цены обновлены")
        elif cmd == "/give":
            with db:
                n = x("UPDATE users SET coins=MAX(0,coins+?) WHERE id=?", int(a[1]), int(a[0])).rowcount
            say("✅ Готово" if n else "Игрок не найден")
        elif cmd == "/givecard":
            who, name = arg.split(maxsplit=1)
            c = card_by_name(name)
            if not c or not q1("SELECT 1 FROM users WHERE id=?", int(who)):
                return say("Игрок или карта не найдены")
            with db:
                x("INSERT INTO items(uid,card) VALUES(?,?)", int(who), c["id"])
            say("✅ Выдано")
        elif cmd in ("/ban", "/unban"):
            with db:
                x("UPDATE users SET banned=? WHERE id=?", int(cmd == "/ban"), int(a[0]))
                if cmd == "/ban":
                    x("DELETE FROM market WHERE seller=?", int(a[0]))
            say("✅ Готово")
        elif cmd == "/msg":
            who, text = arg.split(maxsplit=1)
            say("✅ Отправлено" if api("sendMessage", chat_id=int(who), text="💬 Админ: " + text) else "Не доставлено")
        elif cmd == "/broadcast":
            if not arg:
                raise ValueError
            broadcast(esc(arg))
            say("📢 Рассылка запущена")
        elif cmd == "/setseason":
            days = int(a[0])
            if not 1 <= days <= 365:
                raise ValueError
            with db:
                put("season_end", int(time.time()) + days * 86400)
            say(f"✅ Сброс через {days} дн.")
        elif cmd == "/squadsize":
            size = int(a[0])
            if size not in FORMATIONS:
                raise ValueError
            with db:
                put("squad_size", size)
                x("DELETE FROM squad")
            say(f"✅ Состав: {size}. Составы игроков очищены")
        elif cmd == "/payments":
            rows = q("SELECT * FROM payments ORDER BY n DESC LIMIT 15")
            say("\n".join(f"№{p['n']} · {p['uid']} · {p['stars']}⭐ · {p['payload']}" +
                          (" · возврат" if p["refunded"] else "") for p in rows) or "Платежей нет")
        elif cmd == "/refund":
            p = q1("SELECT * FROM payments WHERE n=? AND refunded=0", int(a[0]))
            if p and api("refundStarPayment", user_id=p["uid"], telegram_payment_charge_id=p["charge"]):
                revoke(p["charge"])
                say("✅ Звёзды возвращены, товар снят")
            else:
                say("Возврат не выполнен")
        else:
            return False
    except (ValueError, IndexError):
        say("Неверный формат. Команды: /admin → 📖")
    return True

# ───────────────────────── ОБРАБОТЧИКИ ───────────────────────
TERMS = ("📜 <b>Правила</b>\nМонеты и карты — игровые предметы без денежной стоимости. Обменять или вывести их "
         "в звёзды или деньги нельзя. В конце сезона всё сбрасывается, включая купленное за звёзды. "
         "Содержимое паков случайно, шансы указаны в магазине. Поддержка по оплате: /paysupport текст")

def on_message(m):
    if m["chat"]["type"] != "private":
        return
    u = register(m["from"])
    uid = u["id"]
    if "successful_payment" in m:
        return paid(u, m["successful_payment"])
    if "refunded_payment" in m:
        return revoke(m["refunded_payment"]["telegram_payment_charge_id"])
    text = (m.get("text") or m.get("caption") or "").strip()
    head = text.split(maxsplit=1)
    cmd = head[0].split("@")[0].lower() if head else ""
    arg = head[1].strip() if len(head) > 1 else ""
    if u["banned"] and cmd not in ("/paysupport", "/terms"):
        return
    if cmd.startswith("/"):
        waiting_price.pop(uid, None)
        waiting_photo.pop(uid, None)
    if uid == OWNER_ID:
        if m.get("photo") and uid in waiting_photo:
            return set_photo(uid, waiting_photo.pop(uid), m["photo"][-1]["file_id"])
        if cmd.startswith("/") and admin_cmd(m, cmd, arg) is not False:
            return
    if text in NAV or (text == "🛠 Админ" and uid == OWNER_ID):
        waiting_price.pop(uid, None)
        waiting_photo.pop(uid, None)
        where = NAV.get(text, "admin")
        if where == "hour": hour_card(u)
        elif where == "shop": shop(u, None)
        elif where == "inv": inventory(u, 0, None)
        elif where == "match": play(u, None)
        elif where == "squad": squad_view(u, None)
        elif where == "mkt": market(u, 0, None)
        elif where == "menu": menu(u)
        else: admin_panel(uid)
        return
    if uid in waiting_price:
        if not text.isdecimal():
            return api("sendMessage", chat_id=uid, text="Напиши цену числом или /start для отмены")
        return show(uid, list_item(uid, waiting_price.pop(uid), int(text)), [BACK])
    if cmd == "/card":
        hour_card(u)
    elif cmd == "/terms":
        show(uid, TERMS, [BACK])
    elif cmd == "/paysupport":
        if arg:
            api("sendMessage", chat_id=OWNER_ID, text=f"🆘 Оплата, игрок {uid}: {arg[:1000]}\nОтвет: /msg {uid} текст")
            show(uid, "✅ Обращение отправлено администратору")
        else:
            show(uid, "Опиши проблему так: <code>/paysupport текст</code>")
    else:
        if cmd == "/start":
            api("sendMessage", chat_id=uid, text="👋 Меню внизу",
                reply_markup=bottom_keyboard(uid))
        menu(u)

def on_callback(cq):
    msg = cq.get("message")
    u = register(cq["from"])
    uid, parts = u["id"], cq["data"].split(":")
    act, toast = parts[0], None
    if not msg or msg["chat"]["type"] != "private" or u["banned"]:
        return api("answerCallbackQuery", callback_query_id=cq["id"])
    waiting_price.pop(uid, None)
    num = int(parts[1]) if len(parts) > 1 and parts[1].isdecimal() else 0
    if act == "menu": menu(u, msg)
    elif act == "shop": shop(u, msg)
    elif act == "hour": hour_card(u, msg)
    elif act == "remind":
        with db:
            x("UPDATE users SET remind=1-remind WHERE id=?", uid)
        u = register(cq["from"])
        toast = "🔔 Напомню" if u["remind"] else "🔕 Выключено"
        if u["hourly"] + HOUR > time.time():
            hour_card(u, msg)
    elif act == "buy" and parts[1] in PACKS:
        cost, ids = pack(parts[1])[1], []
        if u["coins"] >= cost:
            with db:
                ids = open_pack(uid, parts[1])
                if ids:
                    x("UPDATE users SET coins=coins-? WHERE id=?", cost, uid)
        if ids:
            reveal(uid, ids, 0, msg)
        else:
            toast = "Не хватает монет" if u["coins"] < cost else "Паки пока пусты"
    elif act == "star" and parts[1] in PACKS: invoice(uid, "pack", parts[1])
    elif act == "coins":
        kb = [[btn(f"{c} 🪙 за {s} ⭐", f"sc:{c}", "success")] for c, s in COIN_SHOP.items()]
        show(uid, title("⭐ МОНЕТЫ") + "<i>Без обмена обратно. Сгорают в конце сезона</i>\n\n/terms",
             kb + [BACK], msg=msg)
    elif act == "sc": invoice(uid, "coins", num)
    elif act in ("rs", "rk"):
        ids, idx = [int(i) for i in parts[1].split("-")], int(parts[2])
        if act == "rs" and idx < len(ids):
            toast = sell(uid, ids[idx])
        reveal(uid, ids, idx + 1 if act == "rk" and idx < len(ids) else idx, msg)
    elif act == "inv": inventory(u, num, msg)
    elif act == "card": view_item(u, num, msg)
    elif act == "sell":
        toast = sell(uid, num)
        inventory(register(cq["from"]), 0, msg)
    elif act == "list":
        toast = list_item(uid, num, int(parts[2]))
        view_item(u, num, msg)
    elif act == "price":
        waiting_price[uid] = num
        show(uid, "✏️ Напиши цену лота числом:", [BACK], msg=msg)
    elif act == "unlist":
        with db:
            x("DELETE FROM market WHERE item=? AND seller=?", num, uid)
        view_item(u, num, msg)
    elif act == "mkt": market(u, num, msg)
    elif act == "lot": view_lot(u, num, msg)
    elif act == "take":
        toast = buy_lot(u, num, int(parts[2]))
        market(register(cq["from"]), 0, msg)
    elif act == "squad": squad_view(u, msg)
    elif act == "slot" and num < len(formation()):
        page = int(parts[2]) if len(parts) > 2 else 0
        rows = candidates(uid, num)
        kb = [[btn(label(c), f"put:{num}:{c['item']}", "success")] for c in rows[page * PAGE:(page + 1) * PAGE]]
        text = title(f"➕ {POS[formation()[num]].upper()}") + ("Выбери игрока:" if rows else "Нет свободных карт этой позиции.")
        show(uid, text, kb + pager(f"slot:{num}", page, len(rows)) + [[btn("⬅️ Состав", "squad")]], msg=msg)
    elif act == "put":
        toast = set_slot(uid, num, int(parts[2]))
        squad_view(u, msg)
    elif act == "auto":
        auto_squad(uid)
        squad_view(u, msg)
    elif act == "clear":
        with db:
            x("DELETE FROM squad WHERE uid=?", uid)
        squad_view(u, msg)
    elif act == "match": play(u, msg)
    elif act == "autoplay":
        auto_squad(uid)
        if len(squad_of(uid)) < len(formation()):
            toast = "Не хватает карт по позициям — открой ещё паки"
            squad_view(u, msg)
        else:
            play(u, msg)
    elif act == "help": show(uid, HELP, [BACK], msg=msg)
    elif act == "craft": craft_menu(u, msg)
    elif act == "cf" and parts[1] in CRAFT: toast = craft_preview(u, parts[1], msg)
    elif act == "cd": toast = craft(uid, parts[1], [int(i) for i in parts[2].split("-")], msg)
    elif act == "top":
        show(uid, title("🏆 ТОП СЕЗОНА") + top_text(), [BACK], msg=msg)
    elif act == "daily":
        left = u["daily"] + 86400 - int(time.time())
        if left > 0:
            toast = f"Следующий бонус через {left // 3600} ч {left % 3600 // 60} мин"
        else:
            with db:
                x("UPDATE users SET coins=coins+?, daily=? WHERE id=?", DAILY_BONUS, int(time.time()), uid)
            toast = f"🎉 +{DAILY_BONUS} монет!"
            menu(register(cq["from"]), msg)
    elif act == "a" and uid == OWNER_ID: admin_cb(uid, parts, msg)
    api("answerCallbackQuery", callback_query_id=cq["id"], text=toast)

def handle(up):
    if "message" in up: on_message(up["message"])
    elif "callback_query" in up: on_callback(up["callback_query"])
    elif "pre_checkout_query" in up: precheckout(up["pre_checkout_query"])

def main():
    init_db()
    me = api("getMe")
    if not me:
        raise SystemExit("Не удалось подключиться: проверь интернет и токен")
    api("deleteWebhook")
    api("setMyCommands", commands=[{"command": "start", "description": "Меню"}, {"command": "card", "description": "Карта раз в час"},
        {"command": "terms", "description": "Правила"}, {"command": "paysupport", "description": "Помощь с оплатой"}])
    print("Бот запущен: @" + me["username"])
    offset = None
    while True:
        try:
            if time.time() >= int(get("season_end")):
                new_season()
            remind_ready()
            ups = api("getUpdates", _timeout=40, offset=offset, timeout=30,
                      allowed_updates=["message", "callback_query", "pre_checkout_query"])
            if ups is None:
                time.sleep(3)
                continue
            for up in ups:
                try:
                    handle(up)
                except Exception:
                    traceback.print_exc()
                    if "successful_payment" in up.get("message", {}):
                        raise  # платёж не теряем: Telegram пришлёт обновление снова
                offset = up["update_id"] + 1
        except KeyboardInterrupt:
            break
        except Exception:
            traceback.print_exc()
            time.sleep(3)

if __name__ == "__main__":
    main()
