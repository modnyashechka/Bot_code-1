import asyncio
import time
from datetime import datetime
from aiogram import Dispatcher
from config import bot, ADMIN_IDS
from core import users_db, bot_state, global_top_wins_today
from handlers import router

dp = Dispatcher()
dp.include_router(router)

async def background_jobs():
    last_daily_date = datetime.now().date()
    last_hh_notif = time.time()
    
    while True:
        await asyncio.sleep(60) 
        now = datetime.now()
        current_date = now.date()
        
        # 1. DAILY RESET (MIDNIGHT)
        if current_date != last_daily_date:
            sorted_users = sorted(users_db.items(), key=lambda x: x[1].get("daily_games", 0), reverse=True)
            admin_msg = "🏆 <b>TOP 10 ACTIVE LEGENDS TODAY</b> 🏆\n\n"
            found = False
            for i, (uid, u) in enumerate(sorted_users[:10]):
                if u.get("daily_games", 0) > 0:
                    found = True
                    name = str(u.get("username") or u.get("full_name") or "Unknown").replace("<","").replace(">","")
                    admin_msg += f"{i+1}. <b>{name}</b> - {u['daily_games']} games\n"
            if found:
                for adm in ADMIN_IDS:
                    try: await bot.send_message(adm, admin_msg, parse_mode="HTML")
                    except: pass
            
            global_top_wins_today.clear()
            is_monday = (current_date.weekday() == 0)
            
            for uid, u in list(users_db.items()):
                u["daily_games"] = 0
                if is_monday:
                    if len(u["weekly_days"]) == 7 and u["weekly_losses"] > 0:
                        cb = int(u["weekly_losses"] * 0.07)
                        u["balance"] += cb
                        try: await bot.send_message(uid, f"💸 <b>MONDAY CASHBACK!</b>\n━━━━━━━━━━━━━━\nLegend! You played every day last week. Here's <b>7% of your losses</b> back!\n\n💵 <b>+{cb} Chips</b> added to your stash!", parse_mode="HTML")
                        except: pass
                    u["weekly_days"].clear()
                    u["weekly_losses"] = 0

            last_daily_date = current_date

        # 2. HAPPY HOUR REMINDER
        if time.time() - last_hh_notif >= 4 * 86400:
            for uid, u in list(users_db.items()):
                if time.time() - u["last_active"] < 7 * 86400:
                    try: await bot.send_message(uid, "🌙 <b>HAPPY HOURS ARE ON!</b>\n━━━━━━━━━━━━━━\nDon't forget, mates! Log in during Aussie nights (22:00-01:00 weekday, 21:00-03:00 weekends AEST) for better odds and bigger payouts!", parse_mode="HTML")
                    except: pass
            last_hh_notif = time.time()

        # 3. 7-DAY INACTIVITY REMINDER
        for uid, u in list(users_db.items()):
            if time.time() - u["last_active"] > 7 * 86400 and not u["inactivity_reminded"]:
                u["inactivity_reminded"] = True
                u["balance"] += 2000
                try: await bot.send_message(uid, "👋 <b>LONG TIME NO SEE, MATE!</b>\n━━━━━━━━━━━━━━\nWe missed ya at the pub! The boys chucked <b>2000 chips</b> into your stash to get you back in the game. Come have a spin!", parse_mode="HTML")
                except: pass

async def main():
    print("Bot is fired up and ready to go, mate...")
    me = await bot.get_me()
    bot_state["bot_username"] = me.username
    
    asyncio.create_task(background_jobs())
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    except Exception as e:
        print(f"⚠️ Strewth, an error: {e}")
    finally:
        print("🛑 Closing the Telegram session...")
        await bot.session.close()

if __name__ == "__main__":
    try: asyncio.run(main())
    except (KeyboardInterrupt, SystemExit): print("Bot stopped manually by the bloke in charge.")