"""
MRCBot — base class for MRC Connector bots (Mode 1 and Mode 2).

Handles everything below the application layer:
  - TLS connection and reconnection
  - AUTH handshake
  - PING/PONG keepalive
  - Read loop and event dispatch
  - Periodic task scheduling

Developers register handlers with decorators and call send helpers.
No external dependencies — stdlib only.
"""

import inspect
import socket
import ssl
import threading
import time
import traceback
from collections import OrderedDict
from typing import Callable, Optional

from mrc_connector.protocol import (
    encode, decode,
    PKT_HELLO, PKT_AUTH, PKT_AUTH_OK, PKT_AUTH_FAIL,
    PKT_MSG, PKT_JOIN, PKT_PART, PKT_PM, PKT_TOPIC,
    PKT_PING, PKT_PONG, PKT_HEARTBEAT, PKT_ERROR, PKT_OK,
    PKT_SAY, PKT_SAY_USER, PKT_TOPIC_SET, PKT_BROADCAST, PKT_KICK, PKT_QUIT,
    PKT_GET_SESSIONS, PKT_SESSION_STATE, PKT_SESSIONS, PKT_PM_SEND,
    PKT_SCORES,
    SDK_VERSION,
)

_RECV_BUFSIZE       = 8192
_AUTH_TIMEOUT       = 30   # seconds to wait for AUTH_OK
_HEARTBEAT_INTERVAL = 60   # send HEARTBEAT every N seconds to stay visible in /WHO
_USER_META_CAP      = 1000

_META_STATIC  = ("display", "trusted", "capabilities", "ssl")
_META_DYNAMIC = ("termsize", "cols", "rows", "pagelength", "away")

# Set to True to print every raw packet sent and received (useful during development)
DEBUG_PACKETS = False


