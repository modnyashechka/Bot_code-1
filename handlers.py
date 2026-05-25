import asyncio
import random
import time
import string
import qrcode
from datetime import datetime
from io import BytesIO
from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, InlineKeyboardButton

from config import bot, ADMIN_IDS, VIP_LINK, REAL_CASH_LINK, SECRET_GOLD_CHANNEL, WIN_AD, GAME_NAMES, CHANNEL_ID
from core import users_db, promo_codes_db, bot_state, global_top_wins_today, is_happy_hour, get_tier, get_50_50_mult, get_xp_tier, get_user, ai_spam_filter, handle_whiskey_buff, render_bj_table, render_hilo_table
from keyboards import get_main_menu, bonuses_menu, profile_menu, support_menu, games_menu, bet_kb, get_roulette_kb, get_chests_kb, get_coin_kb, get_hilo_kb, get_rps_kb, get_dice_kb, get_share_markup

router = Router()

# ==========================================
# ACTION HELPERS (SENDING MESSAGES)
# ==========================================
async def add_xp(user_id, amount):
    user = users_db.get(user_id)
    if not user: return
    old_tier = get_xp_tier(user["xp"])
    user["xp"] += amount
    new_tier = get_xp_tier(user["xp"])
    tiers = ["⚙️ Iron", "🥉 Bronze", "🥈 Silver", "🥇 Gold", "💎 Diamond", "👑 Legend"]
    try:
        old_idx = tiers.index(old_tier)
        new_idx = tiers.index(new_tier)
    except:
        old_idx, new_idx = 0, 0
        
    if old_idx < new_idx:
        msg = f"🆙 <b>RANK UP, MATE!</b>\n━━━━━━━━━━━━━━\nBloody oath, you just hit <b>{new_tier}</b>!"
        if old_idx < 3 and new_idx >= 3:
            msg += f"\n\n🏆 <b>GOLD PERK UNLOCKED!</b>\nFair dinkum! You've gained access to the secret VIP vault for exclusive promo codes: {SECRET_GOLD_CHANNEL}"
        try: await bot.send_message(user_id, msg, parse_mode="HTML")
        except: pass

async def update_streak(user_id, message: types.Message):
    user = get_user(user_id, message.from_user.username, message.from_user.full_name)
    now = datetime.now()
    today_str = now.strftime('%Y-%m-%d')
    last_str = user.get("last_login_date")
    
    if last_str != today_str:
        last_date = datetime.strptime(last_str, '%Y-%m-%d')
        diff = (now.date() - last_date.date()).days
        
        if diff == 1: 
            user["login_streak"] += 1
        elif diff > 1:
            user["login_streak"] = 1
            user["claimed_streaks"] = []
            
        user["last_login_date"] = today_str
        streak = user["login_streak"]
        claimed = user["claimed_streaks"]
        rewards = {5: 5000, 10: 10000, 15: 15000, 20: 20000, 30: 30000}
        
        if streak in rewards and streak not in claimed:
            amt = rewards[streak]
            claimed.append(streak)
            code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
            promo_codes_db[code] = {"amount": amt, "uses": 1, "claimed_by": set()}
            tier = get_xp_tier(user["xp"])
            try:
                await message.answer(f"🔥 <b>STREAK MILESTONE!</b> 🔥\n━━━━━━━━━━━━━━\n<i>Bloody legend! You've logged in <b>{streak} days</b> in a row.</i>\n\nHere is your personal Promo Code for the <b>{tier}</b> tier reward:\n<code>{code}</code>\n\nChuck it in '🎟 Promo Code' in the Bonuses menu to snag your <b>{amt} chips</b>!", parse_mode="HTML") 
            except: pass

async def check_subscription(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ['member', 'administrator', 'creator']
    except Exception: return False

async def handle_no_money(event, user):
    if not user.get("claimed_sub_bonus", False):
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📢 Subscribe to VIP", url=VIP_LINK)],
            [InlineKeyboardButton(text="🎁 Claim 2000 Chips", callback_data="check_sub_bonus")]
        ])
        text = "⚠️ <b>STASH IS EMPTY</b> ⚠️\n━━━━━━━━━━━━━━\n<i>Subscribe to our VIP channel to cop a massive <b>2000 CHIPS</b> refill, mate!</i>"
        if isinstance(event, types.Message): await event.answer(text, reply_markup=kb, parse_mode="HTML")
        else: 
            await event.message.answer(text, reply_markup=kb, parse_mode="HTML")
            await event.answer()
    else:
        text = "⚠️ <b>DEAD BROKE</b> ⚠️\n━━━━━━━━━━━━━━\n<i>Not enough chips, mate!</i> Spin the Daily Wheel or smash <b>PLAY FOR REAL CASH</b>."
        if isinstance(event, types.Message): await event.answer(text, parse_mode="HTML")
        else: await event.answer("Not enough chips, mate!", show_alert=True)

async def process_win_stats(user_id, user, win_amt):
    user["total_won_chips"] += win_amt
    user["win_streak"] += 1
    user["weekly_days"].add(datetime.now().weekday())
    user["inactivity_reminded"] = False
    
    global global_top_wins_today
    global_top_wins_today.append({"id": user_id, "name": user['full_name'], "win": win_amt})
    global_top_wins_today = sorted(global_top_wins_today, key=lambda x: x["win"], reverse=True)[:10]
    
    streak_xp = 0
    if user["win_streak"] == 3: streak_xp = 100
    elif user["win_streak"] == 5: streak_xp = 300
    elif user["win_streak"] == 10: streak_xp = 1000
    
    if streak_xp > 0:
        await add_xp(user_id, streak_xp)
        try: await bot.send_message(user_id, f"🔥 <b>STREAK BONUS!</b> You hit {user['win_streak']} wins in a row! (+{streak_xp} XP)", parse_mode="HTML")
        except: pass

async def process_loss_stats(user, bet_amt):
    user["win_streak"] = 0
    user["weekly_losses"] += bet_amt
    user["weekly_days"].add(datetime.now().weekday())
    user["inactivity_reminded"] = False

async def handle_game_end_xp(user_id, user, bet):
    if not user["first_game"]:
        user["first_game"] = True
        guide = (
            "🎓 <b>THE XP & RANK RUNDOWN</b>\n━━━━━━━━━━━━━━\n"
            "<i>Good onya for having your first spin! Here's how you climb the ranks:</i>\n\n"
            "🎖 <b>Earn XP by:</b>\n"
            "• Playing games (High bets = More XP)\n"
            "• Posting daily stories (+500 XP)\n"
            "• Inviting mates (+1000 XP)\n"
            "• Hitting 50 games in a day (+2000 XP)\n"
            "• Hitting Win Streaks (3, 5, 10 wins)\n\n"
            "🏆 <b>Ranks:</b> Iron ⚙️ ➔ Bronze 🥉 ➔ Silver 🥈 ➔ Gold 🥇 ➔ Diamond 💎 ➔ Legend 👑\n"
            "<i>Hit GOLD to unlock a secret channel with exclusive promos!</i>"
        )
        try: await bot.send_message(user_id, guide, parse_mode="HTML")
        except: pass
    
    if user.get("referral_pending") and user.get("referrer_id"):
        ref_id = user["referrer_id"]
        if ref_id in users_db:
            r_user = users_db[ref_id]
            user["balance"] += 1000
            user["referral_pending"] = False
            user["referrer_id"] = None
            try: await bot.send_message(user_id, "🎉 <b>PROMISE KEPT!</b> You played your first game from an invite. <b>+1000 chips</b> added to your stash!", parse_mode="HTML")
            except: pass
            r_user["referrals"] += 1
            r_user["balance"] += 3000
            await add_xp(ref_id, 1000)
            try: await bot.send_message(ref_id, f"🫂 <b>MATE JOINED & PLAYED!</b>\nYour mate just finished a game! You scored <b>3000 chips</b> and <b>1000 XP</b>! (Total invites: {r_user['referrals']})", parse_mode="HTML")
            except: pass

    game_xp = 10 + (bet // 50)
    await add_xp(user_id, game_xp)
    user["daily_games"] += 1
    if user["daily_games"] == 50:
        await add_xp(user_id, 2000)
        try: await bot.send_message(user_id, f"🔥 <b>DAILY GRIND RECORD!</b> You played 50 games today! (+2000 XP)", parse_mode="HTML")
        except: pass

async def show_player_card(message, target_id, u):
    tier = get_xp_tier(u["xp"])
    status = "🚫 BANNED" if u.get("is_banned") else "✅ Active"
    safe_name = str(u.get('full_name', 'N/A')).replace("<", "").replace(">", "")
    safe_user = str(u.get('username', 'N/A')).replace("<", "").replace(">", "")
    
    text = (f"👤 <b>PLAYER INFO</b>\n━━━━━━━━━━━━━━\n"
            f"<b>Name:</b> {safe_name} (@{safe_user})\n"
            f"<b>ID:</b> <code>{target_id}</code>\n"
            f"<b>Status:</b> {status}\n"
            f"<b>Rank:</b> {tier} ({u['xp']} XP)\n"
            f"🏦 <b>Stash:</b> {u['balance']}\n"
            f"🎲 <b>Games Today:</b> {u['daily_games']} | Total: {u['total_games']}\n"
            f"🏆 <b>Won Chips:</b> {u['total_won_chips']}\n"
            f"🫂 <b>Referrals:</b> {u['referrals']}")
    
    ban_btn = "✅ Unblock Player" if u.get("is_banned") else "🚫 Block Player"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 Edit Chips", callback_data=f"editchips_{target_id}"),
         InlineKeyboardButton(text="🎖 Edit XP", callback_data=f"editxp_{target_id}")],
        [InlineKeyboardButton(text="💬 Send Comment", callback_data=f"adminmsg_{target_id}")],
        [InlineKeyboardButton(text=ban_btn, callback_data=f"toggleban_{target_id}")]
    ])
    await message.answer(text, reply_markup=kb, parse_mode="HTML")

