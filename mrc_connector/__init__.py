"""
mrc_connector — MRC Connector client SDK for Mode 1 and Mode 2 connectors.

Quick start::

    from mrc_connector import MRCBot, PERM_TOPIC

    bot = MRCBot(host="localhost", port=5010, token="...", slug="my-bot")

    @bot.on_message
    def on_msg(from_user, from_bbs, text):
        if "my-bot" in text.lower():
            bot.say("Hello!")

    bot.run()
"""

from mrc_connector.bot import MRCBot
from mrc_connector.protocol import (
    PERM_TOPIC, PERM_KICK, PERM_BROADCAST,
    PERM_PM_SEND, PERM_PM_RECV, PERM_RECV_BCAST,
    SDK_VERSION,
)

__all__ = [
    "MRCBot",
    "PERM_TOPIC",
    "PERM_KICK",
    "PERM_BROADCAST",
    "PERM_PM_SEND",
    "PERM_PM_RECV",
    "PERM_RECV_BCAST",
    "SDK_VERSION",
]
