# gmail-attachments-mcp-server

An MCP server that lets an agent view and download Gmail attachments. It's an add-on to [Google's official Gmail MCP server](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server), which lists attachments but can't return their content.

The agent finds messages with Google's tools, then passes the same message ID to this server. Access to Gmail is read-only.

| Tool | What it does |
|---|---|
| `list_attachments` | Lists a message's attachments with their part IDs and sizes |
| `view_attachment` | Shows images, and shows text, PDF and `.docx` files as plain text, without saving a file |
| `download_attachments` | Saves some or all of a message's attachments and returns their paths |

Attachments are chosen by part ID (`partId` in Google's tools). Attachment IDs don't work, because Gmail changes them on every request.

## Setup

You need [uv](https://docs.astral.sh/uv/) and macOS or Linux.

### 1. Create a Google OAuth client

In the [Google Cloud console](https://console.cloud.google.com/):

1. Create a project. If only you will use it, choose **Personal** mode if it's offered. This can't be changed later.
2. Enable the [Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
3. Create an OAuth client of type **Desktop app** and download its JSON file.

The project type decides how often you have to sign in:

| Project type | Sign-in |
|---|---|
| Personal | No 7-day expiry and no "unverified app" warning. Works only for the account that created it |
| Internal (Google Workspace) | No 7-day expiry. Works for accounts in your organisation |
| External, in Testing | **Expires every 7 days.** You must add yourself as a test user |

### 2. Sign in

The package isn't on PyPI yet, so these commands run it straight from GitHub:

```sh
uvx --from git+https://github.com/tomtaylor/gmail-attachments-mcp-server gmail-attachments-mcp-server \
  auth --client-secrets ~/Downloads/client_secret.json
```

Use the same Gmail account as Google's MCP server, because message IDs only work in their own mailbox. You can delete the JSON file afterwards, but you'll need it, or a new one, to sign in again.

#### On a remote server or without a browser

Copy the JSON file to the server, for example with `scp`, and add `--no-browser`:

```sh
uvx --from git+https://github.com/tomtaylor/gmail-attachments-mcp-server gmail-attachments-mcp-server \
  auth --client-secrets ~/client_secret.json --no-browser
```

1. Open the link it prints in a browser on any computer, and approve access.
2. You'll reach a page that fails to load. That's expected.
3. Copy that page's whole address and paste it back into the terminal.

The address contains a short-lived, single-use code, so don't share it.

### 3. Add it to your MCP client

For Claude Code:

```sh
claude mcp add gmail-attachments -- \
  uvx --from git+https://github.com/tomtaylor/gmail-attachments-mcp-server gmail-attachments-mcp-server \
  --download-dir ~/gmail-attachments
```

uv keeps using the version it first downloaded. To update, run the command once with `uvx --refresh`, then restart your MCP client.

## Using it with a sandbox

If the agent runs in a sandbox, run this server outside it and share only the download directory. `--agent-dir` is where that directory appears inside the sandbox:

```sh
docker run -v ~/sandbox/attachments:/mnt/attachments ...

uvx --from git+https://github.com/tomtaylor/gmail-attachments-mcp-server gmail-attachments-mcp-server \
  --download-dir ~/sandbox/attachments \
  --agent-dir /mnt/attachments
```

A file saved to `~/sandbox/attachments/<message id>/1-invoice.pdf` is reported to the agent as `/mnt/attachments/<message id>/1-invoice.pdf`. The real path never appears in results or errors. This server only translates paths, so you set up the mount yourself.

## Settings

| Flag | Environment variable | Default |
|---|---|---|
| `--download-dir` | `GMAIL_ATTACHMENTS_DOWNLOAD_DIR` | Required |
| `--agent-dir` | `GMAIL_ATTACHMENTS_AGENT_DIR` | Same as the download directory |
| `--config-dir` | `GMAIL_ATTACHMENTS_CONFIG_DIR` | `~/.config/gmail-attachments-mcp-server` |

For a second Gmail account, add the server again with a different `--config-dir`, and sign in with that same flag.

## Limits

- **PDFs:** no OCR, so scanned documents can only be downloaded. Text from complex layouts may be out of order.
- **Word files:** headers, footers, footnotes, comments and images are left out. Tracked changes read as if accepted. Old `.doc` files can only be downloaded.
- **Images:** PNG, JPEG, GIF and WebP up to 3.75 MB can be viewed.

## Security

- **Your sign-in** is stored unencrypted in the config directory, readable only by your user account. Anyone who gets that file can read your Gmail. The server won't start if the config directory is inside the download directory.
- **Attachments are untrusted.** Filenames are cleaned, files aren't executable, and symlinks inside the download directory aren't followed. PDF and Word files are converted in a separate process with a time limit. Linux also gets a memory limit, which macOS doesn't support.
- **Prompt injection:** an attachment can contain text meant to manipulate the agent. The server tells the agent to treat content as untrusted, but that isn't a guarantee.

To revoke access, remove the app from your [Google account connections](https://myaccount.google.com/connections) and delete the config directory.

## Development

```sh
uv run pytest
```

To run your local copy, use `uvx --from .` in place of the GitHub address.

The tests need no network or credentials. See [PLAN.md](PLAN.md) for the design and the reasons behind it.
