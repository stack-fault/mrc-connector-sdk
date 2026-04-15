#./usr/bin/env python3
"""
Number Guessing Game — Mode 2 connector demo
=============================================

A Mode 2 "App Room" bot. When a user joins the room, they get their own
independent number-guessing game.

Each player:
  - Gets a secret number 1-100 on JOIN
  - Types guesses, receives personalised "too high / too low" feedback
  - Wins when they guess correctly; a new game starts automatically
  - Can type  .help  .hint  .score  .who  .start  .quit  at any time

Multiple players can be in the room simultaneously — they never see each
other's guesses or answers.  Regular chat (without a dot prefix) is visible
to everyone; dot-commands are swallowed by the server via cmd_prefix.

Configuration (environment variables):
    CONNECTOR_HOST   MRC server hostname   (default: localhost)
    CONNECTOR_PORT   Connector SSL port    (default: 5010)
    CONNECTOR_TOKEN  Auth token            (required)
    BOT_SLUG         Connector slug        (default: guess-bot)
    BOT_DEBUG        Print raw packets     (default: false)

Quick start:
    1. Ask the MRC admin to create a Mode 2 connector:
         Slug: guess-bot  |  Mode: 2  |  Room: games
         Config: {"echo": true, "max_users": 20, "cmd_prefix": "."}
       echo:true   — regular chat is visible to the room
       cmd_prefix  — dot-commands are swallowed (not echoed to others)
    2. The admin will provide a one-time auth token.
    3. Run:
         CONNECTOR_TOKEN=<token> python3 examples/guess_bot.py
"""

import os
import random
import time

from mrc_connector import MRCBot

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
HOST       = os.getenv("CONNECTOR_HOST",    "localhost")
PORT       = int(os.getenv("CONNECTOR_PORT", "5010"))
TOKEN      = os.getenv("CONNECTOR_TOKEN",   "")
SLUG       = os.getenv("BOT_SLUG",          "guess-bot")
DEBUG      = os.getenv("BOT_DEBUG",      "").lower() in ("1", "true", "yes")
VERIFY_TLS = os.getenv("CONNECTOR_VERIFY_TLS", "true").lower() not in ("0", "false", "no")

MIN_N, MAX_N = 1, 100

if not TOKEN:
    raise SystemExit("ERROR: CONNECTOR_TOKEN is not set.\n"
                     "  export CONNECTOR_TOKEN=<your-token>")

# ---------------------------------------------------------------------------
# In-memory game state keyed by session_id
# Each entry: {target, attempts, start_time, user, bbs, wins, total_attempts}
# ---------------------------------------------------------------------------
_games: dict[str, dict] = {}


def _new_game(session_id: str, user: str, bbs: str, carry: dict = None) -> dict:
    """Create (or reset) a game entry for a session."""
    wins          = carry["wins"] if carry else 0
    total_attempts = carry["total_attempts"] if carry else 0
    state = {
        "target":         random.randint(MIN_N, MAX_N),
        "attempts":       0,
        "start_time":     time.time(),
        "user":           user,
        "bbs":            bbs,
        "wins":           wins,
        "total_attempts": total_attempts,
    }
    _games[session_id] = state
    return state


def _strip_handle(text: str, user: str = "") -> str:
    """Strip the handle decoration that MRC clients prepend to message text.

    The decoration format varies by client but always ends at the first space,
    so splitting on the first space is the reliable approach.  The bracket
    style ('<handle> ') is also handled for clients that use it.
    """
    if user:
        prefix = f"<{user}> "
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    sp = text.find(' ')
    return text[sp + 1:].strip() if sp >= 0 else text.strip()


# ---------------------------------------------------------------------------
# MCI colour helpers
# ---------------------------------------------------------------------------
C_RESET  = "|07"
C_HEADER = "|11"   # bright cyan
C_GOOD   = "|10"   # bright green
C_BAD    = "|12"   # bright red
C_HINT   = "|14"   # bright yellow
C_INFO   = "|03"   # dark cyan
C_BOLD   = "|15"   # bright white
C_DIM    = "|08"   # dark grey


def _welcome(user: str, target_hint: str) -> str:
    return (
        f"{C_HEADER}+--[ Number Guessing Game ]--+{C_RESET}\n"
        f"  I'm thinking of a number between {C_BOLD}{MIN_N}{C_RESET} and {C_BOLD}{MAX_N}{C_RESET}.\n"
        f"  Type your guess, or {C_INFO}.help{C_RESET} for commands.\n"
        f"{C_HEADER}+----------------------------+{C_RESET}"
    )