# ==========================================
# 8. HANDLERS (MENUS & COMMANDS)
# ==========================================
@router.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    is_new = user_id not in users_db
    user = get_user(user_id, message.from_user.username, message.from_user.full_name)
    user["state"] = "normal"
    
    args = message.text.split()
    if len(args) > 1:
        try:
            ref_id = int(args[1])
            if ref_id != user_id and ref_id in users_db:
                days_inactive = (time.time() - user.get("last_active", time.time())) / 86400
                if is_new or days_inactive >= 5:
                    if not user.get("referral_pending"): 
                        user["referrer_id"] = ref_id
                        user["referral_pending"] = True
                        await message.answer("🎉 <b>BONZA!</b> You used a mate's invite link! <b>Play just ONE game</b> to instantly unlock 1000 chips for you, and a reward for your mate!", parse_mode="HTML")
        except ValueError: pass

    await update_streak(user_id, message)
    user["last_active"] = time.time()

    if is_new:
        welcome_text = (
            f"🌟 <b>WELCOME TO THE VIP LOUNGE!</b> 🌟\n━━━━━━━━━━━━━━\n"
            f"<i>G'day, {message.from_user.first_name}! Here is a quick guide:</i>\n\n"
            f"🕹 <b>PLAY GAMES:</b> Multiply your chips in various mini-games.\n"
            f"🎁 <b>BONUSES:</b> Score free chips daily, smash quests, and earn XP to rank up.\n"
            f"💱 <b>CASH OUT:</b> Swap your chips for real cash promo codes!\n"
            f"🔥 <b>REAL CASH:</b> Hit the VIP club for massive payouts.\n\n"
            f"🏦 <b>Your starting Stash:</b> {user['balance']} 🪙\n"
            f"👇 <i>Hit a button below to get cracking!</i>"
        )
    else:
        welcome_text = (
            f"🌟 <b>WELCOME BACK, MATE!</b> 🌟\n━━━━━━━━━━━━━━\n"
            f"<i>G'day, {message.from_user.first_name}!</i>\n\n"
            f"🏦 <b>Stash:</b> {user['balance']} 🪙\n\n"
            f"👇 <i>What's the game plan for today?</i>"
        )
    await message.answer(welcome_text, reply_markup=get_main_menu(user_id), parse_mode="HTML")

@router.message(F.text == "🛠 Admin Instructions")
async def cmd_admin_help(message: types.Message):
    get_user(message.from_user.id)["state"] = "normal"
    if message.from_user.id not in ADMIN_IDS: return
    text = (
        "🛠 <b>ADMIN PANEL INSTRUCTIONS</b>\n━━━━━━━━━━━━━━\n"
        "<b>1. 🔍 Player Search:</b>\nHit the search button and type the ID or @username. In the player card, you can edit chips, XP, send a DM, or ban them.\n\n"
        "<b>2. 🎟 Promo Codes:</b>\nGo to 'Promo Code' menu to generate codes for multiple users, or check active codes.\n\n"
        "<b>3. 🛑 Maintenance Mode:</b>\nType <code>/shutdown</code> — bot locks out normal players.\nType <code>/start_bot</code> — bot reopens and sends a 1500 chip apology to anyone who tried to play.\n\n"
        "<b>4. 🏆 Leaderboard:</b>\nType <code>/leaderboard</code> to get a copy-paste ready list of today's top players."
    )
    await message.answer(text, parse_mode="HTML")

@router.message(F.text == "🔍 Player Search")
async def admin_player_search(message: types.Message):
    if message.from_user.id not in ADMIN_IDS: return
    user = get_user(message.from_user.id)
    user["state"] = "admin_search"
    await message.answer("🔍 <b>PLAYER SEARCH</b>\nType the player's ID or @username, mate:", reply_markup=support_menu, parse_mode="HTML")

@router.message(Command("leaderboard"))
async def cmd_leaderboard(message: types.Message):
    if message.from_user.id not in ADMIN_IDS: return
    sorted_users = sorted(users_db.items(), key=lambda x: x[1].get("daily_games", 0), reverse=True)
    text = "🔥 <b>TODAY'S MOST ACTIVE LEGENDS</b> 🔥\n\n"
    found = False
    for i, (uid, u) in enumerate(sorted_users[:10]):
        if u.get("daily_games", 0) == 0: continue
        found = True
        name = u.get("username") or u.get("full_name") or "Unknown"
        tier = get_xp_tier(u.get("xp", 0)).split(" ")[1] 
        text += f"{i+1}. <b>{name}</b> ({tier}) - {u['daily_games']} games\n"
    if not found: text += "No games played today, mate."
    text += "\n<i>Copy this and drop it in the VIP channel!</i>"
    await message.answer(text, parse_mode="HTML")

@router.message(Command("shutdown"))
async def cmd_shutdown(message: types.Message):
    if message.from_user.id in ADMIN_IDS:
        bot_state["maintenance"] = True
        await message.answer("🛑 <b>MAINTENANCE MODE ON</b>\nBot locked. Players will get a polite Aussie apology.", parse_mode="HTML")

@router.message(Command("start_bot"))
async def cmd_start_bot(message: types.Message):
    if message.from_user.id in ADMIN_IDS:
        bot_state["maintenance"] = False
        count = 0
        for uid in list(bot_state["affected_users"]):
            try:
                code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
                promo_codes_db[code] = {"amount": 1500, "uses": 1, "claimed_by": set()}
                await bot.send_message(uid, f"✅ <b>WE'RE BACK ONLINE, MATE!</b>\n━━━━━━━━━━━━━━\nThanks for holding your horses! As an apology for the downtime, grab this promo code for <b>1500 chips</b>:\n<code>{code}</code>\n\nChuck it in '🎟 Promo Code' to claim it.", parse_mode="HTML")
                count += 1
            except Exception: pass
        bot_state["affected_users"].clear()
        await message.answer(f"✅ <b>MAINTENANCE MODE OFF</b>\nBot is fully operational. Apology sent to {count} players.", parse_mode="HTML")

@router.message(Command("multi_promo"))
async def admin_multi_promo(message: types.Message):
    if message.from_user.id not in ADMIN_IDS: return
    user = get_user(message.from_user.id)
    user["state"] = "admin_gen_promo_amt"
    await message.answer("🛠 <b>GENERATE MULTI-PROMO</b>\n<i>Type the chip amount for this promo code:</i>", reply_markup=support_menu, parse_mode="HTML")

@router.message(F.text == "❌ Cancel Action")
async def cancel_action(message: types.Message):
    user = get_user(message.from_user.id)
    user["state"] = "normal"
    user["reply_to"] = None
    await message.answer("🏠 <i>Action Cancelled. Returned to the Main Pub.</i>", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")

@router.message(F.text == "🎁 Bonuses, Perks & Quests")
async def open_bonuses(message: types.Message):
    get_user(message.from_user.id)["state"] = "normal"
    text = (
        "🎁 <b>THE BONUS LOUNGE</b>\n━━━━━━━━━━━━━━\n"
        "<i>Here's all the bloody ripper perks you can score:</i>\n\n"
        "🎡 <b>Daily Wheel:</b> Spin it once a day for a chance at the 5000 chip Jackpot.\n"
        "📋 <b>Quests:</b> Post stories (Daily +2000 chips) or invite mates (+3000 chips)!\n"
        "💸 <b>Cashback:</b> Play every single day (Mon-Sun) and get <b>7% of your losses back</b> on Monday morning!\n"
        "🌟 <b>XP & Ranks:</b> Earn XP by playing and hitting win streaks. Reach Gold to unlock the Secret Promo Vault!\n"
        "🎟 <b>Promo Codes:</b> Enter codes here to grab free stash."
    )
    await message.answer(text, reply_markup=bonuses_menu, parse_mode="HTML")

@router.message(F.text == "👤 Profile & Settings")
async def open_profile(message: types.Message):
    get_user(message.from_user.id)["state"] = "normal"
    await message.answer("👤 <b>PROFILE SETTINGS</b>\n<i>Check your stats and info here.</i>", reply_markup=profile_menu, parse_mode="HTML")

@router.message(F.text == "🔙 Back to Main Pub")
async def go_back_main(message: types.Message): 
    get_user(message.from_user.id)["state"] = "normal"
    await message.answer("🏠 <b>MAIN PUB</b>\n━━━━━━━━━━━━━━\n<i>What's the plan, mate?</i>", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")

@router.message(F.text == "🕹️ Play Games")
async def open_games_menu(message: types.Message): 
    get_user(message.from_user.id)["state"] = "normal"
    await message.answer("🎰 <b>GAME FLOOR</b> 🎰\n━━━━━━━━━━━━━━\n<i>Pick your poison, mate:</i>", reply_markup=games_menu, parse_mode="HTML")

@router.message(F.text == "📢 VIP Bonus")
async def join_vip_menu(message: types.Message):
    get_user(message.from_user.id)["state"] = "normal"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💎 Join Channel Now", url=VIP_LINK)],
        [InlineKeyboardButton(text="🎁 Check & Claim 2000 Chips", callback_data="check_sub_bonus")]
    ])
    await message.answer("📢 <b>VIP CHANNEL ACCESS</b>\n━━━━━━━━━━━━━━\n<i>Join our exclusive channel to stay updated on big wins and cop an instant <b>2000 CHIPS</b> bonus, mate!</i>", reply_markup=kb, parse_mode="HTML")

