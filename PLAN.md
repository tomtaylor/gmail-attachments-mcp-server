# Gmail attachments MCP server: plan

## Goal

A small, read-only MCP server that runs next to Google's official Gmail MCP server and adds the one thing it lacks: attachment content. The agent finds messages with Google's tools, then passes the same message ID to this server to view or download what's attached.

Not in scope: search, reading message bodies, sending, labels, or uploading attachments to drafts.

## What the official server gives us

Google's server (`https://gmailmcp.googleapis.com/mcp/v1`) has 30 tools and none of them returns attachment content. `get_message` and `get_thread` return, for each message:

- `id`: the message ID
- `attachments[]`: `id`, `filename`, `mimeType` and `partId`

We take `id` and `partId` from that output and call the Gmail REST API with them.

**The IDs match.** Google's docs don't say that these IDs are the same as the Gmail REST API's, so step 1 checked six real messages. Message, thread and part IDs matched in all six.

**Why `partId` and not the attachment ID:** attachment IDs differ between the two services, and even between two identical REST requests. `partId` is documented as immutable. We look up a current attachment ID on each call.

## Tools

All three take `message_id` exactly as the official tools return it.

| Tool | Arguments | Returns |
|---|---|---|
| `list_attachments` | `message_id` | `part_id`, `filename`, `mime_type`, `size` and `inline` for each attachment |
| `view_attachment` | `message_id`, `part_id`, optional `offset` | The content itself: images as MCP image content; text, PDF and `.docx` files as plain text |
| `download_attachments` | `message_id`, optional `part_ids` (default: all) | `path` (as the agent sees it), `filename`, `mime_type` and `size` for each file |

- `list_attachments` overlaps with Google's metadata, but adds size and makes this server usable alone.
- `view_attachment` leaves no files behind. For unsupported types and anything over the size limit, it returns an error telling the agent to use `download_attachments`.
- Long text is returned in chunks. The result gives the total length and the `offset` for the next chunk.
- `download_attachments` reports success or failure per file, so one failure doesn't hide the rest.
- The agent can't choose a destination. Files always go in the configured directory.
- `list_attachments` and `view_attachment` are annotated read-only. `download_attachments` is annotated as non-destructive and idempotent.

## Converting PDF and Word files to text

`view_attachment` converts these to plain text. `download_attachments` always saves the original file.

| Format | Library | Why |
|---|---|---|
| PDF | `pypdf` | Long-established, actively maintained, pure Python, BSD licence |
| `.docx` | `python-docx` | The standard library for the format, MIT licence. Reads paragraphs and tables in document order |

PyMuPDF is the main PDF alternative, but it's AGPL or commercial, which would complicate publishing later, and it has much heavier dependencies.

- **PDF:** pages are separated by a `--- Page N ---` marker. Complex layouts, such as multi-column pages and tables, may come out in an imperfect order.
- **Scanned PDFs:** if there's no extractable text, the result says so instead of returning nothing. OCR is out of scope.
- **Password-protected files:** return a clear error suggesting a download. `pypdf[crypto]` is included so that PDFs which are encrypted but open without a password still work.
- **Word:** body text and tables, with table cells separated by tabs. Headers, footers, comments, footnotes and images are left out, and the tool description says so. Old `.doc` files aren't supported.
- **Tracked changes and form fields:** `python-docx`'s own text output silently leaves out inserted text and form fields, so we read the document's XML directly. Tracked changes read as if accepted.
- **Choosing the converter:** senders often label files `application/octet-stream`, so we go by the file's content, not its label or extension.
- **Hostile files:** a crafted PDF or `.docx` can use huge amounts of time or memory. Conversion runs in a separate process with a time limit, and we check the uncompressed size of a `.docx` before parsing it. Linux also gets a 1 GB memory limit, which macOS doesn't support.

## Path mapping

The server runs on the host and the agent may run in a sandbox where the same directory is mounted elsewhere. Two settings cover this:

| Flag | Environment variable | Meaning |
|---|---|---|
| `--download-dir` | `GMAIL_ATTACHMENTS_DOWNLOAD_DIR` | Where the server writes. Required. |
| `--agent-dir` | `GMAIL_ATTACHMENTS_AGENT_DIR` | The same directory as the agent sees it. Defaults to `--download-dir`. |

