# Agent Setup Guide (`quark-drive-mcp`)

> **Target Audience**: Any AI Agent (Antigravity, Claude Code, Codex, Cursor, Gemini CLI) deploying or connecting `quark-drive-mcp`.

## 1. Prerequisites

- Python 3.10+ (standard library only; no `pip install` needed).
- `rclone` installed and available in `PATH`.
- **AList** (or **OpenList**) running locally or on the same VPS (default port `5244`), with a Quark Drive storage mounted at `/quark`.

## 2. Step-by-Step Setup

1. **Mount Quark Drive in AList / OpenList**:
   - Log into `https://pan.quark.cn/` in a browser, open DevTools (`F12`) -> Network -> copy the `Cookie` header from any API request.
   - In AList Admin UI -> Storages -> Add -> **Quark**, set Mount Path to `/quark` and paste your Cookie.
   - Ensure the AList WebDAV user (`admin`) has WebDAV read/write permissions enabled.
2. **Clone this repository** and copy `.env.example` to `.env`.
3. **Create `rclone.conf`** pointing to AList WebDAV:
   ```bash
   ALIST_WEBDAV_PASS='YOUR_ALIST_PASSWORD' bash setup_quark.sh
   ```
4. **Register in `mcp_config.json` (Local `--stdio` mode)**:
   ```json
   {
     "mcpServers": {
       "quark-drive": {
         "command": "python",
         "args": ["-X", "utf8", "/ABS/PATH/TO/quark_drive_mcp.py", "--stdio"],
         "env": {
           "RCLONE_CONFIG": "/ABS/PATH/TO/rclone.conf"
         }
       }
     }
   }
   ```
5. **Or run as VPS Streamable HTTP service**:
   ```bash
   python3 quark_drive_mcp.py
   ```
   Expose `http://127.0.0.1:3097/mcp` via Cloudflare Tunnel (`cloudflared`) or Nginx TLS.

## 3. Verification Smoke Test

```bash
python -X utf8 -m py_compile quark_drive_mcp.py
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1.0"}}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' | python -X utf8 quark_drive_mcp.py --stdio
```

Expected: `initialize` returns `quark-drive-mcp`, `tools/list` returns 5 tools (`quark_status`, `quark_list`, `quark_mkdir`, `quark_upload`, `quark_download`).

## 4. Known Pitfalls & Fixes

| Pitfall | Symptom | Fix |
| :--- | :--- | :--- |
| **Quark Cookie expiration** | AList returns HTTP 401 / 403 or empty directory | Re-copy fresh `Cookie` from `pan.quark.cn` DevTools and update the `/quark` storage in AList. |
| **Missing WebDAV permission in AList** | `403 Forbidden` when `rclone` connects to `/dav/quark` | In AList Admin -> Users -> Edit `admin`, enable **WebDAV read**, **WebDAV manage**, and **WebDAV write**. |
| **Anti-hotlink `User-Agent` / `Referer` 403** | Direct HTTP downloads fail with 403 | `quark_upload` sends a browser-like `User-Agent`, and AList handles `Referer: https://pan.quark.cn/` internally. |
| **Windows GBK encoding crash** | `UnicodeEncodeError` on Chinese filenames/content | Always launch with `python -X utf8`. |
| **Headerless HTTP MCP clients** | 401 Unauthorized when client strips `Authorization` header | Connect using `https://your-host/mcp/<BEARER_TOKEN>` or `?token=<BEARER_TOKEN>`. |
