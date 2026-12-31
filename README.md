# Unbox Lokal — Standalone Affiliate Bot (Mode B)

100% standalone Python Telegram bot — **zero Antigravity usage** when running.

## Quick Setup
1. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Put your **Telegram Bot Token** (from `@BotFather`) into `TELEGRAM_BOT_TOKEN=` inside `.env`.
3. Start the bot:
   ```powershell
   python bot.py
   ```
4. In Telegram, send `/myid` to your bot, copy the number, and paste it into `ALLOWED_TELEGRAM_USER_ID=` in `.env` (restart `bot.py` so only you can control the bot).
5. *(Optional)* Add `GEMINI_API_KEY` for smarter Taglish scripts and `META_ACCESS_TOKEN`, `META_FB_PAGE_ID`, `META_IG_USER_ID` for automatic FB & IG Reels publishing.
