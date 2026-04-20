# MRC Connector Changelog

History of changes to the MRC Connector **protocol** and the Python
`mrc_connector` **SDK**. For the user-facing reference, see
[DEVELOPER_REFERENCE.md](DEVELOPER_REFERENCE.md).

The protocol and the Python SDK share version numbers when they ship
together. Older SDK versions remain compatible with newer server
protocols as long as the wire format stays additive - older SDKs simply
don't surface new fields.

---

## 1.1 — 2026-04-20

### Protocol

New optional fields attached by the server to packets that originate
from a user. All fields are omitted when the server has no value; older
connectors that don't read them are unaffected.

| Field | Type | On packets | Notes |
|-------|------|-----------|-------|
| `termsize` | string | MSG, JOIN, PM, BROADCAST | Raw terminal size, e.g. `"132x37"`. |
| `cols` | int | MSG, JOIN, PM, BROADCAST | Parsed column count. |
| `rows` | int | MSG, JOIN, PM, BROADCAST | Parsed row count. |
| `pagelength` | int | MSG, JOIN, PM, BROADCAST | Reserved. Returns `0` until clients report it. |
| `away` | int | MSG, JOIN, PM, BROADCAST | `1` when user is AFK; field absent otherwise. |
| `display` | string | JOIN | Original-case handle. |
| `trusted` | bool | JOIN | `true` if user has MRC Trust. |
| `capabilities` | string | JOIN | Reserved. Comma-separated capability flags; canonical list TBD. |
| `ssl` | bool | JOIN | `true` if the user's BBS connects to MRC over TLS. |

**Semantic change for `trusted`**. Previously the server only attached
`trusted` to JOIN when the connector had `mrc_trust` configured (`soft`
or `hard`). From 1.1, `trusted` is set on every JOIN regardless of
`mrc_trust` mode. Existing bots that branch on the *value* (true/false)
keep working unchanged; bots that branched on the *presence* of the key
(`"trusted" in pkt`) should switch to reading the boolean value.

### Python SDK (`mrc_connector`)

- **Signature-aware dispatch.** Handler kwargs are now filtered to match
  the handler's signature. Handlers receive only the kwargs they declare
  (or everything if they use `**kwargs`). This removes a latent
  `TypeError` that older handlers hit when the SDK introduced
  `catchup=` and `trusted=` on `on_join`, and lets future wire-format
  additions ship without breaking existing code.

- **User metadata forwarded as kwargs.** Every v1.1 metadata field is
  exposed as an optional keyword argument on the relevant handlers.
  Declare only what you care about:

  ```python
  @bot.on_message
  def _(from_user, from_bbs, text, session_id=None,
        cols=None, pagelength=0, away=False):
      if away:
          return
      width = cols or 70
      ...
  ```

- **Per-user metadata cache.** The SDK maintains a bounded LRU cache
  (1000 entries) of the latest metadata per user:
  - JOIN populates every field (dynamic + session-static).
  - MSG / PM / BROADCAST refresh the dynamic fields.
  - PART evicts the entry.

  Public accessor:

  ```python
  meta = bot.get_user_meta(user, bbs)  # -> dict or None
  ```

  Useful for reading session-static fields (`display`, `trusted`,
  `capabilities`, `ssl`) outside the JOIN handler they arrived on.

- **`SDK_VERSION`** bumped from `"1.0"` to `"1.1"` in
  [mrc_connector/protocol.py](mrc_connector/protocol.py).

### Server

- Fixed a pre-existing dispatch bug that routed `TERMSIZE:` messages to
  the `BBSMETA` handler, leaving `user_by_term` empty. Terminal size
  now populates as expected.

- Mode 3 SSH bridges open the remote PTY using the user's reported
  terminal dimensions (`paramiko.invoke_shell(width=, height=)`).

### Migration guide

- **Existing Python SDK bots**: no changes required. The new kwargs are
  only passed when your handler declares them. If you previously relied
  on `trusted=None` meaning "mrc_trust is off", note that `trusted` is
  now always a boolean on v1.1 servers.
- **Raw-protocol connectors**: no changes required. New fields are
  additive and all optional.

---

## 1.0 — Initial release

- Mode 1 (Bot) and Mode 2 (App Room) connectors over TLS.
- JSON line-delimited protocol, AUTH token handshake, PING/PONG
  keepalive, automatic reconnect in the SDK.
- Handlers: `on_message`, `on_join`, `on_part`, `on_dm`, `on_topic`,
  `on_broadcast`, `on_error`, `on_sessions`.
- Send helpers: `say`, `say_user`, `send_lines`, `send_pm`, `kick`,
  `set_topic`, `broadcast`, `set_scores`, `clear_scores`.
- Permissions: `TOPIC`, `KICK`, `BROADCAST`, `PM_SEND`, `PM_RECV`,
  `RECV_BROADCAST`.
- MRC Trust enforcement (`mrc_trust` = `none` / `soft` / `hard`).
- Catchup JOIN events for users already in the room when the connector
  connects.
- Server-side score tables (Mode 2).
- MCI color code support in all text fields.
