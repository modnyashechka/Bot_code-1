import time
import re
import pytz
from datetime import datetime

# --- DATABASES & MEMORY ---
users_db = {}
promo_codes_db = {} 
bot_state = {
    "maintenance": False, 
    "affected_users": set(),
    "bot_username": ""
}
global_top_wins_today = []

# --- CALCULATION HELPERS ---
def is_happy_hour():
    """Checks if it's currently Aussie Happy Hour, mate!"""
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
    today_str = datetime.now().strftime('%Y-%m-%d')
    default_user = {
        "balance": 500,   
        "xp": 0,
        "first_game": False,
        "daily_games": 0,
        "win_streak": 0,
        "weekly_losses": 0,
        "weekly_days": set(),
        "inactivity_reminded": False,
        "last_daily": 0,   
        "last_active": time.time(),
        "claimed_sub_bonus": False,
        "pending_game": None,
        "whiskey_buff": 0,
        "state": "normal",
        "reply_to": None,
        "temp_promo_amt": 0,
        "total_games": 0,
        "total_won_chips": 0,
        "login_streak": 1,
        "last_login_date": today_str,
        "referrals": 0,
        "referrer_id": None,
        "referral_pending": False,
        "last_story_claim": 0,
        "story_link_gen_time": None,
        "is_banned": False,
        "claimed_streaks": [],
        "username": username,
        "full_name": full_name
    }
    
    if user_id not in users_db:
        users_db[user_id] = default_user
    else:
        users_db[user_id]["inactivity_reminded"] = False
        users_db[user_id]["last_active"] = time.time()
        for key, val in default_user.items():
            if key not in users_db[user_id]:
                users_db[user_id][key] = val
        if username: users_db[user_id]["username"] = username
        if full_name: users_db[user_id]["full_name"] = full_name
        
    return users_db[user_id]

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