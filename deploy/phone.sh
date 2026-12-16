#!/data/data/com.termux/files/usr/bin/sh
# Termux (Android): get the latest code, then run the day's Telegram alerts 9:15-15:21 IST (see deploy/PHONE.md).
# Started by cron at 09:05 on weekdays; the settings (tokens, shadow or live) are in ~/.nse-phone.env.
cd "$HOME/nse-research-lab" || exit 1
termux-wake-lock 2>/dev/null
git pull -q --ff-only
. "$HOME/.nse-phone.env"
export NSEWH_DATA="$HOME/nse-data" PYTHONIOENCODING=utf-8 TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID UPSTOX_ANALYTICS_TOKEN
mkdir -p "$NSEWH_DATA"
python -m optionlab.phone $PHONE_MODE >> "$NSEWH_DATA/phone-$(date +%F).log" 2>&1
termux-wake-unlock 2>/dev/null
