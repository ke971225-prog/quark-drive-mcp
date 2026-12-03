# Quark Drive MCP (`quark-drive-mcp`)

Standalone `stdio` and Streamable HTTP MCP server for **Quark Drive (夸克网盘)**, powered by `rclone` + AList/OpenList WebDAV with 16MB streaming chunks and zero persistent disk cache.

## Features

- `quark_status`: Check Quark Drive WebDAV remote and `rclone.conf` health
- `quark_list`: List files and folders inside Quark Drive
- `quark_mkdir`: Create folders on Quark Drive
- `quark_upload`: Upload local files, HTTP(S) media URLs, inline UTF-8 text, or base64 payloads
- `quark_download`: Pull files as UTF-8 text or base64 (<=4MB)
- **Dual Transport**: Run locally over `--stdio` or host on a VPS over Streamable HTTP (`/mcp`, `/mcp/<token>`, or `?token=<token>`)

## Quick Start

1. Run AList or OpenList (e.g. port `5244`) and add a **Quark** storage mounted at `/quark` using your Quark web Cookie.
2. Bind `rclone` to AList WebDAV:
   ```bash
   ALIST_WEBDAV_PASS='your-alist-password' bash setup_quark.sh
   ```
3. Run `quark_drive_mcp.py --stdio` locally or `python3 quark_drive_mcp.py` on a VPS.
4. For full step-by-step instructions for AI Agents (including Quark Cookie & WebDAV pitfalls), see [`AGENT_SETUP.md`](./AGENT_SETUP.md).

## License

MIT — see [`LICENSE`](./LICENSE).