@router.message(F.text == "🥃 Buy Whiskey")
async def buy_whiskey(message: types.Message):
    user = get_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    user["state"] = "normal"
    if user["balance"] < 500: return await handle_no_money(message, user)
    if user["whiskey_buff"] > 0: return await message.answer(f"🥃 <i>Finish your glass first, mate! (Buff active for {user['whiskey_buff']} more rounds)</i>", parse_mode="HTML")
    user["balance"] -= 500
    user["whiskey_buff"] = 3
    await message.answer(f"🥃 <b>CHEERS!</b> 🥃\n━━━━━━━━━━━━━━\n<i>Liquid courage flows through your veins!</i>\n\n🍀 <b>BUFF ACTIVE:</b>\nMultipliers boosted for <b>3 games</b>.\n\n🏦 <b>Stash:</b> {user['balance']} 🪙", parse_mode="HTML")

@router.message(F.text == "📖 The Rules")
async def show_rules(message: types.Message):
    get_user(message.from_user.id)["state"] = "normal"
    rules_text = "📜 <b>THE RULES</b> 📜\n━━━━━━━━━━━━━━\n<i>Higher bets unlock better odds! (Min: 50)</i>\n\n🟢 <b>TIER 1 (50 - 249 chips):</b>\n ├ 50/50 Games: <b>x1.8</b>\n └ Chests: <b>x2.5</b>\n\n🟣 <b>TIER 2 (250 - 499 chips):</b>\n ├ 50/50 Games: <b>x1.9</b>\n └ Chests: <b>x2.7</b>\n\n🟡 <b>TIER 3 (500+ chips):</b>\n ├ 50/50 Games: <b>x1.95</b>\n └ Chests: <b>x2.8</b>\n\n🥃 <b>WHISKEY BUFF (500 chips):</b>\n └ Adds <b>+0.2</b> to ALL multipliers for 3 games!\n\n🌙 <b>HAPPY HOURS:</b>\n └ Daily: 22:00-01:00 AEST. Weekends: 21:00-03:00 AEST. Win chance & multipliers boosted!\n\n🎯 <b>CASH OUT:</b>\n └ Use the Cash Out menu to turn chips into real dingo dollars!"
    await message.answer(rules_text, parse_mode="HTML")

@router.message(F.text == "🎡 Daily Spin")
async def daily_bonus(message: types.Message):
    user = get_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    user["state"] = "normal"
    current_time = time.time()
    if current_time - user["last_daily"] < 86400:
        return await message.answer(f"⏳ <b>COOLDOWN</b>\n━━━━━━━━━━━━━━\n<i>Come back in</i> <b>{int((86400 - (current_time - user['last_daily'])) // 3600)} hours</b>, mate.", parse_mode="HTML")
    user["last_daily"] = current_time
    
    prizes = [("💀 Bugger all", 0), ("💩 Try again later", 50), ("🔵 100 chips", 100), 
              ("🟣 250 chips", 250), ("🟡 500 chips", 500), ("🔥 1000 chips", 1000), ("💎 JACKPOT", 5000)]
    weights = [15, 20, 30, 20, 10, 4, 1]
    
    p_name, p_val = random.choices(prizes, weights=weights, k=1)[0]
    user["balance"] += p_val
    await message.answer(f"🎡 <b>WHEEL OF FORTUNE</b> 🎡\n━━━━━━━━━━━━━━\n🎁 <b>Prize:</b> {p_name}!\n🏦 <b>Stash:</b> {user['balance']} 🪙", parse_mode="HTML")

@router.message(F.text == "🔥 PLAY FOR REAL CASH 🔥")
async def go_to_casino(message: types.Message): 
    get_user(message.from_user.id)["state"] = "normal"
    await message.answer("💸 <b>REAL MONEY MODE</b> 💸\n━━━━━━━━━━━━━━\n<i>Snag a <b>100% match bonus</b> right now, mate!</i>", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🎰 Hit the VIP Club 🚀", url=REAL_CASH_LINK)]]), parse_mode="HTML")

@router.message(F.text == "📊 My Stats")
async def my_stats(message: types.Message):
    user = get_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    user["state"] = "normal"
    tier = get_xp_tier(user["xp"])
    text = (
        f"📊 <b>YOUR STATS</b> 📊\n━━━━━━━━━━━━━━\n"
        f"👤 <b>Player:</b> {message.from_user.first_name}\n"
        f"🏅 <b>Rank:</b> {tier}\n"
        f"🎖 <b>XP:</b> {user['xp']}\n"
        f"🏦 <b>Stash:</b> {user['balance']} 🪙\n\n"
        f"🔥 <b>Current Win Streak:</b> {user['win_streak']}\n"
        f"🎲 <b>Total Games:</b> {user['total_games']}\n"
        f"🏆 <b>Total Chips Won:</b> {user['total_won_chips']}\n"
        f"🫂 <b>Mates Invited:</b> {user['referrals']}"
    )
    await message.answer(text, parse_mode="HTML")

@router.message(F.text == "📋 Quests")
async def show_quests(message: types.Message):
    user = get_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    user["state"] = "normal"
    can_claim_story = (time.time() - user.get("last_story_claim", 0) >= 86400)
    s_stat = "🎁 2000 chips + 500 XP" if can_claim_story else "✅ Done (Wait 24h)"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📸 Post to Stories ({s_stat})", callback_data="quest_stories")],
        [InlineKeyboardButton(text=f"🫂 Invite Mates (🎁 3000 chips + 1000 XP)", callback_data="quest_referral")]
    ])
    await message.answer("📋 <b>DAILY QUESTS</b> 📋\n━━━━━━━━━━━━━━\n<i>Smash these tasks to earn huge chip rewards and XP to rank up, mate!</i>", reply_markup=kb, parse_mode="HTML")

@router.message(F.text == "💱 Cash Out")
async def exchange_menu(message: types.Message):
    user = get_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    user["state"] = "normal"
    
    subbed = await check_subscription(message.from_user.id)
    story = (time.time() - user.get("last_story_claim", 0) < 86400)
    ref = user.get("referrals", 0) >= 1
    
    if subbed and story and ref:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💵 10,000 Chips -> $5", callback_data="exchange_10000_5")],
            [InlineKeyboardButton(text="💵 20,000 Chips -> $10", callback_data="exchange_20000_10")],
            [InlineKeyboardButton(text="💵 30,000 Chips -> $15", callback_data="exchange_30000_15")]
        ])
        await message.answer(f"💱 <b>CASH OUT</b>\n━━━━━━━━━━━━━━\n🏦 <b>Your Stash:</b> {user['balance']} 🪙\n<i>Pick a reward to generate your real cash promo code, mate:</i>", reply_markup=kb, parse_mode="HTML")
    else:
        kb = InlineKeyboardMarkup(inline_keyboard=[])
        if not subbed: kb.inline_keyboard.append([InlineKeyboardButton(text="📢 1. Join VIP Channel", url=VIP_LINK)])
        if not story: kb.inline_keyboard.append([InlineKeyboardButton(text="📸 2. Do the Story Quest", callback_data="quest_stories")])
        if not ref: kb.inline_keyboard.append([InlineKeyboardButton(text="🫂 3. Get Referral Link", callback_data="quest_referral")])
        
        status_sub = "✅" if subbed else "❌"
        status_story = "✅" if story else "❌"
        status_ref = "✅" if ref else "❌"
        
        text = (f"💱 <b>CASH OUT REQUIREMENTS</b>\n━━━━━━━━━━━━━━\n"
                f"<i>Hold up, mate! To swap your chips for real dingo dollars, you gotta complete these 3 simple tasks first:</i>\n\n"
                f"{status_sub} <b>1. Join VIP Channel</b>\n"
                f"{status_story} <b>2. Post a Story</b> (within 24h)\n"
                f"{status_ref} <b>3. Invite at least 1 mate</b>\n\n"
                f"<i>Think this is a bit of hard yakka? Remember, you're getting real cash for it, mate!</i>\n\n"
                f"👇 Smash the buttons below to sort it out quick!")
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

