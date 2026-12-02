#!/usr/bin/env python3
"""Nexus_Investment economic calendar bot.

Modes
  python calendar_bot.py digest   -> posts today's events (morning list, SAST)
  python calendar_bot.py alerts   -> posts events that are about to release

Data: public Forex Factory weekly JSON feed (no key needed).
Only uses the Python standard library, so there is nothing to install.
Educational information only. Not financial advice.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# ======================= SETTINGS (edit these) =======================
TZ = ZoneInfo("Africa/Johannesburg")  # SAST, UTC+2
CURRENCIES = {"USD", "EUR", "GBP", "JPY", "AUD", "CAD", "NZD", "CNY"}
# What each currency's news moves (our pairs + gold/silver). CNY drives AUD/NZD/gold.
PAIRS = {
    "USD": "all USD pairs, XAUUSD, XAGUSD",
    "EUR": "EURUSD",
    "GBP": "GBPUSD",
    "AUD": "AUDUSD",
    "NZD": "NZDUSD",
    "JPY": "USDJPY",
    "CAD": "USDCAD",
    "CNY": "AUDUSD, NZDUSD, XAUUSD",
}
ALERT_IMPACTS = {"High", "Medium"}      # which events get a "coming up" alert
DIGEST_IMPACTS = {"High", "Medium"}     # which events go in the morning list
ALERT_MINUTES_BEFORE = 15               # alert window: up to 15 min before
ALERT_GRACE_MINUTES = 5                 # still post if the run is up to 5 min late
FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
STATE_FILE = "state.json"
BOT_NAME = "Nexus_Investment Calendar"
FOOTER = "Times in SAST (UTC+2). Educational information only, not financial advice."
# =====================================================================

ICON = {"High": "🔴", "Medium": "🟠", "Low": "🟡"}
COLOR = {"High": 0xE74C3C, "Medium": 0xE67E22, "Low": 0xF1C40F}
USER_AGENT = "NexusInvestmentCalendarBot/1.0"


def now_local():
    """Current time in SAST. NOW_OVERRIDE (ISO) is only used for testing."""
    override = os.environ.get("NOW_OVERRIDE")
    if override:
        return datetime.fromisoformat(override).astimezone(TZ)
    return datetime.now(TZ)


def http_get_json(url):
    last_error = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_error = exc
            time.sleep(5 * (attempt + 1))
    print(f"Could not fetch the calendar feed: {last_error}")
    return None


def fetch_events():
    feed_file = os.environ.get("FEED_FILE")  # for testing with a local file
    if feed_file:
        with open(feed_file, encoding="utf-8") as fh:
            raw = json.load(fh)
    else:
        raw = http_get_json(FEED_URL)
    if not isinstance(raw, list):
        return []
    events = []
    for item in raw:
        try:
            when = datetime.fromisoformat(str(item["date"]).replace("Z", "+00:00"))
            if when.tzinfo is None:
                continue
            events.append(
                {
                    "dt": when.astimezone(TZ),
                    "title": str(item.get("title", "")).strip(),
                    "country": str(item.get("country", "")).strip().upper(),
                    "impact": str(item.get("impact", "")).strip().title(),
                    "forecast": str(item.get("forecast", "") or "").strip(),
                    "previous": str(item.get("previous", "") or "").strip(),
                }
            )
        except (KeyError, ValueError):
            continue
    events.sort(key=lambda e: e["dt"])
    return events


def event_key(event):
    return f'{event["dt"].isoformat()}|{event["country"]}|{event["title"]}'


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            state = json.load(fh)
    except (FileNotFoundError, ValueError):
        state = {}
    state.setdefault("alerted", {})
    state.setdefault("digest_date", "")
    return state


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)


def post_to_discord(payload):
    payload = dict(payload, username=BOT_NAME)
    if os.environ.get("DRY_RUN"):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return True
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        print("No DISCORD_WEBHOOK_URL set. Add it as a repository secret.")
        return False
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20):
            return True
    except urllib.error.HTTPError as exc:
        print(f"Discord rejected the message: HTTP {exc.code}")
    except urllib.error.URLError as exc:
        print(f"Could not reach Discord: {exc}")
    return False


def line_for(event, show_time=True):
    icon = ICON.get(event["impact"], "⚪")
    when = f'**{event["dt"].strftime("%H:%M")}** · ' if show_time else ""
    forecast = event["forecast"] or "-"
    previous = event["previous"] or "-"
    affects = PAIRS.get(event["country"], "")
    tail = f" · Affects: {affects}" if affects else ""
    return (
        f'{icon} {when}{event["country"]} · {event["title"]}\n'
        f"   Forecast: {forecast} · Previous: {previous}{tail}"
    )


def run_digest():
    state = load_state()
    now = now_local()
    today = now.date().isoformat()
    if state["digest_date"] == today and not os.environ.get("FORCE"):
        print("Today's digest was already posted.")
        return

    events = [
        e
        for e in fetch_events()
        if e["dt"].date() == now.date()
        and e["impact"] in DIGEST_IMPACTS
        and e["country"] in CURRENCIES
    ]
    title = f'📅 Economic calendar · {now.strftime("%a %d %b %Y")}'
    if events:
        description = "\n".join(line_for(e) for e in events)
    else:
        description = "No high or medium impact events today for the tracked currencies."
    embed = {
        "title": title,
        "description": description[:4000],
        "color": 0x3498DB,
        "footer": {"text": FOOTER},
    }
    if post_to_discord({"embeds": [embed]}):
        state["digest_date"] = today
        save_state(state)


def run_alerts():
    state = load_state()
    now = now_local()

    # forget old keys (events more than 2 days in the past)
    cutoff = now - timedelta(days=2)
    state["alerted"] = {
        k: v for k, v in state["alerted"].items() if datetime.fromisoformat(v) > cutoff
    }

    due = []
    for event in fetch_events():
        if event["impact"] not in ALERT_IMPACTS or event["country"] not in CURRENCIES:
            continue
        minutes = (event["dt"] - now).total_seconds() / 60
        if -ALERT_GRACE_MINUTES <= minutes <= ALERT_MINUTES_BEFORE:
            key = event_key(event)
            if key not in state["alerted"]:
                due.append((key, event, minutes))

    if not due:
        print("Nothing to alert.")
        save_state(state)
        return

    # one message per release time
    groups = {}
    for key, event, minutes in due:
        groups.setdefault(event["dt"], []).append((key, event, minutes))

    for when, items in groups.items():
        minutes = items[0][2]
        top = "High" if any(e["impact"] == "High" for _, e, _ in items) else "Medium"
        label = f"{top}-impact news"
        if minutes >= 1:
            heading = f'⏰ {label} in {int(round(minutes))} min · {when.strftime("%H:%M")} SAST'
        else:
            heading = f'⏰ {label} releasing now · {when.strftime("%H:%M")} SAST'
        embed = {
            "title": heading,
            "description": "\n".join(line_for(e, show_time=False) for _, e, _ in items),
            "color": COLOR[top],
            "footer": {"text": FOOTER},
        }
        if post_to_discord({"embeds": [embed]}):
            for key, event, _ in items:
                state["alerted"][key] = event["dt"].isoformat()
    save_state(state)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "digest":
        run_digest()
    elif mode == "alerts":
        run_alerts()
    else:
        print("Usage: python calendar_bot.py digest|alerts")
        sys.exit(1)


if __name__ == "__main__":
    main()
#!/usr/bin/env python3
"""Nexus_Investment economic calendar bot.