Example:

```
--download-dir /Users/tom/sandbox/attachments --agent-dir /mnt/attachments

written to:   /Users/tom/sandbox/attachments/<message_id>/<part_id>-invoice.pdf
agent told:   /mnt/attachments/<message_id>/<part_id>-invoice.pdf
```

- Mapping happens in one module, and tools only ever return agent paths.
- Error messages to the agent never contain the host path. Full details go to stderr.
- `--agent-dir` is treated as a POSIX path string and isn't checked on the host, where it won't normally exist.
- The user sets up the mount. This server only translates paths.

## Writing files safely

Attachment names come from strangers, and a sandboxed agent may be able to write to the shared directory.

- **Filenames:** strip directory separators, control characters and leading dots, and cap the length. The `<part_id>-` prefix stops two attachments with the same name colliding.
- **Message and part IDs:** validate against a strict pattern before using them in a URL or a path.
- **Symlinks:** a sandboxed agent could plant a symlink so that the host process writes outside the shared directory. Open directories relative to a directory handle with `O_NOFOLLOW`, and refuse symlinks.
- **Atomic writes:** write to a new temporary file, then rename. Repeating a download replaces the earlier copy.
- **Permissions:** files are never executable.

Attachment content can also carry prompt injection. The tool descriptions will say it is untrusted, but that is a hint to the agent, not a defence.

## Authentication

Google's MCP server is authorised by the MCP client, and we can't reuse that token. This server needs its own OAuth sign-in.

- **Scope:** `gmail.readonly` only.
- **Client:** the user creates a Desktop OAuth client. It can live in the same Google Cloud project as the official server's client, with the Gmail API enabled.
- **Sign-in:** `gmail-attachments-mcp-server auth --client-secrets <file>` opens the browser once. The server never opens a browser itself. If it has no valid token, its tools return an error giving the command to run.
- **Without a browser:** `auth --no-browser` prints a link to open on another computer, then asks for the address the browser ends up at. Google's device-code flow doesn't allow Gmail scopes, and its copy-a-code page has been withdrawn. This is also used automatically if no browser is found.
- **Storage:** `~/.config/gmail-attachments-mcp-server/`, readable only by the user. The server refuses to start if this is inside the download directory, which the agent can read.
- **Same account:** message IDs only work in their own mailbox. `auth` prints the account that was authorised, and "not found" errors mention a possible account mismatch.

**Token expiry:** if the Google Cloud app is "External" and in "Testing", refresh tokens expire after 7 days. Google's "Personal" project type avoids this and needs no verification, so the README recommends it. It has to be chosen when the project is created. "Internal" also works for Workspace accounts.

## Running it

```sh
# once
uvx gmail-attachments-mcp-server auth --client-secrets ~/Downloads/client_secret.json

# add to Claude Code
claude mcp add gmail-attachments -- uvx gmail-attachments-mcp-server \
  --download-dir ~/sandbox/attachments --agent-dir /mnt/attachments
```

These commands assume it's on PyPI. Until then, use `uvx --from git+https://github.com/tomtaylor/gmail-attachments-mcp-server gmail-attachments-mcp-server` in place of `uvx gmail-attachments-mcp-server`.

Transport is stdio only. In a sandboxed setup the server must run on the host, outside the sandbox, so that the agent can't read the token.

## Implementation

- Python 3.11+, managed with uv, with a `[project.scripts]` entry point so `uvx` works.
- `mcp` v2 (currently 2.4.1), using its `MCPServer` class. v1 examples using `FastMCP` don't apply.
- `google-auth` and `google-auth-oauthlib` for sign-in and token refresh.
- `pypdf[crypto]` and `python-docx` for text conversion.
- Direct REST calls through google-auth's `AuthorizedSession`. We need three endpoints (`messages.get`, `attachments.get` and `getProfile`), so the full Google API client isn't worth adding.

