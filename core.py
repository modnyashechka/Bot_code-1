import time
import re
import pytz
import sqlite3
import json
from datetime import datetime

# --- ИНИЦИАЛИЗАЦИЯ SQLITE БАЗЫ ДАННЫХ ---
DB_FILE = "tracker_bot.db"

def init_db():
    """Создает таблицы в файле базы данных, если их еще нет"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # Таблица пользователей (храним баланс, XP и сложные структуры в JSON-строке)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            balance INTEGER DEFAULT 500,
            xp INTEGER DEFAULT 0,
            daily_games INTEGER DEFAULT 0,
            win_streak INTEGER DEFAULT 0,
            weekly_losses INTEGER DEFAULT 0,
            total_games INTEGER DEFAULT 0,
            total_won_chips INTEGER DEFAULT 0,
            login_streak INTEGER DEFAULT 1,
            last_login_date TEXT,
            referrals INTEGER DEFAULT 0,
            referrer_id INTEGER,
            last_story_claim REAL DEFAULT 0,
            last_active REAL,
            is_banned INTEGER DEFAULT 0,
            meta_data TEXT
        )
    """)
    
    # Таблица активных промокодов
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS promo_codes (
            code TEXT PRIMARY KEY,
            amount INTEGER,
            uses INTEGER,
            claimed_by TEXT
        )
    """)
    conn.commit()
    conn.close()

# Запускаем создание таблиц при загрузке модуля core
init_db()

# --- КЛАССЫ-ЭМУЛЯТОРЫ ДЛЯ СОХРАНЕНИЯ СОВМЕСТИМОСТИ ---
# Чтобы не переписывать handlers.py и main.py, мы создаем "умные" объекты,
# которые снаружи ведут себя как обычные словари, но внутри сразу пишут в SQL.

class SQLiteUsersBridge:
    def __contains__(self, user_id):
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM users WHERE user_id = ?", (int(user_id),))
        res = cursor.fetchone()
        conn.close()
        return res is not None

    def __getitem__(self, user_id):
        return get_user(int(user_id))

    def items(self):
        """Для совместимости с фоновыми задачами в main.py"""
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("SELECT user_id FROM users")
        ids = [row[0] for row in cursor.fetchall()]
        conn.close()
        return [(uid, get_user(uid)) for uid in ids]

class SQLitePromoBridge:
    def get(self, code):
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("SELECT amount, uses, claimed_by FROM promo_codes WHERE code = ?", (code.strip(),))
        row = cursor.fetchone()
        conn.close()
        if not row: return None
        return {
            "amount": row[0],
            "uses": row[1],
            "claimed_by": set(json.loads(row[2]))
        }

    def __setitem__(self, code, data):
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        claimed_json = json.dumps(list(data["claimed_by"]))
        cursor.execute("""
            INSERT OR REPLACE INTO promo_codes (code, amount, uses, claimed_by)
            VALUES (?, ?, ?, ?)
        """, (code.strip(), data["amount"], data["uses"], claimed_json))
        conn.commit()
        conn.close()

    def __delitem__(self, code):
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM promo_codes WHERE code = ?", (code.strip(),))
        conn.commit()
        conn.close()

    def __bool__(self):
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM promo_codes LIMIT 1")
        res = cursor.fetchone()
        conn.close()
        return res is not None

    def items(self):
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("SELECT code, amount, uses, claimed_by FROM promo_codes")
        rows = cursor.fetchall()
        conn.close()
        return [(r[0], {"amount": r[1], "uses": r[2], "claimed_by": set(json.loads(r[3]))}) for r in rows]

# Подменяем старые словари на наши новые SQL-мосты
users_db = SQLiteUsersBridge()
promo_codes_db = SQLitePromoBridge()

bot_state = {
    "maintenance": False, 
    "affected_users": set(),
    "bot_username": ""
}
global_top_wins_today = []

# --- SQL ДИНАМИЧЕСКИЙ ОБЪЕКТ ПОЛЬЗОВАТЕЛЯ ---
class SQLUserSession(dict):
    """Объект-контейнер. Когда handlers.py меняет u['balance'] += 100,
    этот класс автоматически делает SQL UPDATE в базу данных."""
    def __init__(self, user_id, data):
        super().__init__(data)
        self.user_id = user_id

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        # Если изменилось обычное поле, обновляем его в SQL
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        
        if key in ["balance", "xp", "daily_games", "win_streak", "weekly_losses", 
                   "total_games", "total_won_chips", "login_streak", "last_login_date", 
                   "referrals", "referrer_id", "last_story_claim", "last_active"]:
            cursor.execute(f"UPDATE users SET {key} = ? WHERE user_id = ?", (value, self.user_id))
        elif key == "is_banned":
            cursor.execute("UPDATE users SET is_banned = ? WHERE user_id = ?", (1 if value else 0, self.user_id))
        else:
            # Сложные поля (inventory, weekly_days, claimed_streaks) пакуем в мета-дату через JSON
            cursor.execute("SELECT meta_data FROM users WHERE user_id = ?", (self.user_id,))
            row = cursor.fetchone()
            meta = json.loads(row[0]) if (row and row[0]) else {}
            
            if isinstance(value, set): value = list(value) # Сеты преобразуем в списки для JSON
            meta[key] = value
            cursor.execute("UPDATE users SET meta_data = ? WHERE user_id = ?", (json.dumps(meta), self.user_id))
            
        conn.commit()
        conn.close()

# --- CALCULATION HELPERS ---
def is_happy_hour():
    try:
        tz = pytz.timezone('Australia/Sydney')
        now = datetime.now(tz)
        d, h = now.weekday(), now.hour 
        if d == 4 and (h >= 21 or h < 1): return True
        elif d in [5, 6] and (h >= 21 or h < 3): return True
        elif d == 0 and (h >= 22 or h < 3): return True 
        elif d in [1, 2, 3] and (h >= 22 or h < 1): return True
        return False
    except Exception: return False

def get_tier(bet):
    if bet < 250: return 1
    elif bet < 500: return 2
    else: return 3

def get_50_50_mult(tier, user):
    base_mult = {1: 1.8, 2: 1.9, 3: 1.95}[tier]
    if user["whiskey_buff"] > 0: base_mult += 0.2  
    if is_happy_hour(): base_mult += 0.15 
    return base_mult

def get_xp_tier(xp):
    if xp < 1000: return "⚙️ Iron"
    elif xp < 5000: return "🥉 Bronze"
    elif xp < 15000: return "🥈 Silver"
    elif xp < 50000: return "🥇 Gold"
    elif xp < 100000: return "💎 Diamond"
    else: return "👑 Legend"

def get_user(user_id, username=None, full_name=None):
    user_id = int(user_id)
    today_str = datetime.now().strftime('%Y-%m-%d')
    
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT username, full_name, balance, xp, daily_games, win_streak, weekly_losses,
               total_games, total_won_chips, login_streak, last_login_date, referrals,
               referrer_id, last_story_claim, last_active, is_banned, meta_data 
        FROM users WHERE user_id = ?
    """, (user_id,))
    row = cursor.fetchone()
    
    if not row:
        # Регистрация нового игрока в базу данных SQL
        meta_init = json.dumps({"weekly_days": [], "claimed_streaks": [], "inventory": [], "first_game": False, "pending_game": None, "whiskey_buff": 0, "state": "normal", "reply_to": None, "temp_promo_amt": 0, "story_link_gen_time": None, "referral_pending": False})
        cursor.execute("""
            INSERT INTO users (user_id, username, full_name, balance, xp, daily_games, win_streak, weekly_losses, total_games, total_won_chips, login_streak, last_login_date, referrals, referrer_id, last_story_claim, last_active, is_banned, meta_data)
            VALUES (?, ?, ?, 500, 0, 0, 0, 0, 0, 0, 1, ?, 0, NULL, 0, ?, 0, ?)
        """, (user_id, username, full_name, today_str, time.time(), meta_init))
        conn.commit()
        
        # Перечитываем только что созданного юзера
        cursor.execute("""
            SELECT username, full_name, balance, xp, daily_games, win_streak, weekly_losses,
                   total_games, total_won_chips, login_streak, last_login_date, referrals,
                   referrer_id, last_story_claim, last_active, is_banned, meta_data 
            FROM users WHERE user_id = ?
        """, (user_id,))
        row = cursor.fetchone()

    conn.close()
    
    # Парсим плоские поля из базы данных
    meta = json.loads(row[16]) if row[16] else {}
    user_dict = {
        "username": row[0], "full_name": row[1], "balance": row[2], "xp": row[3],
        "daily_games": row[4], "win_streak": row[5], "weekly_losses": row[6],
        "total_games": row[7], "total_won_chips": row[8], "login_streak": row[9],
        "last_login_date": row[10], "referrals": row[11], "referrer_id": row[12],
        "last_story_claim": row[13], "last_active": time.time(), "is_banned": bool(row[15]),
        "weekly_days": set(meta.get("weekly_days", [])),
        "claimed_streaks": meta.get("claimed_streaks", []),
        "inventory": meta.get("inventory", []),
        "first_game": meta.get("first_game", False),
        "pending_game": meta.get("pending_game", None),
        "whiskey_buff": meta.get("whiskey_buff", 0),
        "state": meta.get("state", "normal"),
        "reply_to": meta.get("reply_to", None),
        "temp_promo_amt": meta.get("temp_promo_amt", 0),
        "story_link_gen_time": meta.get("story_link_gen_time", None),
        "referral_pending": meta.get("referral_pending", False)
    }
    
    # Обновляем юзернеймы, если они изменились в TG
    if username and username != row[0]: user_dict["username"] = username
    if full_name and full_name != row[1]: user_dict["full_name"] = full_name
        
    return SQLUserSession(user_id, user_dict)