def _fmt_attempts(n: int) -> str:
    return f"{C_BOLD}{n}{C_RESET} attempt{'s' if n != 1 else ''}"


# ---------------------------------------------------------------------------
# Bot setup
# ---------------------------------------------------------------------------
bot = MRCBot(host=HOST, port=PORT, token=TOKEN, slug=SLUG, debug=DEBUG, verify_tls=VERIFY_TLS)


@bot.on_join
def on_join(user: str, bbs: str, session_id: str = None, catchup: bool = False, trusted=None):
    """A user entered the room — start their game."""
    if not session_id:
        # Mode 1 fallback (shouldn't happen for mode 2)
        bot.say_user(user, bbs, f"{C_BAD}Error: no session ID — is this connector set to Mode 2?{C_RESET}")
        return

    state = _new_game(session_id, user, bbs)
    bot.say_user(user, bbs, _welcome(user, ""))
    bot.say_user(user, bbs,
        f"{C_DIM}(Your game is private - other players cannot see your guesses.){C_RESET}"
    )


@bot.on_message
def on_message(from_user: str, from_bbs: str, text: str, session_id: str = None):
    """Process a player's guess or command."""
    raw = _strip_handle(text, from_user)

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    if raw.startswith("."):
        cmd = raw.lower().split()[0]

        if cmd == ".help":
            bot.say_user(from_user, from_bbs, (
                f"{C_HEADER}Commands:{C_RESET}\n"
                f"  {C_INFO}<number>{C_RESET}  - Make a guess\n"
                f"  {C_INFO}.hint{C_RESET}     - Get a range hint\n"
                f"  {C_INFO}.score{C_RESET}    - Your stats this session\n"
                f"  {C_INFO}.who{C_RESET}      - Active players in this room\n"
                f"  {C_INFO}.start{C_RESET}    - Abandon current round and start a new one\n"
                f"  {C_INFO}.quit{C_RESET}     - End your game"
            ))
            return

        if cmd == ".score":
            state = _games.get(session_id)
            if state:
                bot.say_user(from_user, from_bbs, (
                    f"{C_HEADER}Your stats:{C_RESET} "
                    f"{C_BOLD}{state['wins']}{C_RESET} win(s), "
                    f"{state['attempts']} guess(es) this round, "
                    f"{state['total_attempts']} total"
                ))
            return

        if cmd == ".hint":
            state = _games.get(session_id)
            if not state:
                return
            t = state["target"]
            if t <= 25:
                zone = f"between {C_BOLD}1{C_RESET} and {C_BOLD}25{C_RESET}"
            elif t <= 50:
                zone = f"between {C_BOLD}26{C_RESET} and {C_BOLD}50{C_RESET}"
            elif t <= 75:
                zone = f"between {C_BOLD}51{C_RESET} and {C_BOLD}75{C_RESET}"
            else:
                zone = f"between {C_BOLD}76{C_RESET} and {C_BOLD}100{C_RESET}"
            bot.say_user(from_user, from_bbs,
                f"{C_HINT}Hint:{C_RESET} The number is {zone}."
            )
            return

        if cmd == ".who":
            # Async: request sessions from server; result comes in on_sessions
            bot.get_sessions(ref=f"who:{from_user}:{from_bbs}")
            return

        if cmd == ".start":
            state = _games.get(session_id)
            if state:
                bot.say_user(from_user, from_bbs,
                    f"{C_INFO}Starting a new round.{C_RESET} The old number was {C_BOLD}{state['target']}{C_RESET}. "
                    f"I'm thinking of a new number between {C_BOLD}{MIN_N}{C_RESET} and {C_BOLD}{MAX_N}{C_RESET}."
                )
                _new_game(session_id, from_user, from_bbs, carry=state)
            else:
                state = _new_game(session_id, from_user, from_bbs)
                bot.say_user(from_user, from_bbs, _welcome(from_user, ""))
            return

        if cmd == ".quit":
            state = _games.pop(session_id, None)
            if state:
                bot.say_user(from_user, from_bbs,
                    f"{C_INFO}Game ended.{C_RESET} The number was {C_BOLD}{state['target']}{C_RESET}. "
                    f"You had {_fmt_attempts(state['attempts'])}. Come back any time."
                )
            return

        # Unknown command
        bot.say_user(from_user, from_bbs,
            f"{C_BAD}Unknown command.{C_RESET} Type {C_INFO}.help{C_RESET} for a list."
        )
        return

    # ------------------------------------------------------------------
    # Guess
    # ------------------------------------------------------------------
    state = _games.get(session_id)
    if not state:
        bot.say_user(from_user, from_bbs,
            f"{C_BAD}No active game.{C_RESET} Try leaving and re-joining the room."
        )
        return

    try:
        guess = int(raw)
    except ValueError:
        bot.say_user(from_user, from_bbs,
            f"{C_DIM}Type a number between {MIN_N} and {MAX_N}, or {C_INFO}.help{C_DIM} for commands.{C_RESET}"
        )
        return

    if guess < MIN_N or guess > MAX_N:
        bot.say_user(from_user, from_bbs,
            f"{C_BAD}Out of range.{C_RESET} Guess between {C_BOLD}{MIN_N}{C_RESET} and {C_BOLD}{MAX_N}{C_RESET}."
        )
        return

    state["attempts"] += 1
    state["total_attempts"] += 1
    target = state["target"]

    if guess < target:
        diff = target - guess
        direction = "higher" if diff > 10 else "slightly higher"
        bot.say_user(from_user, from_bbs,
            f"{C_HINT}Too low.{C_RESET}  Go {direction}. "
            f"{C_DIM}({_fmt_attempts(state['attempts'])} so far){C_RESET}"
        )
    elif guess > target:
        diff = guess - target
        direction = "lower" if diff > 10 else "slightly lower"
        bot.say_user(from_user, from_bbs,
            f"{C_BAD}Too high.{C_RESET} Go {direction}. "
            f"{C_DIM}({_fmt_attempts(state['attempts'])} so far){C_RESET}"
        )
    else:
        # Correct.
        elapsed  = time.time() - state["start_time"]
        attempts = state["attempts"]
        state["wins"] += 1

        if attempts == 1:
            verdict = f"{C_GOOD}INCREDIBLE. First guess.{C_RESET}"
        elif attempts <= 5:
            verdict = f"{C_GOOD}Excellent.{C_RESET}"
        elif attempts <= 10:
            verdict = f"{C_GOOD}Nice work.{C_RESET}"
        else:
            verdict = f"{C_INFO}Got there.{C_RESET}"

        bot.say_user(from_user, from_bbs, (
            f"{verdict} The number was {C_BOLD}{target}{C_RESET}. "
            f"You guessed it in {_fmt_attempts(attempts)} "
            f"({C_DIM}{elapsed:.0f}s{C_RESET}). "
            f"Win #{C_BOLD}{state['wins']}{C_RESET}."
        ))

        # Save state to server before resetting round
        bot.set_session_state(from_user, from_bbs, {
            "wins":           state["wins"],
            "total_attempts": state["total_attempts"],
        })

        # Start a new round automatically
        _new_game(session_id, from_user, from_bbs, carry=state)
        bot.say_user(from_user, from_bbs,
            f"{C_INFO}Starting round {state['wins'] + 1}...{C_RESET} "
            f"I'm thinking of a new number."
        )


@bot.on_part
def on_part(user: str, bbs: str, session_id: str = None):
    """User left — clean up their game state."""
    _games.pop(session_id, None)


@bot.on_sessions
def on_sessions(sessions: list, ref: str = None):
    """Response to .who — deliver the player list privately to the requester."""
    # Decode ref: "who:<user>:<bbs>"
    req_user = req_bbs = None
    if ref and ref.startswith("who:"):
        parts = ref.split(":", 2)
        if len(parts) == 3:
            req_user, req_bbs = parts[1], parts[2]

    def _send(msg):
        if req_user:
            bot.say_user(req_user, req_bbs, msg)
        else:
            bot.say(msg)

    if not sessions:
        _send(f"{C_DIM}No active players right now.{C_RESET}")
        return

    _send(f"{C_HEADER}Active players ({len(sessions)}):{C_RESET}")
    for s in sessions:
        state = _games.get(s.get("session_id", ""))
        if state:
            wins     = state["wins"]
            attempts = state["attempts"]
            tag = f"round {wins + 1}, {attempts} guess(es)"
        else:
            tag = "idle"
        _send(
            f"  {C_BOLD}{s['user']}{C_RESET}  {C_INFO}{tag}{C_RESET}"
        )


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    bot.run()
