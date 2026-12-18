# proton-mail-mcp

Unofficial MCP server for Proton Mail. Reads and sends mail through [Proton Mail Bridge](https://proton.me/mail/bridge) (local IMAP/SMTP). Not affiliated with Proton AG.

Tools: `list_messages`, `search_messages`, `read_message`, `list_folders`, `mark_read`, `send_email`, `reply`.

## Install as a Claude Code plugin

Repo is both a plugin and a marketplace-less plugin dir. Export your Bridge username, store the Bridge password in Keychain, then load the folder:

```bash
export PROTON_BRIDGE_USER=<bridge-user>
security add-generic-password -a "$PROTON_BRIDGE_USER" -s proton-mail-mcp -w   # prompts for the Bridge password
claude --plugin-dir /path/to/proton-mail-mcp
```

Without macOS, set `PROTON_BRIDGE_PASS` instead (plaintext in env; less safe).

## Manual setup

1. Install Proton Mail Bridge (paid Proton plan) and sign in.
2. Copy the Bridge username and password from the Bridge mailbox settings. This is not your Proton login password.
3. Install [uv](https://docs.astral.sh/uv/), then register the server:

```bash
claude mcp add proton-mail -e PROTON_BRIDGE_USER=<bridge-user> -e PROTON_BRIDGE_PASS=<bridge-pass> -- uv run /path/to/proton_mail_mcp.py
```

The server reads the password from `PROTON_BRIDGE_PASS`, else from Keychain (service `proton-mail-mcp`, account = Bridge username).

Optional env: `PROTON_BRIDGE_HOST` (127.0.0.1), `PROTON_BRIDGE_IMAP_PORT` (1143), `PROTON_BRIDGE_SMTP_PORT` (1025).

## Security

- `send_email` sends immediately. Do not auto-approve it.
- TLS certificate checks are off because Bridge uses a self-signed cert on localhost. Keep `PROTON_BRIDGE_HOST` on 127.0.0.1.
- Status: server starts and lists tools; IMAP/SMTP paths are untested against a live Bridge.