Modes
  python calendar_bot.py digest   -> posts today's events (morning list, SAST)
  python calendar_bot.py alerts   -> posts events that are about to release

Data: public Forex Factory weekly JSON feed (no key needed).
Only uses the Python standard library, so there is nothing to install.
Educational information only. Not financial advice.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# ======================= SETTINGS (edit these) =======================
TZ = ZoneInfo("Africa/Johannesburg")  # SAST, UTC+2
CURRENCIES = {"USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD"}
ALERT_IMPACTS = {"High"}                # which events get a "coming up" alert
DIGEST_IMPACTS = {"High", "Medium"}     # which events go in the morning list
ALERT_MINUTES_BEFORE = 15               # alert window: up to 15 min before
ALERT_GRACE_MINUTES = 5                 # still post if the run is up to 5 min late
FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
STATE_FILE = "state.json"
BOT_NAME = "Nexus_Investment Calendar"
FOOTER = "Times in SAST (UTC+2). Educational information only, not financial advice."
# =====================================================================

ICON = {"High": "🔴", "Medium": "🟠", "Low": "🟡"}
COLOR = {"High": 0xE74C3C, "Medium": 0xE67E22, "Low": 0xF1C40F}
USER_AGENT = "NexusInvestmentCalendarBot/1.0"


def now_local():
    """Current time in SAST. NOW_OVERRIDE (ISO) is only used for testing."""
    override = os.environ.get("NOW_OVERRIDE")
    if override:
        return datetime.fromisoformat(override).astimezone(TZ)
    return datetime.now(TZ)


def http_get_json(url):
    last_error = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_error = exc
            time.sleep(5 * (attempt + 1))
    print(f"Could not fetch the calendar feed: {last_error}")
    return None