@router.message(F.text == "🎟 Promo Code")
async def promo_menu_btn(message: types.Message):
    if message.from_user.id in ADMIN_IDS:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Enter Promo Code", callback_data="admin_promo_enter")],
            [InlineKeyboardButton(text="🛠 Generate Promo", callback_data="admin_promo_gen")],
            [InlineKeyboardButton(text="📝 Active Promo Codes", callback_data="admin_active_promos")]
        ])
        await message.answer("🎟 <b>Promo Code Menu (Admin)</b>", reply_markup=kb, parse_mode="HTML")
    else:
        user = get_user(message.from_user.id)
        user["state"] = "waiting_promo"
        await message.answer("🎟 <b>ENTER PROMO CODE</b>\n━━━━━━━━━━━━━━\n<i>Chuck your promo code down below, mate:</i>", reply_markup=support_menu, parse_mode="HTML")

@router.message(F.text == "🆘 Support")
async def ask_support(message: types.Message):
    user = get_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    user["state"] = "support"
    await message.answer("🆘 <b>SUPPORT DESK</b>\n━━━━━━━━━━━━━━\n<i>Got an issue? Describe it clearly in one message, mate.</i>", reply_markup=support_menu, parse_mode="HTML")

@router.message(F.photo | F.document)
async def verify_story_photo(message: types.Message):
    user = get_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    if user.get("state") != "waiting_story": return 
    
    if message.photo: photo = message.photo[-1].file_id
    elif message.document and message.document.mime_type.startswith('image/'): photo = message.document.file_id
    else: return await message.answer("Mate, that's not a picture! Send a proper screenshot.")
        
    gen_time = user.get("story_link_gen_time")
    dt_str = datetime.fromtimestamp(gen_time).strftime('%Y-%m-%d %H:%M:%S') if gen_time else "Never generated"
    tier = get_xp_tier(user["xp"])
    
    safe_name = (message.from_user.full_name or "Unknown").replace("<", "").replace(">", "").replace("&", "")
    safe_user = (message.from_user.username or "No Username").replace("<", "").replace(">", "").replace("&", "")
    
    cap = (f"📸 <b>NEW STORY PROOF</b>\n"
           f"👤 <b>Player:</b> <a href='tg://user?id={message.from_user.id}'>{safe_name}</a> (@{safe_user})\n"
           f"🏅 <b>Rank:</b> {tier}\n"
           f"🕒 <b>Link Gen Time:</b> {dt_str}\n"
           f"⚠️ <b>Link used by others:</b> No (Unique to this user ID)\n\n"
           f"<i>Have a squiz and decide, Admin!</i>")
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Approve", callback_data=f"approve_story_{message.from_user.id}"),
         InlineKeyboardButton(text="❌ Reject", callback_data=f"reject_story_{message.from_user.id}")]
    ])
    
    for adm in ADMIN_IDS:
        try: await bot.send_photo(adm, photo, caption=cap, reply_markup=kb, parse_mode="HTML")
        except: pass
        
    await message.answer("✅ <b>Proof sent to the Admins!</b>\n<i>Hold your horses, mate. We'll verify it shortly...</i>", parse_mode="HTML")
    user["state"] = "normal"

