#!/data/data/com.termux/files/usr/bin/sh
# Termux (Android): record option bid/ask/volume/OI every minute 9:15-15:30 IST (optionlab/opt_recorder.py).
# A separate process from the alerts (deploy/phone.sh): if it fails, the alerts carry on.
# Started by cron at 09:10 on weekdays, after phone.sh has pulled the code at 09:05 (no git pull here).
cd "$HOME/nse-research-lab" || exit 1
. "$HOME/.nse-phone.env"
export NSEWH_DATA="$HOME/nse-data" PYTHONIOENCODING=utf-8 UPSTOX_ANALYTICS_TOKEN
mkdir -p "$NSEWH_DATA"
python -m optionlab.opt_recorder >> "$NSEWH_DATA/recorder-$(date +%F).log" 2>&1