class MRCBot:
    """
    Base class for MRC connector bots (Mode 1 and Mode 2).

    Usage::

        bot = MRCBot(host="localhost", port=5010, token="...", slug="my-bot")

        @bot.on_message
        def handle_msg(from_user, from_bbs, text):
            if "my-bot" in text.lower():
                bot.say("Hello!")

        @bot.on_dm
        def handle_dm(from_user, from_bbs, text):
            bot.say_user(from_user, from_bbs, "This is a secret.")

        @bot.every(300)
        def tick():
            bot.say("Still alive.")

        bot.run()
    """

    def __init__(self, host: str, port: int, token: str, slug: str,
                 reconnect: bool = True, reconnect_delay: int = 15,
                 debug: bool = False, verify_tls: bool = True):
        """
        Parameters
        ----------
        host            MRC server hostname or IP.
        port            Connector SSL port (typically 5010).
        token           Auth token issued by the MRC admin.
        slug            Connector slug (must match the slug configured on the server).
        reconnect       Automatically reconnect on disconnect.
        reconnect_delay Seconds to wait before reconnect attempt.
        debug           Print every packet sent/received (dev mode).
        verify_tls      Verify the server's TLS certificate (default True).
                        Set to False only for local dev with self-signed certs.
                        Never disable in production.
        """
        self.host            = host
        self.port            = port
        self.token           = token
        self.slug            = slug.lower()
        self.reconnect       = reconnect
        self.reconnect_delay = reconnect_delay
        self.debug           = debug or DEBUG_PACKETS
        self.verify_tls      = verify_tls

        self.room: str = ""         # populated after AUTH_OK
        self.perms: list = []       # permissions granted by server

        self._sock: Optional[ssl.SSLSocket] = None
        self._lock = threading.Lock()
        self._running = False

        # Registered handlers: event -> list of callables
        self._handlers: dict[str, list[Callable]] = {
            PKT_MSG:       [],
            PKT_JOIN:      [],
            PKT_PART:      [],
            PKT_PM:        [],
            PKT_TOPIC:     [],
            PKT_BROADCAST: [],
            PKT_ERROR:     [],
            PKT_SESSIONS:  [],
        }

        # Periodic tasks: list of (interval, last_run, callable)
        self._tasks: list[tuple[float, float, Callable]] = []
        self._task_lock = threading.Lock()

        # (user.upper(), bbs.upper()) -> latest metadata dict
        self._user_meta: "OrderedDict[tuple[str, str], dict]" = OrderedDict()
        self._user_meta_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Decorator API
    # ------------------------------------------------------------------

    def on_message(self, fn: Callable) -> Callable:
        """Register a handler called for every room message.

        Signature: ``fn(from_user: str, from_bbs: str, text: str)``
        """
        self._handlers[PKT_MSG].append(fn)
        return fn

    def on_dm(self, fn: Callable) -> Callable:
        """Register a handler called for private messages sent to this bot.

        Signature: ``fn(from_user: str, from_bbs: str, text: str)``
        """
        self._handlers[PKT_PM].append(fn)
        return fn

    def on_join(self, fn: Callable) -> Callable:
        """Register a handler called when a user joins the bot's room.

        Signature: ``fn(user: str, bbs: str)``
        """
        self._handlers[PKT_JOIN].append(fn)
        return fn

    def on_part(self, fn: Callable) -> Callable:
        """Register a handler called when a user leaves the bot's room.

        Signature: ``fn(user: str, bbs: str)``
        """
        self._handlers[PKT_PART].append(fn)
        return fn

    def on_topic(self, fn: Callable) -> Callable:
        """Register a handler called when the room topic changes.

        Signature: ``fn(topic: str, set_by: str)``
        """
        self._handlers[PKT_TOPIC].append(fn)
        return fn

    def on_broadcast(self, fn: Callable) -> Callable:
        """Register a handler called when a server-wide broadcast is received.

        Requires the connector to have the RECV_BROADCAST permission.

        Signature: ``fn(from_user: str, from_bbs: str, from_room: str, text: str)``
        """
        self._handlers[PKT_BROADCAST].append(fn)
        return fn

    def on_error(self, fn: Callable) -> Callable:
        """Register a handler called when the server sends an ERROR packet.

        Signature: ``fn(code: str, reason: str)``
        """
        self._handlers[PKT_ERROR].append(fn)
        return fn

    def on_sessions(self, fn: Callable) -> Callable:
        """Register a handler called when the server replies to GET_SESSIONS (Mode 2).

        Signature: ``fn(sessions: list)``
        Each session dict contains: session_id, user, bbs, joined_at, last_active, state.
        """
        self._handlers[PKT_SESSIONS].append(fn)
        return fn

    def every(self, seconds: float) -> Callable:
        """Register a function to be called periodically.

        Usage::

            @bot.every(300)
            def announce():
                bot.say("Tick!")

        The first call happens after ``seconds`` have elapsed from startup.
        """
        def decorator(fn: Callable) -> Callable:
            with self._task_lock:
                # last_run = now so first fire is one full interval from startup
                self._tasks.append([seconds, time.time(), fn])
            return fn
        return decorator

    # ------------------------------------------------------------------
    # Send helpers (public API for handler code)
    # ------------------------------------------------------------------

    def say(self, text: str, ref: str = None) -> None:
        """Send a message to the bot's room."""
        pkt = {"type": PKT_SAY, "text": text}
        if ref:
            pkt["ref"] = ref
        self._send(pkt)

    def say_user(self, user: str, bbs: str, text: str, ref: str = None) -> None:
        """Send a private message to a specific user (must be in the connector's room)."""
        pkt = {"type": PKT_SAY_USER, "user": user, "bbs": bbs, "text": text}
        if ref:
            pkt["ref"] = ref
        self._send(pkt)

    def send_lines(self, user: str, bbs: str, lines: list,
                    delay: float = 0.05, threshold: int = 5) -> None:
        """Send multiple lines to a user with pacing to avoid flooding.

        Args:
            user:      Target username
            bbs:       Target BBS tag
            lines:     List of text lines to send
            delay:     Seconds between lines (default 0.05 = 50ms)
            threshold: Only pace if more than this many lines (default 5)
        """
        import time as _time
        pace = delay > 0 and len(lines) > threshold
        for line in lines:
            self.say_user(user, bbs, line)
            if pace:
                _time.sleep(delay)

    def send_pm(self, user: str, bbs: str, text: str, ref: str = None) -> None:
        """Send a private message to any user via the MRC routing layer.

        Unlike say_user (which requires the user to be in the connector's room),
        send_pm routes through the normal MRC PM path — including to federated
        users on remote servers. Requires PM_SEND permission on the connector.
        """
        pkt = {"type": PKT_PM_SEND, "user": user, "bbs": bbs, "text": text}
        if ref:
            pkt["ref"] = ref
        self._send(pkt)

    def set_topic(self, topic: str) -> None:
        """Change the room topic (requires TOPIC permission)."""
        self._send({"type": PKT_TOPIC_SET, "topic": topic})

    def broadcast(self, text: str) -> None:
        """Send a server-wide broadcast (requires BROADCAST permission)."""
        self._send({"type": PKT_BROADCAST, "text": text})

    def kick(self, user: str, bbs: str, reason: str = "") -> None:
        """Kick a user from the bot's room (requires KICK permission).

        The server announces the kick to the room, sends USERROOM:lobby to the
        user's client, and fires a PART event for other connectors in the room.
        """
        pkt = {"type": PKT_KICK, "user": user, "bbs": bbs}
        if reason:
            pkt["reason"] = reason
        self._send(pkt)

    def has_perm(self, perm: str) -> bool:
        """Return True if this connector has the given permission."""
        return perm in self.perms

    def get_user_meta(self, user: str, bbs: str) -> Optional[dict]:
        """Snapshot of cached metadata for a user, or None if unknown.

        Populated on JOIN (all fields), refreshed on MSG/PM/BROADCAST
        (dynamic fields only), evicted on PART.
        """
        key = (user.upper(), bbs.upper() if bbs else "")
        with self._user_meta_lock:
            entry = self._user_meta.get(key)
            return dict(entry) if entry else None

    # Mode 2 helpers
    def get_sessions(self, ref: str = None) -> None:
        """Request the list of active user sessions (Mode 2).

        The server responds with a SESSIONS packet delivered to ``on_sessions`` handlers.
        """
        pkt = {"type": PKT_GET_SESSIONS}
        if ref:
            pkt["ref"] = ref
        self._send(pkt)

    def set_session_state(self, user: str, bbs: str, state: dict) -> None:
        """Store arbitrary JSON state for a user session (Mode 2).

        Parameters
        ----------
        user    The MRC user handle.
        bbs     The user's home BBS tag.
        state   A JSON-serialisable dict that the server stores per-session.
        """
        self._send({"type": PKT_SESSION_STATE, "user": user, "bbs": bbs, "state": state})

    def set_scores(self, title: str, columns: list, records: list) -> None:
        """Submit a score table to the server (Mode 2).

        The server validates and stores the payload, replacing any previous
        submission for this connector slug.

        Parameters
        ----------
        title   Display title (raw chars <= 140, printable chars <= 70, MCI allowed).
        columns List of dicts: [{"header": str, "width": int}, ...] — max 4 columns.
                Sum of widths + (ncols-1) must not exceed 70.
        records List of rows: [[cell, ...], ...] — max 15 rows, each with len == ncols.
                Each cell may contain up to 2 MCI codes; visible chars are cropped to
                the column width by the server.

        Example::

            bot.set_scores(
                title="|15MaRCus Poker - All-Time Chips|07",
                columns=[
                    {"header": "|14Player|07",  "width": 20},
                    {"header": "Wins",           "width": 4},
                    {"header": "|11Chips|07",    "width": 12},
                ],
                records=[
                    ["|14Stackfault|07", "42", "|1198,400|07"],
                    ["OtherUser",        "17", "54,200"],
                ],
            )
        """
        self._send({"type": PKT_SCORES, "title": title,
                    "columns": columns, "records": records})

    def clear_scores(self) -> None:
        """Remove this connector's score table from the server."""
        self._send({"type": PKT_SCORES, "clear": True})

    # ------------------------------------------------------------------
    # Main run loop
    # ------------------------------------------------------------------

    def run(self) -> None:
        """Connect and run forever. Blocks the calling thread.

        Reconnects automatically on disconnect if ``reconnect=True``.
        Stop with Ctrl+C or call ``stop()`` from another thread.
        """
        self._running = True
        while self._running:
            try:
                self._connect_and_run()
            except KeyboardInterrupt:
                break
            except ssl.SSLCertVerificationError as e:
                self._log(f"TLS certificate verification failed: {e}")
                self._log(
                    "The server certificate could not be verified. "
                    "If you are connecting to a dev server with a self-signed cert, "
                    "set CONNECTOR_VERIFY_TLS=false in your .env file."
                )
                break  # retrying won't fix a cert error
            except ssl.SSLError as e:
                self._log(f"TLS error: {e}")
                self._log(traceback.format_exc())
            except ConnectionRefusedError:
                self._log(f"Connection refused — is the server running on {self.host}:{self.port}?")
            except OSError as e:
                self._log(f"Connection error: {e}")
            except Exception as e:
                self._log(f"Unhandled error: {e}")
                self._log(traceback.format_exc())

            if not self._running or not self.reconnect:
                break

            self._log(f"Reconnecting in {self.reconnect_delay}s...")
            for _ in range(self.reconnect_delay * 10):
                if not self._running:
                    break
                time.sleep(0.1)

        self._running = False
        self._log("Stopped.")

    def stop(self) -> None:
        """Signal the bot to stop after the current loop iteration."""
        self._running = False
        try:
            self._send({"type": PKT_QUIT, "reason": "bot stopping"})
        except Exception:
            pass
        try:
            if self._sock:
                self._sock.close()
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Internal: connect + auth + loop
    # ------------------------------------------------------------------

    def _connect_and_run(self) -> None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        if self.verify_tls:
            ctx.verify_mode   = ssl.CERT_REQUIRED
            ctx.check_hostname = True
            ctx.load_default_certs()
        else:
            ctx.check_hostname = False
            ctx.verify_mode   = ssl.CERT_NONE

        self._log(f"Connecting to {self.host}:{self.port}...")
        raw = socket.create_connection((self.host, self.port), timeout=10)
        self._sock = ctx.wrap_socket(raw, server_hostname=self.host)
        self._sock.settimeout(_AUTH_TIMEOUT)
        self._log("Connected.")

        if not self._handshake():
            self._sock.close()
            return

        self._sock.settimeout(2.0)
        self._log(f"Ready in room '{self.room}' | perms: {self.perms or ['(none)']}")

        # Start the heartbeat thread (keeps the bot visible in /WHO)
        heartbeat = threading.Thread(target=self._heartbeat_loop, daemon=True)
        heartbeat.start()

        # Start the periodic task scheduler thread
        scheduler = threading.Thread(target=self._scheduler_loop, daemon=True)
        scheduler.start()

        self._read_loop()

    def _handshake(self) -> bool:
        """Read HELLO, send AUTH, read AUTH_OK. Returns True on success."""
        buf = b""

        # Read HELLO
        buf = self._read_line(buf)
        if buf is None:
            return False
        line, buf = buf

        try:
            hello = decode(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            self._log(f"Bad HELLO packet: {e}")
            return False

        if hello.get("type") != PKT_HELLO:
            self._log(f"Expected HELLO, got: {hello.get('type')}")
            return False

        self._log(f"HELLO from server '{hello.get('server')}' (protocol {hello.get('version')})")

        # Send AUTH
        self._log("Sending AUTH...")
        auth_pkt = {"type": PKT_AUTH, "token": self.token, "sdk_version": SDK_VERSION}
        if getattr(self, "display_name", ""):
            auth_pkt["display_name"] = self.display_name
        self._send(auth_pkt)

        # Read AUTH_OK / AUTH_FAIL
        result = self._read_line(buf)
        if result is None:
            return False
        line, _ = result

        try:
            resp = decode(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            self._log(f"Bad auth response: {e}")
            return False

        if resp.get("type") == PKT_AUTH_FAIL:
            self._log(f"AUTH_FAIL: {resp.get('reason')}")
            return False

        if resp.get("type") == PKT_AUTH_OK:
            self.slug  = resp.get("connector", self.slug).lower()
            self.room  = resp.get("room", "")
            self.perms = resp.get("perms", [])
            self._log(f"AUTH_OK - slug='{self.slug}' room='{self.room}' perms={self.perms}")
            return True

        self._log(f"Unexpected auth response: {resp}")
        return False

    def _read_line(self, existing_buf: bytes):
        """Read from socket until a newline is found.

        Returns (line_bytes, remaining_buf) or None on error.
        """
        buf = existing_buf
        while b"\n" not in buf:
            try:
                chunk = self._sock.recv(_RECV_BUFSIZE)
            except OSError as e:
                self._log(f"Socket error during read: {e}")
                return None
            if not chunk:
                self._log("Connection closed by server.")
                return None
            buf += chunk
        line, rest = buf.split(b"\n", 1)
        return line, rest

    def _read_loop(self) -> None:
        """Main receive loop — dispatches packets until disconnected."""
        buf = b""
        while self._running:
            try:
                chunk = self._sock.recv(_RECV_BUFSIZE)
            except socket.timeout:
                continue  # check _running flag and retry
            except OSError:
                break
            if not chunk:
                break

            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                line = line.strip()
                if not line:
                    continue
                try:
                    pkt = decode(line.decode("utf-8", errors="replace"))
                    self._dispatch(pkt)
                except (ValueError, UnicodeDecodeError) as e:
                    self._log(f"Bad packet: {e}")

        if self._running:
            self._log("Disconnected.")

    # ------------------------------------------------------------------
    # Internal: dispatch
    # ------------------------------------------------------------------

    def _dispatch(self, pkt: dict) -> None:
        ptype = pkt.get("type", "")

        if self.debug:
            self._log(f"<<< {pkt}")

        # Built-in: keepalive
        if ptype == PKT_PING:
            self._log(f"PING from server (ts={pkt.get('ts')}) — sending PONG")
            self._send({"type": PKT_PONG, "ts": pkt.get("ts")})
            return

        # Built-in: server ack (ignore silently)
        if ptype == PKT_OK:
            if self.debug:
                self._log(f"OK (ref={pkt.get('ref')})")
            return

        # Dispatch to registered handlers
        if ptype == PKT_MSG:
            from_user  = pkt.get("from_user", "")
            from_bbs   = pkt.get("from_bbs", "")
            text       = pkt.get("text", "")
            room       = pkt.get("room", "")
            session_id = pkt.get("session_id")
            sid_tag    = f" [{session_id}]" if session_id else ""
            self._log(f"MSG [{room}]{sid_tag} {from_user}@{from_bbs}: {text[:120]}")
            meta = self._extract_meta(pkt)
            self._update_user_meta(from_user, from_bbs, meta, static=False)
            for fn in self._handlers[PKT_MSG]:
                self._call(fn, from_user, from_bbs, text,
                           session_id=session_id, **meta)

        elif ptype == PKT_PM:
            from_user = pkt.get("from_user", "")
            from_bbs  = pkt.get("from_bbs", "")
            text      = pkt.get("text", "")
            self._log(f"PM {from_user}@{from_bbs}: {text[:120]}")
            meta = self._extract_meta(pkt)
            self._update_user_meta(from_user, from_bbs, meta, static=False)
            for fn in self._handlers[PKT_PM]:
                self._call(fn, from_user, from_bbs, text, **meta)

        elif ptype == PKT_JOIN:
            user       = pkt.get("user", "")
            bbs        = pkt.get("bbs", "")
            session_id = pkt.get("session_id")
            catchup    = bool(pkt.get("catchup", False))
            meta       = self._extract_meta(pkt)
            trusted    = meta["trusted"]
            sid_tag     = f" [{session_id}]" if session_id else ""
            catchup_tag = " (catchup)" if catchup else ""
            trust_tag   = f" trusted={trusted}" if trusted is not None else ""
            self._log(f"JOIN {user}@{bbs}{sid_tag}{catchup_tag}{trust_tag}")
            self._update_user_meta(user, bbs, meta, static=True)
            for fn in self._handlers[PKT_JOIN]:
                self._call(fn, user, bbs,
                           session_id=session_id, catchup=catchup, **meta)

        elif ptype == PKT_PART:
            user       = pkt.get("user", "")
            bbs        = pkt.get("bbs", "")
            session_id = pkt.get("session_id")
            sid_tag    = f" [{session_id}]" if session_id else ""
            self._log(f"PART {user}@{bbs}{sid_tag}")
            self._evict_user_meta(user, bbs)
            for fn in self._handlers[PKT_PART]:
                self._call(fn, user, bbs, session_id=session_id)

        elif ptype == PKT_TOPIC:
            topic  = pkt.get("topic", "")
            set_by = pkt.get("set_by", "")
            self._log(f"TOPIC set by {set_by}: {topic[:80]}")
            for fn in self._handlers[PKT_TOPIC]:
                self._call(fn, topic, set_by)

        elif ptype == PKT_ERROR:
            code   = pkt.get("code", "")
            reason = pkt.get("reason", "")
            self._log(f"ERROR {code}: {reason}")
            for fn in self._handlers[PKT_ERROR]:
                self._call(fn, code, reason)

        elif ptype == PKT_BROADCAST:
            from_user = pkt.get("from_user", "")
            from_bbs  = pkt.get("from_bbs", "")
            from_room = pkt.get("from_room", "")
            text      = pkt.get("text", "")
            self._log(f"BROADCAST {from_user}@{from_bbs} [{from_room}]: {text[:120]}")
            meta = self._extract_meta(pkt)
            self._update_user_meta(from_user, from_bbs, meta, static=False)
            for fn in self._handlers[PKT_BROADCAST]:
                self._call(fn, from_user, from_bbs, from_room, text, **meta)

        elif ptype == PKT_SESSIONS:
            sessions = pkt.get("sessions", [])
            ref      = pkt.get("ref")
            self._log(f"SESSIONS: {len(sessions)} active")
            for fn in self._handlers[PKT_SESSIONS]:
                self._call(fn, sessions, ref)

        else:
            self._log(f"Unhandled packet type: {ptype}")

    def _call(self, fn: Callable, *args, **kwargs) -> None:
        """Dispatch to a handler, filtering kwargs to its signature.

        Handlers with **kwargs receive everything; others only receive named
        kwargs they declare. Lets the wire format grow without churning
        existing handler signatures.
        """
        try:
            if kwargs:
                try:
                    params = inspect.signature(fn).parameters
                    has_var_kw = any(
                        p.kind is inspect.Parameter.VAR_KEYWORD
                        for p in params.values()
                    )
                    if not has_var_kw:
                        kwargs = {k: v for k, v in kwargs.items() if k in params}
                except (TypeError, ValueError):
                    pass
            fn(*args, **kwargs)
        except Exception as e:
            self._log(f"Handler {fn.__name__} raised: {e}\n{traceback.format_exc()}")

    # ------------------------------------------------------------------
    # Internal: user metadata cache
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_meta(pkt: dict) -> dict:
        return {
            "termsize":     pkt.get("termsize"),
            "cols":         pkt.get("cols"),
            "rows":         pkt.get("rows"),
            "pagelength":   int(pkt.get("pagelength") or 0),
            "away":         bool(pkt.get("away")),
            "display":      pkt.get("display"),
            "trusted":      pkt.get("trusted") if "trusted" in pkt else None,
            "capabilities": pkt.get("capabilities"),
            "ssl":          pkt.get("ssl") if "ssl" in pkt else None,
        }

    def _update_user_meta(self, user: str, bbs: str,
                          meta: dict, *, static: bool) -> None:
        if not user:
            return
        key = (user.upper(), bbs.upper() if bbs else "")
        with self._user_meta_lock:
            entry = self._user_meta.get(key) or {}
            for f in _META_DYNAMIC:
                v = meta.get(f)
                if v is not None:
                    entry[f] = v
            if static:
                for f in _META_STATIC:
                    v = meta.get(f)
                    if v is not None:
                        entry[f] = v
            self._user_meta[key] = entry
            self._user_meta.move_to_end(key)
            while len(self._user_meta) > _USER_META_CAP:
                self._user_meta.popitem(last=False)

    def _evict_user_meta(self, user: str, bbs: str) -> None:
        if not user:
            return
        key = (user.upper(), bbs.upper() if bbs else "")
        with self._user_meta_lock:
            self._user_meta.pop(key, None)

    # ------------------------------------------------------------------
    # Internal: scheduler
    # ------------------------------------------------------------------

    def _heartbeat_loop(self) -> None:
        """Send a HEARTBEAT packet every _HEARTBEAT_INTERVAL seconds.

        The server stamps user_by_time on receipt, keeping the bot visible
        in /WHO and preventing maintenance from evicting it.
        """
        while self._running:
            time.sleep(_HEARTBEAT_INTERVAL)
            if self._running:
                ts = int(time.time())
                if self.debug:
                    self._log(f"Sending HEARTBEAT (ts={ts})")
                self._send({"type": PKT_HEARTBEAT, "ts": ts})

    def _scheduler_loop(self) -> None:
        """Fire periodic tasks when their interval has elapsed."""
        while self._running:
            now = time.time()
            with self._task_lock:
                tasks = list(self._tasks)

            for entry in tasks:
                interval, last_run, fn = entry
                if now - last_run >= interval:
                    self._call(fn)
                    with self._task_lock:
                        entry[1] = now  # update last_run in place

            time.sleep(1)

    # ------------------------------------------------------------------
    # Internal: send
    # ------------------------------------------------------------------

    def _send(self, obj: dict) -> None:
        if not self._sock:
            return
        with self._lock:
            try:
                if self.debug:
                    self._log(f">>> {obj}")
                self._sock.sendall(encode(obj))
            except OSError as e:
                self._log(f"Send error: {e}")
                self._running = False

    # ------------------------------------------------------------------
    # Internal: logging
    # ------------------------------------------------------------------

    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S", time.localtime())
        print(f"[{ts}] [{self.slug}] {msg}")
