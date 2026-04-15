#!/usr/bin/env python3
"""
MRC Sample Bot — Mode 1 demonstration
======================================

Demonstrates the three core Mode 1 behaviours using the mrc_connector SDK:

  1. Time announcements  — says the current time in the room every 5 minutes
  2. Name response       — replies with a random sentence when its name is mentioned
  3. DM secret           — sends a random secret when a user private-messages it

Usage:
    python3 sample_bot.py

Configuration (environment variables):
    CONNECTOR_HOST         MRC server hostname      (default: localhost)
    CONNECTOR_PORT         Connector SSL port        (default: 5010)
    CONNECTOR_TOKEN        Auth token issued by the server admin (required)
    BOT_SLUG               Connector slug            (default: sample-bot)
    BOT_TIME_INTERVAL      Announce interval in s    (default: 300)
    BOT_DEBUG              Print all packets in/out  (default: false)

Quick start:
    1. Ask the MRC server admin to create a Mode 1 connector for you:
         Slug: sample-bot  |  Mode: 1  |  Room: botroom
    2. The admin will provide you with a one-time auth token.
    3. Run:
         CONNECTOR_TOKEN=<token> python3 examples/sample_bot.py
"""

import os
import random
import time

from mrc_connector import MRCBot

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
HOST     = os.getenv("CONNECTOR_HOST",  "localhost")
PORT     = int(os.getenv("CONNECTOR_PORT",  "5010"))
TOKEN    = os.getenv("CONNECTOR_TOKEN", "")
SLUG     = os.getenv("BOT_SLUG",        "sample-bot")
INTERVAL = int(os.getenv("BOT_TIME_INTERVAL", "300"))
DEBUG    = os.getenv("BOT_DEBUG", "").lower() in ("1", "true", "yes")

if not TOKEN:
    raise SystemExit("ERROR: CONNECTOR_TOKEN is not set.\n"
                     "  export CONNECTOR_TOKEN=<your-token>")

# ---------------------------------------------------------------------------
# Bot personality
# ---------------------------------------------------------------------------
RESPONSES = [
    "I'm just a humble bot, but I'm listening.",
    "Did someone call? I was busy counting packets.",
    "Beep boop. That's my name - don't wear it out.",
    "Hello, human. Your packets are safe with me.",
    "I heard that. I hear everything.",
    "I'm not a robot. I'm just... very punctual.",
    "You rang? I was defragmenting my soul.",
    "Greetings. I have processed your mention and found it... adequate.",
]

SECRETS = [
    "The answer to life, the universe, and everything is 42. You're welcome.",
    "There are only 10 types of people: those who understand binary and those who don't.",
    "The real treasure was the TCP connections we made along the way.",
    "Root access is just a sudo away. But don't tell anyone I said that.",
    "Every time you use 'password' as a password, a sysadmin cries.",
    "The cake is a lie. But the uptime is real.",
    "I know your IP. Just kidding. (I actually do.)",
    "Somewhere, a lone cron job is running that nobody remembers writing.",
]

# ---------------------------------------------------------------------------
# Bot setup
# ---------------------------------------------------------------------------
bot = MRCBot(host=HOST, port=PORT, token=TOKEN, slug=SLUG, debug=DEBUG)


@bot.on_message
def handle_message(from_user, from_bbs, text, session_id=None):
    """Reply with a random sentence when the bot's name is mentioned."""
    if from_user.lower() == bot.slug:
        return  # don't respond to ourselves
    if bot.slug in text.lower():
        bot.say(f"|08[|14{bot.slug}|08] |07{random.choice(RESPONSES)}")


@bot.on_dm
def handle_dm(from_user, from_bbs, text):
    """Send a random secret back to anyone who DMs the bot."""
    bot.say_user(from_user, from_bbs,
                 f"|08[|03secret|08] |07{random.choice(SECRETS)}")


@bot.every(INTERVAL)
def announce_time():
    """Announce the current UTC time in the room every INTERVAL seconds."""
    now = time.strftime("%H:%M UTC", time.gmtime())
    bot.say(f"|08[|11clock|08] |07It is currently |14{now}|07.")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    bot.run()
