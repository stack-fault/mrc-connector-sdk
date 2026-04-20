"""
MRC Connector Protocol — wire constants and packet helpers.
"""

import json

# SDK version — increment when the SDK is updated
SDK_VERSION = "1.1"

# Server -> Connector
PKT_HELLO     = "HELLO"
PKT_AUTH_OK   = "AUTH_OK"
PKT_AUTH_FAIL = "AUTH_FAIL"
PKT_MSG       = "MSG"
PKT_JOIN      = "JOIN"
PKT_PART      = "PART"
PKT_PM        = "PM"        # received when another user PMs the connector (requires PM_RECV perm)
PKT_BROADCAST = "BROADCAST" # received when a server-wide broadcast occurs (requires RECV_BROADCAST perm)
PKT_TOPIC     = "TOPIC"
PKT_PING      = "PING"
PKT_ERROR     = "ERROR"
PKT_OK        = "OK"

# Connector -> Server
PKT_AUTH          = "AUTH"
PKT_SAY           = "SAY"
PKT_SAY_USER      = "SAY_USER"
PKT_TOPIC_SET     = "TOPIC_SET"
PKT_BROADCAST     = "BROADCAST"   # send server-wide broadcast (requires BROADCAST perm)
PKT_KICK          = "KICK"        # kick a user from the room (requires KICK perm)
PKT_PONG          = "PONG"
PKT_HEARTBEAT     = "HEARTBEAT"
PKT_QUIT          = "QUIT"
# Mode 2 commands
PKT_GET_SESSIONS  = "GET_SESSIONS"
PKT_SESSION_STATE = "SESSION_STATE"
PKT_PM_SEND       = "PM_SEND"     # send PM via MRC routing layer (requires PM_SEND perm)
PKT_SCORES        = "SCORES"      # submit or clear the connector's score table

# Mode 2 server events
PKT_SESSIONS      = "SESSIONS"   # response to GET_SESSIONS

# Permission flags
PERM_TOPIC      = "TOPIC"
PERM_KICK       = "KICK"
PERM_BROADCAST  = "BROADCAST"
PERM_PM_SEND    = "PM_SEND"
PERM_PM_RECV    = "PM_RECV"
PERM_RECV_BCAST = "RECV_BROADCAST"


def encode(obj: dict) -> bytes:
    """Serialize a dict to a JSON line (UTF-8, newline terminated)."""
    return (json.dumps(obj, separators=(',', ':')) + '\n').encode('utf-8')


def decode(line: str) -> dict:
    """Parse a JSON line into a dict. Raises ValueError on bad JSON."""
    obj = json.loads(line.strip())
    if not isinstance(obj, dict):
        raise ValueError("Packet is not a JSON object")
    return obj
