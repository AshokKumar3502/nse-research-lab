# Real-time alerts from your Android phone

Upstox blocks GitHub's servers, so the cloud's alerts arrive late or not at all. The phone runs the same rules
on its own internet. It checks 2 seconds after every minute starts, from 9:15 to 15:21 on weekdays.

- Paper trading only. It never places an order.
- It sends the same Telegram cards as the cloud: the pick of the day and the fake breakout.
- From 4 Jan 2027 it also sends the SELLER POV trades on NIFTY and SENSEX, 9:50 to 14:30 (`optionlab/seller_pov.py`).
- It needs no Upstox token. Upstox's public 1-minute candles are enough.

## One-time setup (about 15 minutes)

1. Install **Termux** from F-Droid (https://f-droid.org/packages/com.termux/). The Play Store version is outdated.
2. In Termux, run these lines one at a time:

   ```
   pkg update -y
   pkg install -y python python-pillow git cronie termux-services termux-api
   git clone --depth 1 https://github.com/AshokKumar3502/nse-research-lab.git
   chmod +x ~/nse-research-lab/deploy/phone.sh
   ```

3. Put your settings in a private file on the phone (only you type the token; never paste it anywhere else):

   ```
   nano ~/.nse-phone.env
   ```

   Type these 3 lines, then press Ctrl+O, Enter, Ctrl+X:

   ```
   TELEGRAM_BOT_TOKEN=your-bot-token
   TELEGRAM_CHAT_ID=your-chat-id
   PHONE_MODE=--shadow
   ```

   Then run `chmod 600 ~/.nse-phone.env`.

   `--shadow` is the test day: nothing is sent, and the log shows each alert with the time it would have gone.
   After the test day, change that line to `PHONE_MODE=` (empty) to send for real.

4. Start it automatically at 09:05 on weekdays:

   ```
   sv-enable crond
   (crontab -l 2>/dev/null; echo "5 9 * * 1-5 $HOME/nse-research-lab/deploy/phone.sh") | crontab -
   ```

5. Keep Android from killing it:
   - Settings → Apps → Termux → Battery → **Unrestricted** (or "Don't optimise").
   - Settings → Apps → Termux:API (if installed) → Battery → Unrestricted.
   - Leave Termux open in the background. Don't swipe it away from recent apps.
   - The script holds a wake lock while it runs; a notification shows it.

## Instant exit alerts (optional, recommended)

With your Upstox **analytics token** on the phone, a stop-loss or target touch is alerted within about a second
("STOP-LOSS HIT NOW", "T3 TARGET HIT NOW") instead of after the minute. The token is free and read-only, cannot trade,
and lasts a year. It is in Upstox → Developer Apps → **Analytics Token**.

Install Upstox's official Python SDK once (a few minutes):

```
pip install upstox-python-sdk
```

Add one line to `~/.nse-phone.env` (`nano ~/.nse-phone.env`):

```
UPSTOX_ANALYTICS_TOKEN=your-analytics-token
```

Test it (works any time; outside market hours it just connects and shows no prices):

```
cd ~/nse-research-lab && set -a && . ~/.nse-phone.env && set +a && python -m optionlab.live_feed 15
```

It should print `live feed: connected`. The engine only opens the live connection while a trade is open.

## Order flow recorder

With the analytics token set, the phone also records the order book of the 50 NIFTY stocks and the NIFTY future every
5 seconds, 9:15 to 15:20 (`optionlab/flow_recorder.py`). It is a separate program and starts by itself with the alerts.
Files: `~/nse-data/flow/<day>.csv.gz`, at most about 22 MB a day; mobile data about 40 MB a day. It does not record with less than 1 GB free.
Check: `cat ~/nse-data/flow-$(date +%F).log`

## Check it

- Quick test any time: `NSEWH_DATA=~/nse-data python -m optionlab.phone --shadow --force` (run it inside `~/nse-research-lab`).
- Today's log: `tail -f ~/nse-data/phone-$(date +%F).log`. It writes an "alive" line every 10 minutes.

## Switching over from the cloud

During the test day the cloud keeps sending as usual. Once the phone's log looks right, set `PHONE_MODE=` on the
phone and set the repo variable `PHONE_ALERTS` to `on`. Then the cloud's live job stops sending trade cards, so
nothing comes twice. Set it back to `off` if the phone can't run that day.

Note: there is no automatic fallback. If the phone is off while `PHONE_ALERTS` is `on`, no trade alerts are sent.