```
pyproject.toml
README.md
src/gmail_attachments_mcp_server/
  cli.py        arguments, `auth` command, startup checks
  server.py     the three tools
  gmail.py      REST calls, walking MIME parts, decoding
  auth.py       sign-in, token storage and refresh
  convert.py    PDF and .docx to text, run in a separate process
  storage.py    filename cleaning, safe writes, path mapping
tests/
```

Details to get right in `gmail.py`:

- Attachments can be nested several levels deep in `parts`.
- Small parts may carry their data inline in `body.data`, with no attachment ID.
- Data is base64url encoded, possibly without padding.
- Inline images, such as signature logos, are listed but marked `inline`.
- Attached emails (`message/rfc822`) need checking against a real example.

## How we work: red-green TDD

Every behaviour starts with a failing test:

1. **Red:** write one small test and run it. Check that it fails because the behaviour is missing, not because of a typo or import error.
2. **Green:** write the least code that makes it pass.
3. **Refactor:** tidy up with all the tests passing, then move to the next behaviour.

Bugs get the same treatment: reproduce with a failing test, then fix.

Tests run with `uv run pytest` and need no network or credentials:

- **Gmail:** a fake HTTP session returns canned API responses, shaped like the real ones seen in step 1 but with invented content. No real mail goes in the repo.
- **Tools:** called through the SDK's in-memory client, so tests see what an agent would see.
- **Files:** a real temporary directory, with real symlinks.
- **Documents:** small samples, including scanned, encrypted and corrupt ones.

**Where test-first isn't practical:**

| Part | What we do instead |
|---|---|
| Step 1, comparing IDs | Throwaway script, not kept |
| Google's browser sign-in | Checked by hand. Token storage, refresh and error handling around it are test-first |
| Packaging and `uvx` | Run the command and check that it starts |
| README and the final end-to-end check | Done by hand |

If anything else turns out to be impractical to test first, I'll say so at the time.

## Steps

Steps 1 to 6 are done. Step 7 works in Claude Code with both servers: search with Google's tools, then view and download with ours. Opening a file from inside a real sandbox is still to be checked. No attached emails (`message/rfc822`) turned up in the test mailbox, so those are still unchecked against real mail.

1. **Prove the IDs match.** Set up OAuth, then fetch one message with the official server and the REST API and compare message and part IDs. Stop and rethink if they differ.
2. **Project skeleton and `auth`.** Set up pytest first. Test: missing, expired and revoked tokens, file permissions, and refusing a config directory inside the download directory. Check it runs through `uvx --from .`.
3. **Gmail access and `list_attachments`.** Test: nested parts, inline data, unpadded base64url, invalid IDs, and messages that aren't found.
4. **Storage and `download_attachments`,** including path mapping. Test: hostile filenames, name collisions, planted symlinks, repeat downloads, partial failures, and that no result or error contains the host path.
5. **`view_attachment`:** images and text first, then PDF and `.docx` conversion. Test: chunking, mislabelled types, size limits, scanned, encrypted and corrupt files, and conversion timeouts.
6. **README,** covering Google Cloud setup and a sandbox example.
7. **End-to-end check:** in Claude Code with both servers, find a message with Google's tools, download its attachment, and open it from inside a sandbox at the path the agent was given.

## Decisions made

1. **Viewing shows content,** with PDF and `.docx` files converted to plain text.
2. **One Gmail account** per server.
3. **Not publishing to PyPI for now.** We keep the package ready for it: `gmail-attachments-mcp-server` appears to be free, and the dependencies chosen here have permissive licences. `gmail-attachments-mcp` is taken by a similar project.
4. **Red-green TDD throughout,** except where it's impractical.

## Sources

- [Gmail MCP server setup](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server) and [tool reference](https://developers.google.com/workspace/gmail/api/reference/mcp)
- [Gmail API messages](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages) and [attachments.get](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages.attachments/get)
- [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) and [OAuth token expiry](https://developers.google.com/identity/protocols/oauth2)
- [Personal, Internal and External projects](https://support.google.com/cloud/answer/15549945)
- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [gmail-attachments-mcp on PyPI](https://pypi.org/project/gmail-attachments-mcp/)
- [pypdf](https://pypi.org/project/pypdf/) and [python-docx](https://pypi.org/project/python-docx/)