async def ai_spam_filter(text: str) -> bool:
    if not text: return False
    text = text.lower()
    if len(text) < 10: return False
    if "http" in text or "t.me" in text or "www." in text: return False
    if re.search(r'(.)\1{4,}', text): return False
    spam_words = ["crypto", "invest", "buy", "купить", "крипта", "заработок", "scam", "free money", "guaranteed", "100x"]
    if any(word in text for word in spam_words): return False
    return True

def handle_whiskey_buff(user):
    if user["whiskey_buff"] > 0:
        user["whiskey_buff"] -= 1
        if user["whiskey_buff"] > 0: return f"\n🥃 <i>Whiskey Boost Active! ({user['whiskey_buff']} spins left)</i>"
        else: return f"\n🥃 <i>Whiskey wore off. Head's clear now, mate.</i>"
    return ""

def render_bj_table(pscore, dscore, bet):
    dp = str(dscore)
    pp = str(pscore)
    return (
        f"🃏 <b>BLACKJACK (21)</b>\n━━━━━━━━━━━━━━\n💵 <b>Stake:</b> {bet}\n\n<pre>\n DEALER: {dscore}\n ┌───────┐ \n │{dp.ljust(3)}    │ \n │   ♠   │ \n │    {dp.rjust(3)}│ \n └───────┘ \n\n YOU: {pscore}\n ┌───────┐ \n │{pp.ljust(3)}    │ \n │   ♦   │ \n │    {pp.rjust(3)}│ \n └───────┘ \n</pre>"
    )

def render_hilo_table(num, next_num=None):
    n1 = str(num)
    n2 = "??" if next_num is None else str(next_num)
    return (
        f"<pre>\n CURRENT    NEXT\n ┌───────┐  ┌───────┐\n │{n1.ljust(3)}    │  │{n2.ljust(3)}    │\n │   ♣   │  │   ?   │\n │    {n1.rjust(3)}│  │    {n2.rjust(3)}│\n └───────┘  └───────┘\n</pre>"
    )