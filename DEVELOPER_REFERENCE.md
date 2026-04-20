# MRC Connector Developer Guide

MRC connectors let you build services that integrate directly into the MRC
chat network.  Your code connects to the MRC server over TLS, authenticates
with a token provided by the MRC admin, and then sends and receives events
in real time.

Two modes are available for connector development:

| Mode | Name | What it does |
|------|------|-------------|
| 1 | **Bot** | A participant in a room. Receives messages and can reply. |
| 2 | **App Room** | Controls a whole room. Each user gets a private, independent session. |

---

## Version History

| Version | Date | Summary |
|---------|------|---------|
| **1.1** | 2026-04-20 | User metadata on packets (`termsize`, `cols`, `rows`, `pagelength`, `away`, `display`, `trusted`, `ssl`, `capabilities`). SDK signature-aware dispatch and `bot.get_user_meta()` cache. |
| **1.0** | -          | Initial release. |

Full details in **[CHANGELOG.md](CHANGELOG.md)**.

---

## Getting Started

### What you need

Visit **[relaychat.net/ecosystem](https://www.relaychat.net/ecosystem)** to
request a connector token.  Once approved, you will receive:

- An **auth token** (keep it secret)
- The connector **slug** (machine/slug identifier, e.g. `trivia-bot`) — max 30 characters
- The **room** the connector is assigned to
- The **server host** and **connector port** (default `5010`)
- The **mode** (1 or 2)
- Any **permissions** granted beyond the default (see [Permissions](#permissions))

> **Please be a good citizen.** MRC is a community built on trust. Connectors
> that spam, flood, harvest data, or degrade the experience for others will
> have their tokens revoked. Use common sense, respect other users, and build
> things that make MRC better for everyone.

### The `mrc_connector` package

The MRC admin can supply the `mrc_connector` Python package — a stdlib-only
client that handles TLS, auth, PING/PONG, reconnection, and event dispatch.
Place the `mrc_connector/` directory alongside your script:

```
my-bot/
├── mrc_connector/       ← provided by the MRC admin
│   ├── __init__.py
│   ├── bot.py
│   └── protocol.py
└── my_bot.py
```

Import it:

```python
from mrc_connector import MRCBot
```

> If you prefer to implement the protocol yourself (Node.js, Go, etc.) see
> [Raw Protocol](#raw-protocol) at the end of this document.

---

## Mode 1 — Bot in a Room

The bot joins its assigned room as a named participant.  It receives events
for that room and can speak, send private messages, and (with permissions)
change the topic or broadcast.

### Minimal example

```python
import os
from mrc_connector import MRCBot

bot = MRCBot(
    host  = os.getenv("CONNECTOR_HOST", "localhost"),
    port  = int(os.getenv("CONNECTOR_PORT", "5010")),
    token = os.environ["CONNECTOR_TOKEN"],
    slug  = "echo-bot",
)

@bot.on_message
def on_msg(from_user, from_bbs, text, session_id=None):
    if bot.slug in text.lower():
        bot.say(f"You called, {from_user}?")

bot.run()   # blocks; reconnects automatically
```

Run it:

```
CONNECTOR_TOKEN=<your-token> python3 my_bot.py
```

### `MRCBot` constructor

```python
MRCBot(
    host            = "localhost",   # MRC server hostname or IP
    port            = 5010,          # connector SSL port
    token           = "...",         # auth token from the admin
    slug            = "my-bot",      # must match the slug on the server (max 30 chars)
    reconnect       = True,          # auto-reconnect on disconnect
    reconnect_delay = 15,            # seconds between reconnect attempts
    debug           = False,         # print all packets sent/received
    verify_tls      = True,          # verify SSL certificate (set False for self-signed dev certs)
)
```

**Optional: display name**

By default the server uses the slug as the bot's visible name (always
lowercase).  Set `display_name` before calling `run()` to override it:

```python
bot.display_name = "MyBot"   # shown in /chatters and room listings (max 30 chars)
```

This is sent in the AUTH packet and stored for the lifetime of the
connection.  The slug must still match what is on the server.

After a successful `AUTH_OK` these attributes are populated:

| Attribute | Type | Description |
|-----------|------|-------------|
| `bot.room` | `str` | Assigned room name |
| `bot.perms` | `list[str]` | Granted permissions |
| `bot.slug` | `str` | This connector's slug |

### Event handlers

Register handlers with decorators.  All handlers are optional. Every
keyword argument below is optional - declare only what you need and the
SDK (v1.1+) filters its call to match your signature.

```python
@bot.on_message
def _(from_user: str, from_bbs: str, text: str, session_id: str = None,
      # user metadata (see "User metadata")
      termsize=None, cols=None, rows=None, pagelength=0, away=False):
    """A message was sent in the room."""

@bot.on_join
def _(user: str, bbs: str, session_id: str = None, catchup: bool = False,
      # user metadata
      display=None, trusted=None, capabilities=None, ssl=None,
      termsize=None, cols=None, rows=None, pagelength=0, away=False):
    """A user joined the room.

    catchup=True when the server is replaying users who were already in the
    room when the bot connected — typically used to skip a welcome message.

    trusted: True = user has REGISTERED and IDENTIFIED (MRC Trust);
    False = user is not trusted. Always set on new JOINs (v1.1+). Older
    server versions may omit it (None) - treat None as False for safety.
    """

@bot.on_part
def _(user: str, bbs: str, session_id: str = None):
    """A user left the room."""

@bot.on_dm
def _(from_user: str, from_bbs: str, text: str,
      termsize=None, cols=None, rows=None, pagelength=0, away=False):
    """A user sent a private message directly to this connector.
    Requires PM_RECV permission."""

@bot.on_topic
def _(topic: str, set_by: str):
    """The room topic changed."""

@bot.on_broadcast
def _(from_user: str, from_bbs: str, from_room: str, text: str,
      termsize=None, cols=None, rows=None, pagelength=0, away=False):
    """A server-wide broadcast was sent by a user or another connector.
    Requires RECV_BROADCAST permission."""

@bot.on_error
def _(code: str, reason: str):
    """The server returned an error for a previous command."""
```

The `session_id` parameter is only populated in Mode 2.  In Mode 1 it is
always `None`. See [User metadata](#user-metadata) for the meaning of the
terminal / presence kwargs and the `bot.get_user_meta()` cache.

### Send methods

```python
bot.say(text)                        # speak in the room as the bot
bot.say_user(user, bbs, text)        # private message to a user in the connector's room
bot.send_lines(user, bbs, lines)     # send multiple lines with pacing (see below)
bot.send_pm(user, bbs, text)         # PM to any user via MRC routing  [requires PM_SEND perm]
bot.kick(user, bbs, reason="")       # remove a user from the room  [requires KICK perm]
bot.set_topic(topic)                 # change room topic  [requires TOPIC perm]
bot.broadcast(text)                  # server-wide broadcast  [requires BROADCAST perm]
bot.set_scores(title, columns, records)  # publish score table (see Scores section)
bot.clear_scores()                   # remove the connector's score table
bot.has_perm(perm)                   # True/False permission check
```

`say_user` requires the target user to be currently in the connector's room.
`send_pm` routes through the normal MRC PM path, including to users on
federated servers — use this when you need to reach users outside the room
(e.g. notifying a player who just left).

**`send_lines`** sends a list of text lines with a small delay (50ms) between
each line when there are more than 5 lines.  This prevents flooding the BBS
client with too many messages at once, which can cause disconnects.

```python
# Good — paced delivery
lines = open("welcome.txt").readlines()
bot.send_lines(user, bbs, lines)

# Bad — can flood the client with 30+ messages in under a second
for line in lines:
    bot.say_user(user, bbs, line)
```

**Always use `send_lines`** when sending multi-line content such as help text,
ASCII art, leaderboards, or intro screens.

**Keep lines under 70 visible characters.** MCI codes (`|XX`) do not
count toward the limit. Many BBS clients run on legacy terminals that
wrap or truncate longer lines. Splitting across two `say_user()` calls
is always better than one long line.

All `text` arguments accept **MCI color codes** (`|XX`) — see
[MCI Color Codes](#mci-color-codes).

### Periodic tasks

```python
@bot.every(300)          # call every 300 seconds
def tick():
    bot.say("|08[clock] |07It is time.")
```

### Stopping

```python
bot.stop()    # send QUIT and close cleanly
```

`run()` returns after stop.  Call it from another thread to shut down
while the bot is running.

---

## Mode 2 — App Room

The connector owns the entire room.  Every user who enters gets a private
`session_id` that uniquely identifies their visit.  The bot decides what
each user sees — it can broadcast to everyone with `say()` or deliver
private output with `say_user()`.

This is the right mode for interactive games, wizards, menus, or any
experience where each user gets personalised, independent output.

### Connector configuration (ask your MRC admin)

The MRC admin configures Mode 2 connectors with a `config` JSON object
stored in the dashboard.  The fields that affect your bot's behaviour:

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `echo` | bool | `true` | Whether user messages are echoed to the room. Set `false` for fully private sessions; `true` for rooms where chat should be visible. |
| `max_users` | int | `0` | Max simultaneous users (0 = unlimited). |
| `cmd_prefix` | string | `""` | When set (e.g. `"."`), messages that start with this prefix are **suppressed** — not echoed to other users. The MSG event is still delivered to your bot. Use this so bot commands are invisible to other players. |
| `mrc_trust` | string | `"none"` | MRC Trust enforcement. `"none"` = open to all; `"soft"` = server passes `trusted` flag in JOIN, bot decides; `"hard"` = untrusted users are denied entry and bounced to lobby. |

Example config for a game room with MRC Trust soft enforcement:

```json
{
  "echo": true,
  "max_users": 20,
  "cmd_prefix": ".",
  "mrc_trust": "soft"
}
```

Every JOIN event includes a `trusted` boolean (v1.1+). With `mrc_trust=soft`
the bot decides what to allow — for example, let anyone watch but only let
trusted users play:

```python
@bot.on_join
def on_join(user, bbs, session_id=None, catchup=False, trusted=None):
    if catchup:
        return
    if trusted is False:
        bot.say_user(user, bbs,
            "You can watch the game, but you need MRC Trust to play. "
            "Type /TRUST INFO at your BBS for more details.")
    else:
        bot.say_user(user, bbs, "Welcome! Type .play to start a game.")
```

With `mrc_trust=hard` the server rejects untrusted users before they reach
your bot — no code changes required.

### Key differences from Mode 1

- `on_join` / `on_message` / `on_part` receive a `session_id` that
  uniquely identifies a user's current room visit.
- `on_join` also receives `catchup=True` for users replayed at bot startup,
  and `trusted=True/False` on every join (v1.1+).
- Use `bot.say_user(user, bbs, text)` to deliver output to a specific user.
- `bot.say(text)` broadcasts to the whole room.
- Per-user state can be persisted on the server with `bot.set_session_state`.
- `bot.get_sessions()` queries the server for all currently active user sessions.

### Stripping the handle decoration

MRC clients prepend a handle decoration to the text of messages they send.
The decoration format varies by client but always ends at the first space, so
strip it by splitting on the first space:

```python
def strip_handle(text: str) -> str:
    """Remove the leading handle decoration from a Mode 2 message."""
    sp = text.find(' ')
    return text[sp + 1:].strip() if sp >= 0 else text.strip()
```

If you also want to handle the `<handle> ` bracket style used by some
clients (way less reliable):

```python
def strip_handle(text: str, user: str) -> str:
    prefix = f"<{user}> "
    if text.startswith(prefix):
        return text[len(prefix):].strip()
    sp = text.find(' ')
    return text[sp + 1:].strip() if sp >= 0 else text.strip()
```

### Example — number guessing game

```python
import os, random
from mrc_connector import MRCBot

bot   = MRCBot(host=os.getenv("CONNECTOR_HOST", "localhost"),
               port=int(os.getenv("CONNECTOR_PORT", "5010")),
               token=os.environ["CONNECTOR_TOKEN"],
               slug="guess-bot")
games = {}   # session_id -> {"target": int, "attempts": int}


def strip_handle(text):
    sp = text.find(' ')
    return text[sp + 1:].strip() if sp >= 0 else text.strip()


@bot.on_join
def joined(user, bbs, session_id=None, catchup=False, trusted=None):
    if catchup:
        return   # user was already here before the bot connected
    games[session_id] = {"target": random.randint(1, 100), "attempts": 0}
    bot.say_user(user, bbs, "|11Guess a number between |151|11 and |15100|11.")


@bot.on_message
def msg(from_user, from_bbs, text, session_id=None):
    game = games.get(session_id)
    if not game:
        return
    raw = strip_handle(text)
    try:
        guess = int(raw)
    except ValueError:
        bot.say_user(from_user, from_bbs, "Type a number.")
        return
    game["attempts"] += 1
    if guess < game["target"]:
        bot.say_user(from_user, from_bbs, "|14Too low.")
    elif guess > game["target"]:
        bot.say_user(from_user, from_bbs, "|12Too high.")
    else:
        bot.say_user(from_user, from_bbs,
            f"|10Correct! |07{game['attempts']} guess(es).")
        games.pop(session_id, None)


@bot.on_part
def parted(user, bbs, session_id=None):
    games.pop(session_id, None)


bot.run()
```

### Session state

Persist arbitrary JSON state per user on the server.  The server survives
bot restarts; state is cleared when the user leaves the room.

```python
# Save
bot.set_session_state(user, bbs, {"score": 42, "level": 3})

# Read — request all sessions, receive in on_sessions
bot.get_sessions(ref="myref")

@bot.on_sessions
def _(sessions: list, ref: str = None):
    for s in sessions:
        print(s["user"], s["bbs"], s["state"], s["session_id"])
```

Each session dict contains:

| Key | Type | Description |
|-----|------|-------------|
| `session_id` | `str` | Unique ID for this room visit |
| `user` | `str` | MRC handle |
| `bbs` | `str` | Home BBS tag |
| `joined_at` | `int` | Unix timestamp of join |
| `last_active` | `int` | Unix timestamp of last message |
| `state` | `dict` | JSON state last saved with `set_session_state` |

---

## MCI Color Codes

Use `|XX` codes in any text sent with `say()` or `say_user()`.

### Foreground colors

| Code | Color | Code | Color |
|------|-------|------|-------|
| `\|00` | Black | `\|08` | Dark gray |
| `\|01` | Blue | `\|09` | Bright blue |
| `\|02` | Green | `\|10` | Bright green |
| `\|03` | Cyan | `\|11` | Bright cyan |
| `\|04` | Red (dark) | `\|12` | Bright red |
| `\|05` | Magenta | `\|13` | Bright magenta |
| `\|06` | Yellow (dark) | `\|14` | Bright yellow |
| `\|07` | White (default) | `\|15` | Bright white |

### Background colors

| Code | Background | Code | Background |
|------|------------|------|------------|
| `\|16` | Black (default) | `\|20` | Red |
| `\|17` | Blue | `\|21` | Magenta |
| `\|18` | Green | `\|22` | Yellow |
| `\|19` | Cyan | `\|23` | White |

Combine foreground and background codes.  Always reset with `|16|07` (black
background, white foreground) when done:

```python
bot.say("|14Warning: |07something happened.")
bot.say_user(user, bbs, "|10Connected. |07Type |11.help|07 for commands.")

# Green background, bright white text, then reset
bot.say_user(user, bbs, "|18|15 Your turn |16|07")
```

---

## Permissions

A connector has no special permissions by default beyond speaking in its
room (`SAY`) and receiving `MSG`, `JOIN`, and `PART` events.

Ask the MRC admin to grant additional permissions if needed:

| Permission | Unlocks |
|------------|---------|
| `TOPIC` | `bot.set_topic(topic)` — change the room topic |
| `KICK` | `bot.kick(user, bbs, reason)` — remove a user from the room |
| `BROADCAST` | `bot.broadcast(text)` — send a message to all rooms |
| `PM_SEND` | `bot.send_pm(user, bbs, text)` — PM any user via MRC routing, including federated users |
| `PM_RECV` | Receive `on_dm` events — private messages sent to this connector's slug |
| `RECV_BROADCAST` | Receive `on_broadcast` events — server-wide broadcasts from users or other connectors |

Check at runtime with:

```python
if bot.has_perm("TOPIC"):
    bot.set_topic("Now playing: ...")
```

---

## Scores

Connectors can publish a leaderboard or score table that users can view with
the `!games scores <slug>` BBS helper command.  The table is stored on the
server under the connector's slug and persists between restarts.

### Submitting scores

```python
bot.set_scores(
    title="|15MaRCus Poker - All-Time Chips|07",
    columns=[
        {"header": "|14Player|07", "width": 20},
        {"header": "Wins",         "width": 4},
        {"header": "|11Chips|07",  "width": 12},
    ],
    records=[
        ["|14Stackfault|07", "42", "|1198,400|07"],
        ["OtherUser",        "17", "54,200"],
    ],
)
```

Each call **replaces** the previous submission — always send the full table.

### Clearing scores

```python
bot.clear_scores()
```

Removes the table from the server.  Useful for a developer reset or when the
connector resets its state.  Do **not** call this on normal shutdown — scores
persist intentionally while the connector is offline.

### Validation rules

| Field | Constraint |
|-------|-----------|
| `title` | Raw chars (including MCI) <= 140; visible chars <= 70 |
| `columns` | 1-4 column dicts, each with `header` (str) and `width` (int > 0) |
| Column widths | `sum(widths) + (ncols - 1)` <= 70 (separators included) |
| `column.header` | Visible chars <= column `width`; max 2 MCI codes |
| `records` | 0-15 rows; each row is a list of exactly `ncols` strings |
| Cell value | Visible chars are **cropped** to column `width` by the server; max 2 MCI codes |

MCI codes count as `|XX` (3 chars each) toward the raw character limit but
**not** toward the visible character count.

The server sends an `ERROR` packet if validation fails.  The connector
continues running — fix the payload and resubmit.

### Making the connector visible in `!games`

Enable the **"Visible in !games"** toggle in the connector's dashboard
configuration.  The connector will then appear in `!games list` with its
online/offline status and a flag indicating whether scores are available.

### `!games` commands

| Command | Description |
|---------|-------------|
| `!games` | List all visible connectors (name, room, online status, scores yes/no) |
| `!games list` | Same as above |
| `!games scores <slug>` | Display the score table for the given connector slug |
| `!games help` | Show usage |

---

## Raw Protocol

If you are not using Python you can implement the protocol directly.  Every
message is a single JSON object followed by a newline (`\n`).  The
connection must use TLS (TLS 1.2 or newer).

### Connection handshake

```
Server → you   {"type":"HELLO","server":"MRC-PROD","version":"1.0"}
You → server   {"type":"AUTH","token":"<your-token>"}
            OR {"type":"AUTH","token":"<your-token>","display_name":"MyBot"}
Server → you   {"type":"AUTH_OK","connector":"my-bot","mode":1,"room":"lobby","perms":[]}
            OR {"type":"AUTH_FAIL","reason":"Invalid token"}
```

The optional `display_name` field in `AUTH` overrides the slug as the
connector's visible name in `/chatters` and room listings.  Both the
slug and `display_name` are limited to 30 characters (the MRC username
length limit).  The slug must still match what is registered on the server.

### Keepalive

The server sends `PING` when your connection is idle.  Reply with `PONG`
or you will be disconnected.

```json
{"type":"PING","ts":1712345700}
{"type":"PONG","ts":1712345700}
```

You can also send `HEARTBEAT` at any time; the server replies `OK`.  This
keeps your connector visible in room listings during quiet periods.

```json
{"type":"HEARTBEAT","ts":1712345700}
{"type":"OK"}
```

### Packets the server sends you

| Type | Fields | When |
|------|--------|------|
| `HELLO` | `server`, `version` | Immediately on connect |
| `AUTH_OK` | `connector`, `mode`, `room`, `perms[]` | Auth accepted |
| `AUTH_FAIL` | `reason` | Auth rejected; connection will close |
| `MSG` | `from_user`, `from_bbs`, `room`, `text`, `ts` [, `session_id`] [+ [user metadata](#user-metadata)] | Someone spoke in the room |
| `JOIN` | `user`, `bbs`, `room`, `ts` [, `session_id`] [, `catchup`] [+ [user metadata](#user-metadata)] | Someone joined the room |
| `PART` | `user`, `bbs`, `room`, `ts` [, `session_id`] | Someone left the room |
| `PM` | `from_user`, `from_bbs`, `text`, `ts` [+ [user metadata](#user-metadata)] | Private message to this connector [requires `PM_RECV`] |
| `BROADCAST` | `from_user`, `from_bbs`, `from_room`, `text`, `ts` [+ [user metadata](#user-metadata)] | Server-wide broadcast [requires `RECV_BROADCAST`] |
| `TOPIC` | `room`, `topic`, `set_by`, `ts` | Room topic changed |
| `SESSIONS` | `sessions[]` [, `ref`] | Response to `GET_SESSIONS` |
| `PING` | `ts` | Server keepalive |
| `OK` | [`ref`] | Command acknowledged |
| `ERROR` | `code`, `reason` [, `ref`] | Command failed |

`session_id` is only present in Mode 2 events and identifies the user's
current room visit.

`catchup` (bool, default false) is set on `JOIN` events replayed for users
already in the room when the bot connected.  Skip welcome messages for these.

The `MSG` text in Mode 2 includes a handle decoration (e.g. `<handle> .cmd`);
strip it before parsing (see [Stripping the handle decoration](#stripping-the-handle-decoration)).

### User metadata

> **New in v1.1.** Ride-along fields describing the originating user and
> their client. Use them to format output for the user's terminal, highlight
> trusted players, or gate features by client capability.

| Field | Type | On packets | Meaning |
|-------|------|-----------|---------|
| `termsize` | string | MSG, JOIN, PM, BROADCAST | Raw terminal size reported by the client, e.g. `"132x37"`. |
| `cols` | int | MSG, JOIN, PM, BROADCAST | Parsed column count (width). |
| `rows` | int | MSG, JOIN, PM, BROADCAST | Parsed row count (height). |
| `pagelength` | int | MSG, JOIN, PM, BROADCAST | *Reserved for future expansion.* Total rows available for chat line output in the user's client (content area, not total terminal rows). Returns `0` until MRC clients begin reporting it. |
| `away` | int | MSG, JOIN, PM, BROADCAST | `1` when the user is marked AFK. Absent when active. |
| `display` | string | JOIN only | Original-case handle (the `user` field is usually uppercase). |
| `trusted` | bool | JOIN only | `true` if the user has MRC Trust (REGISTERED + IDENTIFIED). Always present on JOIN. |
| `capabilities` | string | JOIN only | *Reserved for future expansion.* Comma-separated capability flags reported by the client BBS. Canonical list TBD - do not rely on specific values yet. |
| `ssl` | bool | JOIN only | `true` if the user's BBS is connected to MRC over TLS. |

All fields are optional - absent when the server does not have a value.
Session-static fields (`display`, `trusted`, `capabilities`, `ssl`) are
delivered on JOIN only; cache them per user if you need them later. Dynamic
fields (`termsize`, `cols`, `rows`, `away`) are sent on every user-originated
packet so you always see the current value.

**Python SDK** (`mrc_connector` v1.1+): every metadata field is forwarded
to your handlers as a keyword argument. Declare only the fields you care
about - the SDK filters its call to match your signature, so older
handlers stay compatible without changes.

```python
@bot.on_message
def _(from_user, from_bbs, text, session_id=None,
      cols=None, pagelength=0, away=False):
    if away:
        return                          # skip: user is AFK
    width = cols or 70
    bot.say_user(from_user, from_bbs, ("-" * min(width, 80)))

@bot.on_join
def _(user, bbs, session_id=None, catchup=False,
      display=None, trusted=False, ssl=False):
    if catchup:
        return
    badge = "|14*|07 " if trusted else ""
    name  = display or user
    bot.say(f"|07Welcome, {badge}{name}!")
```

Session-static fields (`display`, `trusted`, `capabilities`, `ssl`) only
arrive on JOIN. For later lookup, the SDK caches them per user:

```python
meta = bot.get_user_meta(user, bbs)     # -> dict or None
if meta and meta.get("trusted"):
    ...
```

The cache is refreshed on every user-originated packet and evicted on PART.

### Packets you send to the server

| Type | Required fields | Optional | Description |
|------|----------------|----------|-------------|
| `AUTH` | `token` | `display_name` | Must be the first packet after `HELLO` |
| `SAY` | `text` | `ref` | Speak in the room |
| `SAY_USER` | `user`, `bbs`, `text` | `ref` | Private message to a user in the connector's room |
| `PM_SEND` | `user`, `bbs`, `text` | `ref` | PM any user via MRC routing [PM_SEND perm] |
| `KICK` | `user`, `bbs` | `reason`, `ref` | Remove a user from the room [KICK perm] |
| `TOPIC_SET` | `topic` | `ref` | Set room topic [TOPIC perm] |
| `BROADCAST` | `text` | `ref` | Server-wide broadcast [BROADCAST perm] |
| `GET_SESSIONS` | | `ref` | Request active session list [Mode 2] |
| `SESSION_STATE` | `user`, `bbs`, `state` | `ref` | Save per-user JSON state [Mode 2] |
| `PONG` | `ts` | | Reply to server PING |
| `HEARTBEAT` | `ts` | | Client-initiated keepalive |
| `QUIT` | | `reason` | Graceful disconnect |

The optional `ref` field is echoed back in the corresponding `OK` or `ERROR`
response so you can correlate replies to commands.

### Error codes

| Code | Meaning |
|------|---------|
| `AUTH_REQUIRED` | Command sent before `AUTH` completed |
| `PERM_DENIED` | Permission not granted for this connector |
| `RATE_LIMIT` | Too many `SAY` packets in a short window |
| `UNKNOWN_USER` | Target user not found |
| `BAD_PACKET` | Malformed JSON or missing required field |
| `INTERNAL` | Server-side error |