@router.message(lambda msg: get_user(msg.from_user.id).get("state") != "normal")
async def process_states(message: types.Message):
    user = get_user(message.from_user.id)
    state = user["state"]
    text = message.text or message.caption
    if not text: return
    
    if state == "support":
        if not await ai_spam_filter(text):
            return await message.answer("🚫 <b>AI Filter Blocked This Message</b>\n<i>Looks dodgy, mate. Please send a clear text describing your issue.</i>", parse_mode="HTML")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💬 Reply", callback_data=f"reply_user_{message.from_user.id}")],
            [InlineKeyboardButton(text="💸 Give Chips", callback_data=f"givechips_{message.from_user.id}"),
             InlineKeyboardButton(text="🎖 Give XP", callback_data=f"givexp_{message.from_user.id}")]
        ])
        safe_name = (message.from_user.full_name or "Unknown").replace("<", "").replace(">", "")
        safe_user = (message.from_user.username or "No Username").replace("<", "").replace(">", "")
        admin_text = f"🚨 <b>NEW TICKET</b>\n👤 <b>From:</b> <a href='tg://user?id={message.from_user.id}'>{safe_name}</a> (@{safe_user} | <code>{message.from_user.id}</code>)\n💬 <b>Msg:</b> {text}"
        
        for adm in ADMIN_IDS:
            try: await bot.send_message(adm, admin_text, reply_markup=kb, parse_mode="HTML")
            except: pass
            
        user["state"] = "normal"
        await message.answer("✅ <b>Message Sent!</b> We'll shout back shortly, mate.", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")

    elif state == "replying":
        target_id = user["reply_to"]
        try:
            await bot.send_message(target_id, f"👨‍💻 <b>ADMIN RESPONSE</b>\n━━━━━━━━━━━━━━\n{text}", parse_mode="HTML")
            await message.answer("✅ <b>Reply sent!</b>", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")
        except: await message.answer("❌ Failed to send message.", reply_markup=get_main_menu(message.from_user.id))
        user["state"] = "normal"; user["reply_to"] = None

    elif state == "giving_chips":
        if not text.isdigit(): return await message.answer("❌ Invalid amount. Must be a number, mate.")
        amount = int(text)
        target_id = user["reply_to"]
        try:
            target_user = get_user(target_id)
            target_user["balance"] += amount
            await bot.send_message(target_id, f"🎁 <b>ADMIN BONUS</b>\n━━━━━━━━━━━━━━\nSupport team chucked <b>{amount} chips</b> into your stash!\n🏦 <b>Stash:</b> {target_user['balance']}", parse_mode="HTML")
            await message.answer(f"✅ <b>Successfully gave {amount} chips!</b>", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")
        except Exception as e: await message.answer(f"❌ Error: {e}", reply_markup=get_main_menu(message.from_user.id))
        user["state"] = "normal"; user["reply_to"] = None

    elif state == "giving_xp":
        if not text.isdigit(): return await message.answer("❌ Invalid amount. Must be a number, mate.")
        amount = int(text)
        target_id = user["reply_to"]
        try:
            await add_xp(target_id, amount)
            await bot.send_message(target_id, f"🎖 <b>ADMIN XP BONUS</b>\n━━━━━━━━━━━━━━\nSupport team awarded you <b>{amount} XP</b>! Keep climbing the ranks, mate!", parse_mode="HTML")
            await message.answer(f"✅ <b>Successfully gave {amount} XP!</b>", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")
        except Exception as e: await message.answer(f"❌ Error: {e}", reply_markup=get_main_menu(message.from_user.id))
        user["state"] = "normal"; user["reply_to"] = None

    elif state == "waiting_promo":
        code = text.strip()
        promo = promo_codes_db.get(code)
        
        if promo:
            if message.from_user.id in promo["claimed_by"]:
                await message.answer("❌ <b>You've already claimed this code, mate!</b>", parse_mode="HTML")
            elif promo["uses"] > 0:
                promo["uses"] -= 1
                promo["claimed_by"].add(message.from_user.id)
                user["balance"] += promo["amount"]
                if promo["uses"] == 0: del promo_codes_db[code]
                user["state"] = "normal"
                await message.answer(f"🎉 <b>PROMO CODE ACCEPTED!</b>\n━━━━━━━━━━━━━━\n+{promo['amount']} chips added to your stash!\n🏦 <b>Stash:</b> {user['balance']} 🪙", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")
            else:
                await message.answer("❌ <b>This promo code has reached its maximum uses!</b>", parse_mode="HTML")
        else:
            await message.answer("❌ <b>Dodgy or Expired Promo Code.</b>\nGive it another crack or Cancel.", parse_mode="HTML")
            
    elif state == "admin_gen_promo_amt":
        if not text.isdigit(): return await message.answer("❌ Invalid amount. Needs to be a number.")
        user["temp_promo_amt"] = int(text)
        user["state"] = "admin_gen_promo_uses"
        await message.answer("🛠 <b>GENERATE PROMO (Step 2)</b>\n<i>How many players can use this code? (Enter number):</i>", parse_mode="HTML")
        
    elif state == "admin_gen_promo_uses":
        if not text.isdigit(): return await message.answer("❌ Invalid uses count. Needs to be a number.")
        uses = int(text)
        amt = user["temp_promo_amt"]
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
        promo_codes_db[code] = {"amount": amt, "uses": uses, "claimed_by": set()}
        user["state"] = "normal"
        await message.answer(f"✅ <b>PROMO CREATED</b>\n━━━━━━━━━━━━━━\nCode: <code>{code}</code>\nAmount: {amt} chips\nUses: {uses} times", reply_markup=get_main_menu(message.from_user.id), parse_mode="HTML")

    elif state == "admin_search":
        query = text.replace("@", "").lower()
        target_id = None
        if query.isdigit() and int(query) in users_db: target_id = int(query)
        else:
            for uid, data in users_db.items():
                if data.get("username") and data["username"].lower() == query:
                    target_id = uid; break
        
        if not target_id: return await message.answer("❌ User not found in cache, mate.")
        u = get_user(target_id)
        user["state"] = "normal"
        await show_player_card(message, target_id, u)
        
    elif state == "admin_edit_chips":
        if not text.lstrip('-').isdigit(): return await message.answer("❌ Enter a valid exact number for balance.")
        target_id = user["reply_to"]
        get_user(target_id)["balance"] = int(text)
        user["state"] = "normal"
        await message.answer(f"✅ Balance updated to {text} chips.", reply_markup=get_main_menu(message.from_user.id))
        
    elif state == "admin_edit_xp":
        if not text.isdigit(): return await message.answer("❌ Enter a valid exact number for XP.")
        target_id = user["reply_to"]
        new_xp = int(text)
        get_user(target_id)["xp"] = new_xp
        await add_xp(target_id, 0) 
        user["state"] = "normal"
        await message.answer(f"✅ XP updated to {text}.", reply_markup=get_main_menu(message.from_user.id))

    elif state == "admin_send_comment":
        target_id = user["reply_to"]
        try:
            await bot.send_message(target_id, f"💬 <b>Message from the Admins:</b>\n\n{text}", parse_mode="HTML")
            await message.answer("✅ Message sent to user.", reply_markup=get_main_menu(message.from_user.id))
        except:
            await message.answer("❌ Failed to send message.", reply_markup=get_main_menu(message.from_user.id))
        user["state"] = "normal"

# ==========================================
# 9. CALLBACKS (GAMES & ADMIN)
# ==========================================
@router.callback_query(F.data == "admin_active_promos")
async def admin_active_promos_list(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    if not promo_codes_db:
        return await callback.message.answer("No active promo codes right now, mate.", parse_mode="HTML")
    text = "📝 <b>ACTIVE PROMO CODES</b>\n━━━━━━━━━━━━━━\n"
    for code, data in promo_codes_db.items():
        text += f"<code>{code}</code> | <b>{data['amount']} chips</b> | Uses left: {data['uses']}\n"
    await callback.message.answer(text, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data == "admin_promo_enter")
async def cq_admin_promo_enter(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    user["state"] = "waiting_promo"
    await callback.message.answer("🎟 <b>ENTER PROMO CODE</b>\n<i>Send me your promo code below:</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data == "admin_promo_gen")
async def cq_admin_promo_gen(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    user = get_user(callback.from_user.id)
    user["state"] = "admin_gen_promo_amt"
    await callback.message.answer("🛠 <b>GENERATE PROMO</b>\n<i>Type the chip amount for this promo code:</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data == "check_sub_bonus")
async def process_sub_bonus(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    if user.get("claimed_sub_bonus"): return await callback.answer("Already claimed, mate!", show_alert=True)
    if await check_subscription(callback.from_user.id):
        user["balance"] += 2000
        user["claimed_sub_bonus"] = True
        await callback.message.edit_text(f"🎉 <b>BONUS UNLOCKED!</b> 🎉\n━━━━━━━━━━━━━━\n💵 +2000 chips!\n🏦 <b>Stash:</b> {user['balance']} 🪙", parse_mode="HTML")
    else: await callback.answer("❌ Haven't joined yet, mate!", show_alert=True)

@router.callback_query(F.data.startswith("editchips_"))
async def admin_edit_chips_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    admin = get_user(callback.from_user.id)
    admin["state"] = "admin_edit_chips"
    admin["reply_to"] = int(callback.data.split("_")[1])
    await callback.message.answer("💰 <b>EDIT CHIPS</b>\n<i>Type the EXACT amount of chips for their stash:</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data.startswith("editxp_"))
async def admin_edit_xp_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    admin = get_user(callback.from_user.id)
    admin["state"] = "admin_edit_xp"
    admin["reply_to"] = int(callback.data.split("_")[1])
    await callback.message.answer("🎖 <b>EDIT XP (Rank)</b>\n<i>Type the EXACT amount of XP (Rank updates automatically):</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data.startswith("adminmsg_"))
async def admin_send_comment_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    admin = get_user(callback.from_user.id)
    admin["state"] = "admin_send_comment"
    admin["reply_to"] = int(callback.data.split("_")[1])
    await callback.message.answer("💬 <b>SEND COMMENT</b>\n<i>Type the message you want to send this player:</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data.startswith("toggleban_"))
async def admin_toggle_ban_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    target_id = int(callback.data.split("_")[1])
    target_user = get_user(target_id)
    
    if target_user.get("is_banned"):
        target_user["is_banned"] = False
        await callback.answer("✅ Player Unblocked!")
        await callback.message.answer("Player unblocked successfully, mate.")
    else:
        target_user["is_banned"] = True
        try:
            await bot.send_message(target_id, "⚠️ Telegram has blocked this bot for you, mate. Further actions are disabled.")
        except: pass
        await callback.answer("🚫 Player Blocked!")
        await callback.message.answer("Player banned. The dummy message has been sent to them.")
    
    await show_player_card(callback.message, target_id, target_user)

@router.callback_query(F.data.startswith("reply_user_"))
async def admin_reply_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    admin = get_user(callback.from_user.id)
    admin["state"] = "replying"
    admin["reply_to"] = int(callback.data.split("_")[2])
    await callback.message.answer("⌨️ <b>REPLY MODE</b>\n<i>Type your message to the player:</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data.startswith("givechips_"))
async def admin_give_chips_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    admin = get_user(callback.from_user.id)
    admin["state"] = "giving_chips"
    admin["reply_to"] = int(callback.data.split("_")[1])
    await callback.message.answer("💰 <b>GIVE CHIPS</b>\n<i>Type the exact amount of chips to toss their way:</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data.startswith("givexp_"))
async def admin_give_xp_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    admin = get_user(callback.from_user.id)
    admin["state"] = "giving_xp"
    admin["reply_to"] = int(callback.data.split("_")[1])
    await callback.message.answer("🎖 <b>GIVE XP</b>\n<i>Type the exact amount of XP to grant:</i>", reply_markup=support_menu, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data == "quest_stories")
async def cq_stories(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    if time.time() - user.get("last_story_claim", 0) < 86400:
        rem = int((86400 - (time.time() - user["last_story_claim"])) // 3600)
        return await callback.answer(f"Hold your horses, mate! You can post another story in {rem} hours.", show_alert=True)

    ref_link = f"https://t.me/{bot_state.get('bot_username', 'Vipclubcasinobot')}?start={callback.from_user.id}"
    user["story_link_gen_time"] = time.time()
    user["state"] = "waiting_story"
    
    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(ref_link); qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    bio = BytesIO(); img.save(bio, "PNG"); bio.seek(0)
    
    text = (
        f"📸 <b>YOUR PERSONAL STORY LINK</b>\n━━━━━━━━━━━━━━\n"
        f"<i>To cop this bonus, simply copy the text below and chuck it on your Instagram/Telegram story along with the QR code:</i>\n\n"
        f"<code>Hey mates! Try your luck in this ripper bot. Use my link to get a 1000 chips bonus: {ref_link}</code>\n\n"
        f"<i>(Tap the text to copy it)</i>\n\n"
        f"Once it's posted, send me a screenshot of your story right here, and the admin will verify it!"
    )
    await callback.message.answer_photo(photo=BufferedInputFile(bio.getvalue(), filename="qr.png"), caption=text, parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data.startswith("approve_story_"))
async def approve_story(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    user_id = int(callback.data.split("_")[2])
    user = get_user(user_id)
    
    user["last_story_claim"] = time.time()
    user["balance"] += 2000
    await add_xp(user_id, 500)
    
    try: await bot.send_message(user_id, "🎉 <b>STORY VERIFIED!</b>\n━━━━━━━━━━━━━━\nBloody legend! +2000 chips and +500 XP chucked into your stash!", parse_mode="HTML")
    except: pass
    await callback.message.edit_caption(caption="✅ <b>Story Approved & Rewarded!</b>", reply_markup=None)
    await callback.answer("Bonus granted!")

@router.callback_query(F.data.startswith("reject_story_"))
async def reject_story(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS: return
    user_id = int(callback.data.split("_")[2])
    try: await bot.send_message(user_id, "❌ <b>STORY REJECTED</b>\n━━━━━━━━━━━━━━\nMate, your story proof was rejected by the admin. Ensure the link is visible and try again via the Quests menu.", parse_mode="HTML")
    except: pass
    await callback.message.edit_caption(caption="❌ <b>Story Rejected!</b>", reply_markup=None)
    await callback.answer("User notified!")

@router.callback_query(F.data == "quest_referral")
async def cq_referral(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    ref_link = f"https://t.me/{bot_state.get('bot_username', 'Vipclubcasinobot')}?start={callback.from_user.id}"
    
    text = (f"🫂 <b>INVITE YOUR MATES</b>\n━━━━━━━━━━━━━━\n"
            f"Invite mates to snag <b>3000 chips</b> and <b>1000 XP</b> per friend!\n\n"
            f"<b>THE RULES:</b>\n"
            f"1. Your mate must be brand new OR inactive for 5+ days.\n"
            f"2. They MUST play at least <b>1 game</b> for you to get the rewards!\n\n"
            f"📊 <b>Total Successful Invites:</b> {user['referrals']}\n\n"
            f"<i>Just copy the text below and send it to your mates:</i>\n\n"
            f"<code>Mate, jump in and play this bot! There's a solid chance to make some real dingo dollars here, and as a new player, you'll cop a bonza 1000 chips bonus. Join here: {ref_link}</code>\n\n"
            f"<i>(Tap the text to copy)</i>")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Back", callback_data="back_quests")]])
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")

@router.callback_query(F.data == "back_quests")
async def cq_back_quests(callback: types.CallbackQuery):
    await callback.message.delete()
    await show_quests(callback.message)

@router.callback_query(F.data.startswith("exchange_"))
async def process_exchange(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    parts = callback.data.split("_")
    cost, reward = int(parts[1]), int(parts[2])

    if user["balance"] < cost: return await callback.answer(f"❌ You need {cost} chips, mate!", show_alert=True)
    user["balance"] -= cost 
    
    chars = string.ascii_uppercase + string.digits
    code = ''.join(random.choices(chars, k=10))
    promo = f"BONUS{reward}-{code}"
    
    promo_codes_db[promo] = {"amount": reward, "uses": 1, "claimed_by": set()}
    link = f"https://t.me/Vipclubcasinobot?start={reward}$Gamebot"
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=f"🎰 Claim ${reward} Cash Here", url=link)]])
    await callback.message.edit_text(f"🎉 <b>EXCHANGE SUCCESSFUL!</b> 🎉\n━━━━━━━━━━━━━━\n🔥 <i>{cost} chips burned!</i>\n\n🎁 <b>Your ${reward} Promo Code:</b>\n<code>{promo}</code>\n<i>(Tap to copy and send to VIP Support if needed)</i>\n\n🏦 <b>Remaining Stash:</b> {user['balance']} 🪙", reply_markup=kb, parse_mode="HTML")

@router.callback_query(F.data.startswith("bet_"))
async def process_bet(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    user = get_user(user_id)
    b_str = callback.data.split("_")[1]
    bet = user["balance"] if b_str == "all" else int(b_str)
    
    if bet < 50: return await callback.answer("Minimum bet is 50 chips, mate!", show_alert=True)
    if user["balance"] < bet: return await handle_no_money(callback, user)
    
    game = user.get("pending_game")
    if not game: return await callback.answer("Session expired! Pick a game again.", show_alert=True)
    
    user["pending_game"] = None 
    tier = get_tier(bet)
    hh = is_happy_hour()
    whiskey_text = handle_whiskey_buff(user)
    hh_mark = "🌙" if hh else ""
    
    try:
        if game == "blackjack":
            user["balance"] -= bet
            user["total_games"] += 1
            await handle_game_end_xp(user_id, user, bet)
            pscore = random.randint(2,11) + random.randint(2,11)
            dscore = random.randint(2,11)
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🖐 Hit Me", callback_data=f"bj_hit_{bet}_{pscore}_{dscore}"),
                 InlineKeyboardButton(text="🛑 Stand", callback_data=f"bj_stand_{bet}_{pscore}_{dscore}")]
            ])
            await callback.message.edit_text(render_bj_table(pscore, dscore, bet) + "\n\n<i>What's the move, mate?</i>", parse_mode="HTML", reply_markup=kb)
            return

        elif game == "roojump":
            user["balance"] -= bet
            user["total_games"] += 1
            await handle_game_end_xp(user_id, user, bet)
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🦘 1.5x", callback_data=f"roo_1.5_{bet}"),
                 InlineKeyboardButton(text="🦘 2.0x", callback_data=f"roo_2.0_{bet}")],
                [InlineKeyboardButton(text="🚀 5.0x", callback_data=f"roo_5.0_{bet}"),
                 InlineKeyboardButton(text="🔥 10.0x", callback_data=f"roo_10.0_{bet}")]
            ])
            await callback.message.edit_text(f"🦘 <b>ROO JUMP (CRASH)</b>\n━━━━━━━━━━━━━━\n💵 <b>Stake:</b> {bet}\n\n<i>Pick your target multiplier. If the Roo jumps higher than your target, you win big!</i>", parse_mode="HTML", reply_markup=kb)
            return

        elif game == "crocpit":
            user["balance"] -= bet
            user["total_games"] += 1
            await handle_game_end_xp(user_id, user, bet)
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🌿 Swamp 1", callback_data=f"croc_0_{bet}"),
                 InlineKeyboardButton(text="🌿 Swamp 2", callback_data=f"croc_1_{bet}"),
                 InlineKeyboardButton(text="🌿 Swamp 3", callback_data=f"croc_2_{bet}")]
            ])
            await callback.message.edit_text(f"🐊 <b>CROC PIT</b>\n━━━━━━━━━━━━━━\n💵 <b>Stake:</b> {bet}\n\n<pre>   🌿      🌿      🌿\n  [1]     [2]     [3]</pre>\n<i>Two swamps are safe (1.5x payout), one has a hungry croc. Pick wisely, mate!</i>", parse_mode="HTML", reply_markup=kb)
            return

        if game in ["slots", "darts", "bowling", "basketball"]:
            await callback.message.edit_text(f"🎟 <b>BET LOCKED IN</b>\n━━━━━━━━━━━━━━\n💵 <b>Stake:</b> {bet} (Tier {tier})\n🎬 <i>Action!</i>", parse_mode="HTML")
            user["balance"] -= bet
            user["total_games"] += 1
            await handle_game_end_xp(user_id, user, bet)
            
            emoji_map = {"slots":"🎰", "darts":"🎯", "bowling":"🎳", "basketball":"🏀"}
            msg = await callback.message.answer_dice(emoji=emoji_map[game])
            await asyncio.sleep(2.5)
            val = msg.dice.value
            
            if game == "slots":
                if tier == 1: mults = {1: 3, 22: 3, 43: 5, 64: 15}
                elif tier == 2: mults = {1: 3.5, 22: 3.5, 43: 6, 64: 20}
                else: mults = {1: 4, 22: 4, 43: 7, 64: 25}
                
                if val in mults:
                    m = mults[val] + (0.2 if whiskey_text else 0) + (0.15 if hh else 0)
                    win_amt = int(bet * m)
                    user["balance"] += win_amt
                    await process_win_stats(user_id, user, win_amt)
                    await callback.message.answer(f"🎰 <b>[ {val} ]</b> 🎰\n🎉 <b>JACKPOT!</b> {hh_mark}\n━━━━━━━━━━━━━━\n📈 <b>Multiplier:</b> x{m:.2f}\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
                else: 
                    await process_loss_stats(user, bet)
                    await callback.message.answer(f"🎰 <b>[ {val} ]</b> 🎰\n💀 <b>DEAD SPIN</b> 💀\n━━━━━━━━━━━━━━\n📉 <i>Better luck next time.</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")
                
            elif game == "darts" or game == "bowling":
                high_win = {1: 3.0, 2: 3.5, 3: 4.0}[tier] + (0.2 if whiskey_text else 0) + (0.15 if hh else 0)
                low_win = {1: 1.5, 2: 1.6, 3: 1.8}[tier] + (0.2 if whiskey_text else 0) + (0.15 if hh else 0)
                
                if val == 6:
                    win_amt = int(bet * high_win)
                    user["balance"] += win_amt
                    await process_win_stats(user_id, user, win_amt)
                    await callback.message.answer(f"🔥 <b>BULLSEYE!</b> {hh_mark}\n━━━━━━━━━━━━━━\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
                elif val in [4, 5]:
                    win_amt = int(bet * low_win)
                    user["balance"] += win_amt
                    await process_win_stats(user_id, user, win_amt)
                    await callback.message.answer(f"👍 <b>GOOD SHOT!</b> {hh_mark}\n━━━━━━━━━━━━━━\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
                else: 
                    await process_loss_stats(user, bet)
                    await callback.message.answer(f"🧱 <b>MISSED!</b>\n━━━━━━━━━━━━━━\n📉 <i>You lost your bet.</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")
                    
            elif game == "basketball":
                if val in [4, 5]:
                    win_amt = int(bet * get_50_50_mult(tier, user))
                    user["balance"] += win_amt
                    await process_win_stats(user_id, user, win_amt)
                    await callback.message.answer(f"🏀 <b>SWISH!</b> {hh_mark}\n━━━━━━━━━━━━━━\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
                else: 
                    await process_loss_stats(user, bet)
                    await callback.message.answer(f"🧱 <b>BRICK!</b>\n━━━━━━━━━━━━━━\n📉 <i>You missed the shot.</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")

        elif game == "dice": await callback.message.edit_text(f"🎲 <b>DICE</b>\n━━━━━━━━━━━━━━\n💵 <b>Bet:</b> {bet}\n<i>Low or High?</i>", reply_markup=get_dice_kb(bet), parse_mode="HTML")
        elif game == "roulette": await callback.message.edit_text(f"🔴 <b>ROULETTE</b>\n━━━━━━━━━━━━━━\n💵 <b>Bet:</b> {bet}\n<i>Pick your colour:</i>", reply_markup=get_roulette_kb(bet), parse_mode="HTML")
        elif game == "chests": await callback.message.edit_text(f"📦 <b>CHESTS</b>\n━━━━━━━━━━━━━━\n💵 <b>Bet:</b> {bet}\n<i>Pick a chest!</i>", reply_markup=get_chests_kb(bet), parse_mode="HTML")
        elif game == "coin": await callback.message.edit_text(f"🦅 <b>COIN FLIP</b>\n━━━━━━━━━━━━━━\n💵 <b>Bet:</b> {bet}\n<i>Heads or Tails?</i>", reply_markup=get_coin_kb(bet), parse_mode="HTML")
        elif game == "rps": await callback.message.edit_text(f"🪨 <b>R-P-S</b>\n━━━━━━━━━━━━━━\n💵 <b>Bet:</b> {bet}\n<i>Choose your weapon!</i>", reply_markup=get_rps_kb(bet), parse_mode="HTML")

    except Exception: pass 

@router.callback_query(F.data.startswith("bj_"))
async def process_blackjack(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    action = parts[1]
    bet = int(parts[2])
    pscore = int(parts[3])
    dscore = int(parts[4])
    user_id = callback.from_user.id
    user = get_user(user_id)
    hh_mark = "🌙" if is_happy_hour() else ""
    whiskey_text = handle_whiskey_buff(user)
    
    if action == "hit":
        pscore += random.randint(2,11)
        if pscore > 21:
            await process_loss_stats(user, bet)
            await callback.message.edit_text(render_bj_table(pscore, dscore, bet) + f"\n\n💀 <b>BUST!</b> You went over 21.\n📉 <i>Lost: {bet} chips</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")
        else:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🖐 Hit Me", callback_data=f"bj_hit_{bet}_{pscore}_{dscore}"),
                 InlineKeyboardButton(text="🛑 Stand", callback_data=f"bj_stand_{bet}_{pscore}_{dscore}")]
            ])
            await callback.message.edit_text(render_bj_table(pscore, dscore, bet) + "\n\n<i>Hit again or Stand?</i>", parse_mode="HTML", reply_markup=kb)
    elif action == "stand":
        while dscore < 17: dscore += random.randint(2,11)
        text = render_bj_table(pscore, dscore, bet) + "\n\n"
        if dscore > 21 or pscore > dscore:
            mult = 2.0 + (0.15 if is_happy_hour() else 0) + (0.2 if whiskey_text else 0)
            win_amt = int(bet * mult)
            user["balance"] += win_amt
            await process_win_stats(user_id, user, win_amt)
            text += f"✅ <b>YOU WON!</b> {hh_mark}\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}"
            await callback.message.edit_text(text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
        elif pscore == dscore:
            user["balance"] += bet
            text += f"🤝 <b>PUSH! (Tie)</b> Bet refunded.\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}"
            await callback.message.edit_text(text, parse_mode="HTML")
        else:
            await process_loss_stats(user, bet)
            text += f"💀 <b>DEALER WINS!</b>\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}"
            await callback.message.edit_text(text, parse_mode="HTML")

@router.callback_query(F.data.startswith("roo_"))
async def process_roo(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    target = float(parts[1])
    bet = int(parts[2])
    user_id = callback.from_user.id
    user = get_user(user_id)
    hh = is_happy_hour()
    hh_mark = "🌙" if hh else ""
    whiskey_text = handle_whiskey_buff(user)
    
    await callback.message.edit_text("🦘 <i>The Roo is warming up...</i>\n\n<pre>[ . . . 🦘 . . . ]</pre>", parse_mode="HTML")
    await asyncio.sleep(1)
    await callback.message.edit_text("🦘 <i>He's airborne! Going up, mate!</i>\n\n<pre>[ . . 🚀🦘 . . . ]</pre>", parse_mode="HTML")
    await asyncio.sleep(1)
    
    u = random.uniform(0, 0.95)
    if hh: u = random.uniform(0.1, 0.96) 
    crash = round(1.0 / (1.0 - u), 2)
    
    if crash >= target:
        mult = target + (0.2 if whiskey_text else 0)
        win_amt = int(bet * mult)
        user["balance"] += win_amt
        await process_win_stats(user_id, user, win_amt)
        await callback.message.edit_text(f"🦘 <b>ROO JUMPED TO {crash}x!</b> {hh_mark}\n<pre>[ . ☁️🦘☁️ . . . ]</pre>\n━━━━━━━━━━━━━━\n🎯 <b>Target:</b> {target}x\n✅ <b>YOU WON!</b>\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
    else:
        await process_loss_stats(user, bet)
        await callback.message.edit_text(f"💥 <b>CRASH AT {crash}x!</b>\n<pre>[ . . . 💥 . . . ]</pre>\n━━━━━━━━━━━━━━\n🎯 <b>Target:</b> {target}x\n❌ <b>The Roo fell short!</b>\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")

@router.callback_query(F.data.startswith("croc_"))
async def process_croc(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    choice = int(parts[1])
    bet = int(parts[2])
    user_id = callback.from_user.id
    user = get_user(user_id)
    hh = is_happy_hour()
    hh_mark = "🌙" if hh else ""
    whiskey_text = handle_whiskey_buff(user)
    
    await callback.message.edit_text("🌿 <i>Wading into the swamp...</i>\n\n<pre>   🌿      🌿      🌿\n  [1]     [2]     [3]</pre>", parse_mode="HTML")
    await asyncio.sleep(1)
    await callback.message.edit_text("💦 <i>Water is getting deep...</i>\n\n<pre>   🌿      🌿      🌿\n  [1]     [2]     [3]</pre>", parse_mode="HTML")
    await asyncio.sleep(1)
    
    croc_pos = random.randint(0, 2)
    if hh and croc_pos == choice and random.random() < 0.2: croc_pos = (choice + 1) % 3 
        
    if choice != croc_pos:
        mult = 1.5 + (0.15 if hh else 0) + (0.2 if whiskey_text else 0)
        win_amt = int(bet * mult)
        user["balance"] += win_amt
        await process_win_stats(user_id, user, win_amt)
        swamps = ["🌿", "🌿", "🌿"]
        swamps[croc_pos] = "🐊"
        swamps[choice] = "💰"
        await callback.message.edit_text(f"💰 <b>SAFE!</b> {hh_mark}\n<pre>   {swamps[0]}      {swamps[1]}      {swamps[2]}\n  [1]     [2]     [3]</pre>\n━━━━━━━━━━━━━━\n✅ <b>YOU WON!</b>\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
    else:
        await process_loss_stats(user, bet)
        swamps = ["🌿", "🌿", "🌿"]
        swamps[croc_pos] = "🐊"
        await callback.message.edit_text(f"🐊 <b>CHOMP!</b>\n<pre>   {swamps[0]}      {swamps[1]}      {swamps[2]}\n  [1]     [2]     [3]</pre>\n━━━━━━━━━━━━━━\n❌ <b>You found the croc!</b>\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")

@router.callback_query(F.data.startswith("roulette_"))
async def process_roulette(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    choice, bet = parts[1], int(parts[2])
    user = get_user(user_id)
    if user["balance"] < bet: return await handle_no_money(callback, user)
    
    user["balance"] -= bet 
    user["total_games"] += 1
    await handle_game_end_xp(user_id, user, bet)
    
    await callback.message.edit_text("🌀 <i>The wheel is spinning...</i>\n\n[🔴] 🎡 [⚫]", parse_mode="HTML")
    await asyncio.sleep(0.6)
    await callback.message.edit_text("🌀 <i>The ball is bouncing around...</i>\n\n[⚫] 🎡 [🟢]", parse_mode="HTML")
    await asyncio.sleep(0.6)
    await callback.message.edit_text("🌀 <i>It's slowing down, mate...</i>\n\n[🟢] 🎡 [🔴]", parse_mode="HTML")
    await asyncio.sleep(0.6)
    
    tier = get_tier(bet)
    zero_mult = {1: 8.0, 2: 9.0, 3: 10.0}[tier]
    if user["whiskey_buff"] > 0: zero_mult += 2.0
    hh = is_happy_hour()
    if hh: zero_mult += 1.0
    col_mult = get_50_50_mult(tier, user)
    
    r_num = random.randint(0, 36)
    r_col = "green" if r_num == 0 else ("black" if r_num % 2 == 0 else "red")
    if hh and r_col != choice and random.random() < 0.20: r_col = choice

    whiskey_text = handle_whiskey_buff(user)
    hh_mark = "🌙" if hh else ""
    
    if choice == r_col:
        win = int(bet * zero_mult) if choice == "green" else int(bet * col_mult)
        user["balance"] += win
        await process_win_stats(user_id, user, win)
        await callback.message.edit_text(f"✅ <b>YOU WON!</b> {hh_mark}\n━━━━━━━━━━━━━━\n📍 Landed on: {r_col.upper()}\n💵 <b>Won:</b> +{win}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win))
    else: 
        await process_loss_stats(user, bet)
        await callback.message.edit_text(f"❌ <b>YOU LOST</b>\n━━━━━━━━━━━━━━\n📍 Landed on: {r_col.upper()}\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")

@router.callback_query(F.data.startswith("dice_"))
async def process_dice(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    choice, bet = parts[1], int(parts[2])
    user = get_user(user_id)
    if user["balance"] < bet: return await handle_no_money(callback, user)
    
    user["balance"] -= bet
    user["total_games"] += 1
    await handle_game_end_xp(user_id, user, bet)
    
    await callback.message.edit_text("🎲 <i>Shaking the dice...</i>", parse_mode="HTML")
    await asyncio.sleep(0.5)
    
    msg = await callback.message.answer_dice(emoji="🎲")
    await asyncio.sleep(3)
    val = msg.dice.value
    is_low = val in [1, 2, 3]
    whiskey_text = handle_whiskey_buff(user)
    hh = is_happy_hour()
    hh_mark = "🌙" if hh else ""
    
    if (choice == "low" and is_low) or (choice == "high" and not is_low):
        win_amt = int(bet * get_50_50_mult(get_tier(bet), user))
        user["balance"] += win_amt
        await process_win_stats(user_id, user, win_amt)
        await callback.message.answer(f"✅ <b>YOU WON!</b> {hh_mark}\n━━━━━━━━━━━━━━\n📍 Rolled a: <b>{val}</b>\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
    else: 
        await process_loss_stats(user, bet)
        await callback.message.answer(f"❌ <b>YOU LOST</b>\n━━━━━━━━━━━━━━\n📍 Rolled a: <b>{val}</b>\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")

@router.callback_query(F.data.startswith("chest_"))
async def process_chests(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    choice_idx, bet = int(parts[1]), int(parts[2])
    user = get_user(user_id)
    if user["balance"] < bet: return await handle_no_money(callback, user)
    
    user["balance"] -= bet
    user["total_games"] += 1
    await handle_game_end_xp(user_id, user, bet)
    
    await callback.message.edit_text("📦 <i>Approaching the chests...</i>\n\n<pre> [ 📦 ]  [ 📦 ]  [ 📦 ] </pre>", parse_mode="HTML")
    await asyncio.sleep(1)
    
    tier = get_tier(bet)
    mult = {1: 2.5, 2: 2.7, 3: 2.8}[tier]
    hh = is_happy_hour()
    winning = random.randint(0, 2) 
    if hh and winning != choice_idx and random.random() < 0.20: winning = choice_idx
    
    whiskey_text = handle_whiskey_buff(user)
    if whiskey_text: mult += 0.2
    if hh: mult += 0.15
    hh_mark = "🌙" if hh else ""
    
    if choice_idx == winning:
        win_amt = int(bet * mult)
        user["balance"] += win_amt
        await process_win_stats(user_id, user, win_amt)
        boxes = ["📦", "📦", "📦"]
        boxes[winning] = "💎"
        await callback.message.edit_text(f"💎 <b>LOOT FOUND!</b> {hh_mark}\n<pre> [ {boxes[0]} ]  [ {boxes[1]} ]  [ {boxes[2]} ] </pre>\n━━━━━━━━━━━━━━\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
    else: 
        await process_loss_stats(user, bet)
        boxes = ["📦", "📦", "📦"]
        boxes[winning] = "💎"
        boxes[choice_idx] = "💀"
        await callback.message.edit_text(f"💀 <b>EMPTY CHEST</b> 💀\n<pre> [ {boxes[0]} ]  [ {boxes[1]} ]  [ {boxes[2]} ] </pre>\n━━━━━━━━━━━━━━\n📍 <i>Loot was in chest {winning + 1}.</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")

@router.callback_query(F.data.startswith("coin_"))
async def process_coin(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    choice, bet = parts[1], int(parts[2])
    user = get_user(user_id)
    if user["balance"] < bet: return await handle_no_money(callback, user)
    
    user["balance"] -= bet
    user["total_games"] += 1
    await handle_game_end_xp(user_id, user, bet)
    
    await callback.message.edit_text("🪙 <i>Flipping the dingo dollar...</i>\n\n<pre>   ( \ )   </pre>", parse_mode="HTML")
    await asyncio.sleep(0.5)
    await callback.message.edit_text("🪙 <i>Spinning high in the air...</i>\n\n<pre>   ( - )   </pre>", parse_mode="HTML")
    await asyncio.sleep(0.5)
    
    res = random.choice(["heads", "tails"])
    hh = is_happy_hour()
    if hh and res != choice and random.random() < 0.20: res = choice
    whiskey_text = handle_whiskey_buff(user)
    hh_mark = "🌙" if hh else ""
    
    if choice == res:
        win_amt = int(bet * get_50_50_mult(get_tier(bet), user))
        user["balance"] += win_amt
        await process_win_stats(user_id, user, win_amt)
        emoji = "🟡" if res == "heads" else "⚪"
        await callback.message.edit_text(f"✅ <b>YOU WON!</b> {hh_mark}\n<pre>   ( {emoji} )   </pre>\n━━━━━━━━━━━━━━\n📍 It's: <b>{res.upper()}</b>\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}", parse_mode="HTML", disable_web_page_preview=True, reply_markup=get_share_markup(user_id, win_amt))
    else: 
        await process_loss_stats(user, bet)
        emoji = "🟡" if res == "heads" else "⚪"
        await callback.message.edit_text(f"❌ <b>YOU LOST</b>\n<pre>   ( {emoji} )   </pre>\n━━━━━━━━━━━━━━\n📍 It's: <b>{res.upper()}</b>\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}", parse_mode="HTML")

@router.callback_query(F.data.startswith("hilo_"))
async def process_hilo(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    choice, bet, old_num = parts[1], int(parts[2]), int(parts[3])
    user = get_user(user_id)
    if user["balance"] < bet: return await handle_no_money(callback, user)
    
    user["balance"] -= bet
    user["total_games"] += 1
    await handle_game_end_xp(user_id, user, bet)
    
    await callback.message.edit_text("🃏 <i>Drawing card...</i>\n" + render_hilo_table(old_num, None), parse_mode="HTML")
    await asyncio.sleep(1)
    
    new_num = random.randint(1, 100)
    hh = is_happy_hour()
    if hh and random.random() < 0.20:
        if choice == "higher" and new_num <= old_num: new_num = random.randint(old_num+1, 101)
        elif choice == "lower" and new_num >= old_num: new_num = random.randint(1, max(2, old_num))
            
    text = f"🃏 <b>HI-LO RESULT</b> 🃏\n━━━━━━━━━━━━━━\n{render_hilo_table(old_num, new_num)}\n"
    whiskey_text = handle_whiskey_buff(user)
    hh_mark = "🌙" if hh else ""
    markup = None
    
    if old_num == new_num:
        user["balance"] += bet
        text += f"🤝 <b>TIE!</b> Bet refunded.\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}"
        await callback.message.edit_text(text, parse_mode="HTML")
    elif (choice == "higher" and new_num > old_num) or (choice == "lower" and new_num < old_num):
        win_amt = int(bet * get_50_50_mult(get_tier(bet), user))
        user["balance"] += win_amt
        await process_win_stats(user_id, user, win_amt)
        text += f"✅ <b>YOU WON!</b> {hh_mark}\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}"
        markup = get_share_markup(user_id, win_amt)
    else: 
        await process_loss_stats(user, bet)
        text += f"❌ <b>YOU LOST</b>\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}"
        
    await callback.message.edit_text(text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=markup)

@router.callback_query(F.data.startswith("rps_"))
async def process_rps(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    choice, bet = parts[1], int(parts[2])
    user = get_user(user_id)
    if user["balance"] < bet: return await handle_no_money(callback, user)
    
    user["balance"] -= bet
    user["total_games"] += 1
    await handle_game_end_xp(user_id, user, bet)
    
    await callback.message.edit_text("✊ <i>Rock...</i>", parse_mode="HTML")
    await asyncio.sleep(0.5)
    await callback.message.edit_text("✋ <i>Paper...</i>", parse_mode="HTML")
    await asyncio.sleep(0.5)
    await callback.message.edit_text("✌️ <i>Scissors... SHOOT!</i>", parse_mode="HTML")
    await asyncio.sleep(0.5)
    
    bot_choice = random.choice(["rock", "paper", "scissors"])
    emo = {"rock": "🪨", "paper": "📄", "scissors": "✂️"}
    hh = is_happy_hour()
    if hh and random.random() < 0.20:
        if choice == "rock": bot_choice = "scissors"
        elif choice == "paper": bot_choice = "rock"
        else: bot_choice = "paper"
    
    text = f"⚔️ <b>BATTLE RESULT</b> ⚔️\n━━━━━━━━━━━━━━\n🧑‍💼 You: {emo[choice]}\n🤖 Dealer: {emo[bot_choice]}\n\n"
    whiskey_text = handle_whiskey_buff(user)
    hh_mark = "🌙" if hh else ""
    markup = None
    
    if choice == bot_choice:
        user["balance"] += bet 
        text += f"🤝 <b>DRAW!</b> Bet refunded.\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}"
        await callback.message.edit_text(text, parse_mode="HTML")
    elif (choice == "rock" and bot_choice == "scissors") or (choice == "paper" and bot_choice == "rock") or (choice == "scissors" and bot_choice == "paper"):
        win_amt = int(bet * get_50_50_mult(get_tier(bet), user))
        user["balance"] += win_amt
        await process_win_stats(user_id, user, win_amt)
        text += f"✅ <b>YOU WON!</b> {hh_mark}\n💵 <b>Won:</b> +{win_amt}\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}{WIN_AD}"
        markup = get_share_markup(user_id, win_amt)
    else: 
        await process_loss_stats(user, bet)
        text += f"💀 <b>DEALER WINS!</b>\n📉 <i>Lost: {bet}</i>\n🏦 <b>Stash:</b> {user['balance']}{whiskey_text}"
        
    await callback.message.edit_text(text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=markup)