def fetch_events():
    feed_file = os.environ.get("FEED_FILE")  # for testing with a local file
    if feed_file:
        with open(feed_file, encoding="utf-8") as fh:
            raw = json.load(fh)
    else:
        raw = http_get_json(FEED_URL)
    if not isinstance(raw, list):
        return []
    events = []
    for item in raw:
        try:
            when = datetime.fromisoformat(str(item["date"]).replace("Z", "+00:00"))
            if when.tzinfo is None:
                continue
            events.append(
                {
                    "dt": when.astimezone(TZ),
                    "title": str(item.get("title", "")).strip(),
                    "country": str(item.get("country", "")).strip().upper(),
                    "impact": str(item.get("impact", "")).strip().title(),
                    "forecast": str(item.get("forecast", "") or "").strip(),
                    "previous": str(item.get("previous", "") or "").strip(),
                }
            )
        except (KeyError, ValueError):
            continue
    events.sort(key=lambda e: e["dt"])
    return events


def event_key(event):
    return f'{event["dt"].isoformat()}|{event["country"]}|{event["title"]}'


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            state = json.load(fh)
    except (FileNotFoundError, ValueError):
        state = {}
    state.setdefault("alerted", {})
    state.setdefault("digest_date", "")
    return state


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)


def post_to_discord(payload):
    payload = dict(payload, username=BOT_NAME)
    if os.environ.get("DRY_RUN"):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return True
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        print("No DISCORD_WEBHOOK_URL set. Add it as a repository secret.")
        return False
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20):
            return True
    except urllib.error.HTTPError as exc:
        print(f"Discord rejected the message: HTTP {exc.code}")
    except urllib.error.URLError as exc:
        print(f"Could not reach Discord: {exc}")
    return False


def line_for(event, show_time=True):
    icon = ICON.get(event["impact"], "⚪")
    when = f'**{event["dt"].strftime("%H:%M")}** · ' if show_time else ""
    forecast = event["forecast"] or "-"
    previous = event["previous"] or "-"
    return (
        f'{icon} {when}{event["country"]} · {event["title"]}\n'
        f"   Forecast: {forecast} · Previous: {previous}"
    )


def run_digest():
    state = load_state()
    now = now_local()
    today = now.date().isoformat()
    if state["digest_date"] == today and not os.environ.get("FORCE"):
        print("Today's digest was already posted.")
        return

    events = [
        e
        for e in fetch_events()
        if e["dt"].date() == now.date()
        and e["impact"] in DIGEST_IMPACTS
        and e["country"] in CURRENCIES
    ]
    title = f'📅 Economic calendar · {now.strftime("%a %d %b %Y")}'
    if events:
        description = "\n".join(line_for(e) for e in events)
    else:
        description = "No high or medium impact events today for the tracked currencies."
    embed = {
        "title": title,
        "description": description[:4000],
        "color": 0x3498DB,
        "footer": {"text": FOOTER},
    }
    if post_to_discord({"embeds": [embed]}):
        state["digest_date"] = today
        save_state(state)


def run_alerts():
    state = load_state()
    now = now_local()

    # forget old keys (events more than 2 days in the past)
    cutoff = now - timedelta(days=2)
    state["alerted"] = {
        k: v for k, v in state["alerted"].items() if datetime.fromisoformat(v) > cutoff
    }

    due = []
    for event in fetch_events():
        if event["impact"] not in ALERT_IMPACTS or event["country"] not in CURRENCIES:
            continue
        minutes = (event["dt"] - now).total_seconds() / 60
        if -ALERT_GRACE_MINUTES <= minutes <= ALERT_MINUTES_BEFORE:
            key = event_key(event)
            if key not in state["alerted"]:
                due.append((key, event, minutes))

    if not due:
        print("Nothing to alert.")
        save_state(state)
        return

    # one message per release time
    groups = {}
    for key, event, minutes in due:
        groups.setdefault(event["dt"], []).append((key, event, minutes))

    for when, items in groups.items():
        minutes = items[0][2]
        if minutes >= 1:
            heading = f'⏰ High-impact news in {int(round(minutes))} min · {when.strftime("%H:%M")} SAST'
        else:
            heading = f'⏰ High-impact news releasing now · {when.strftime("%H:%M")} SAST'
        embed = {
            "title": heading,
            "description": "\n".join(line_for(e, show_time=False) for _, e, _ in items),
            "color": COLOR["High"],
            "footer": {"text": FOOTER},
        }
        if post_to_discord({"embeds": [embed]}):
            for key, event, _ in items:
                state["alerted"][key] = event["dt"].isoformat()
    save_state(state)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "digest":
        run_digest()
    elif mode == "alerts":
        run_alerts()
    else:
        print("Usage: python calendar_bot.py digest|alerts")
        sys.exit(1)


if __name__ == "__main__":
    main()
