#!/usr/bin/env python3
"""
Quark Drive MCP Server (Dual Transport: stdio & Streamable HTTP)
Backed by rclone + AList/OpenList WebDAV with 16MB streaming chunks and zero disk cache.
"""
import argparse
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RCLONE_CONF = Path(os.environ.get("RCLONE_CONFIG", str(BASE_DIR / "rclone.conf")))
TOKEN_FILE = Path(os.environ.get("QUARK_MCP_TOKEN_FILE", str(BASE_DIR / "mcp_bearer_token.txt")))
REMOTE_NAME = os.environ.get("QUARK_REMOTE", "quark").rstrip(":")
DEFAULT_FOLDER = os.environ.get("QUARK_DEFAULT_FOLDER", "Agent_Hub")
HOST = os.environ.get("QUARK_MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("QUARK_MCP_PORT", "3097"))
MAX_INLINE_BYTES = 4 * 1024 * 1024


def load_bearer_token() -> str:
    env_tok = os.environ.get("QUARK_MCP_BEARER_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if not TOKEN_FILE.exists():
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(secrets.token_urlsafe(32) + "\n", encoding="utf-8")
        try:
            os.chmod(TOKEN_FILE, 0o600)
        except OSError:
            pass
    return TOKEN_FILE.read_text(encoding="utf-8").strip()


def run_rclone(args, timeout=300):
    cmd = ["rclone", "--config", str(RCLONE_CONF)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout, proc.stderr


def configured_remotes():
    if not RCLONE_CONF.exists():
        return []
    rc, out, _ = run_rclone(["listremotes"], timeout=15)
    if rc != 0:
        return []
    return [line.strip().rstrip(":") for line in out.splitlines() if line.strip()]


def sanitize_rel_path(path_str, default=""):
    clean = (path_str or "").strip().strip("/\\").replace("..", "")
    return clean or default


def tool_quark_status():
    active = configured_remotes()
    return {
        "ok": True,
        "remote_name": REMOTE_NAME,
        "authorized": REMOTE_NAME in active,
        "configured_remotes": active,
        "rclone_config_exists": RCLONE_CONF.exists(),
        "disk_cache": "NONE (16MB chunk streaming, temp files purged immediately)",
    }


def tool_quark_list(folder=DEFAULT_FOLDER):
    active = configured_remotes()
    if REMOTE_NAME not in active:
        return {"ok": False, "error": f"Remote '{REMOTE_NAME}' not configured yet. Configured: {active}"}
    rel = sanitize_rel_path(folder, DEFAULT_FOLDER)
    rc, out, err = run_rclone(["lsjson", f"{REMOTE_NAME}:{rel}"], timeout=45)
    if rc != 0:
        return {"ok": False, "error": err.strip() or f"rclone exit {rc}"}
    items = json.loads(out or "[]")
    simplified = [
        {"name": i.get("Name"), "size": i.get("Size"), "is_dir": i.get("IsDir"), "mod_time": i.get("ModTime")}
        for i in items
    ]
    return {"ok": True, "remote": REMOTE_NAME, "folder": rel, "count": len(simplified), "items": simplified}


def tool_quark_mkdir(folder):
    active = configured_remotes()
    if REMOTE_NAME not in active:
        return {"ok": False, "error": f"Remote '{REMOTE_NAME}' not configured yet."}
    rel = sanitize_rel_path(folder)
    if not rel:
        return {"ok": False, "error": "folder is required"}
    rc, _, err = run_rclone(["mkdir", f"{REMOTE_NAME}:{rel}"], timeout=30)
    return {"ok": rc == 0, "remote": REMOTE_NAME, "folder": rel, "error": err.strip() if rc != 0 else ""}


def tool_quark_upload(source="", remote_folder=DEFAULT_FOLDER, filename="", content_text="", content_base64=""):
    active = configured_remotes()
    if REMOTE_NAME not in active:
        return {"ok": False, "error": f"Remote '{REMOTE_NAME}' not configured yet."}
    rel_folder = sanitize_rel_path(remote_folder, DEFAULT_FOLDER)
    tmp_dir = Path(tempfile.mkdtemp(prefix="quark_mcp_"))
    try:
        if content_text:
            final_name = Path(filename.strip() or "note.txt").name
            local_file = tmp_dir / final_name
            local_file.write_text(content_text, encoding="utf-8")
        elif content_base64:
            final_name = Path(filename.strip() or "asset.bin").name
            local_file = tmp_dir / final_name
            local_file.write_bytes(base64.b64decode(content_base64))
        elif source.startswith(("http://", "https://")):
            parsed = urllib.parse.urlparse(source)
            inferred_name = os.path.basename(parsed.path) or "asset.bin"
            final_name = Path(filename.strip() or inferred_name).name
            local_file = tmp_dir / final_name
            req = urllib.request.Request(source, headers={"User-Agent": "Mozilla/5.0 QuarkDriveMCP/1.0"})
            with urllib.request.urlopen(req, timeout=180) as resp, open(local_file, "wb") as f:
                shutil.copyfileobj(resp, f, length=1024 * 1024)
        else:
            src_path = Path(source)
            if not src_path.is_file():
                return {"ok": False, "error": f"Source file not found: {source}"}
            final_name = Path(filename.strip() or src_path.name).name
            local_file = tmp_dir / final_name
            shutil.copy2(src_path, local_file)

        size_bytes = local_file.stat().st_size
        dest = f"{REMOTE_NAME}:{rel_folder}/{final_name}"
        rc, _, err = run_rclone(
            ["copyto", str(local_file), dest, "--buffer-size", "16M", "--transfers", "2"],
            timeout=300,
        )
        return {
            "ok": rc == 0,
            "filename": final_name,
            "dest": dest,
            "size_bytes": size_bytes,
            "temp_purged": True,
            "error": err.strip() if rc != 0 else "",
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def tool_quark_download(remote_path, mode="auto"):
    active = configured_remotes()
    if REMOTE_NAME not in active:
        return {"ok": False, "error": f"Remote '{REMOTE_NAME}' not configured yet."}
    clean_rel = sanitize_rel_path(remote_path)
    if not clean_rel:
        return {"ok": False, "error": "remote_path is required"}
    if mode == "link":
        rc, out, err = run_rclone(["link", f"{REMOTE_NAME}:{clean_rel}"], timeout=45)
        return {"ok": rc == 0, "remote": REMOTE_NAME, "remote_path": clean_rel, "link": out.strip(), "error": err.strip() if rc != 0 else ""}

    tmp_dir = Path(tempfile.mkdtemp(prefix="quark_dl_"))
    try:
        local_file = tmp_dir / Path(clean_rel).name
        rc, _, err = run_rclone(["copyto", f"{REMOTE_NAME}:{clean_rel}", str(local_file), "--buffer-size", "16M"], timeout=180)
        if rc != 0 or not local_file.is_file():
            return {"ok": False, "error": err.strip() or f"rclone exit {rc}"}
        raw = local_file.read_bytes()
        size_bytes = len(raw)
        if size_bytes > MAX_INLINE_BYTES:
            rc_l, out_l, _ = run_rclone(["link", f"{REMOTE_NAME}:{clean_rel}"], timeout=30)
            return {
                "ok": False,
                "size_bytes": size_bytes,
                "temp_purged": True,
                "link": out_l.strip() if rc_l == 0 else "",
                "error": "File exceeds 4MB inline MCP limit; use mode='link' or download directly via AList.",
            }
        if mode in ("auto", "text"):
            try:
                return {
                    "ok": True,
                    "remote": REMOTE_NAME,
                    "remote_path": clean_rel,
                    "size_bytes": size_bytes,
                    "temp_purged": True,
                    "encoding": "utf-8",
                    "content_text": raw.decode("utf-8"),
                }
            except UnicodeDecodeError:
                if mode == "text":
                    return {"ok": False, "temp_purged": True, "error": "File is binary; use mode='base64'"}
        return {
            "ok": True,
            "remote": REMOTE_NAME,
            "remote_path": clean_rel,
            "size_bytes": size_bytes,
            "temp_purged": True,
            "encoding": "base64",
            "content_base64": base64.b64encode(raw).decode("ascii"),
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


MCP_TOOLS = [
    {
        "name": "quark_status",
        "description": "Check whether the Quark Drive rclone/AList WebDAV remote is configured and ready.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "quark_list",
        "description": "List files and subfolders inside a Quark Drive folder.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "folder": {"type": "string", "default": DEFAULT_FOLDER},
            },
        },
    },
    {
        "name": "quark_mkdir",
        "description": "Create a folder on Quark Drive.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "folder": {"type": "string", "description": "Folder path on Quark Drive"},
            },
            "required": ["folder"],
        },
    },
    {
        "name": "quark_upload",
        "description": "Upload a local file, HTTP(S) URL, UTF-8 text, or base64 payload to Quark Drive.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "HTTP(S) URL or local file path"},
                "remote_folder": {"type": "string", "default": DEFAULT_FOLDER},
                "filename": {"type": "string", "default": ""},
                "content_text": {"type": "string", "default": ""},
                "content_base64": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "quark_download",
        "description": "Download a file from Quark Drive (UTF-8 text/base64 for <=4MB, or share link).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "remote_path": {"type": "string", "description": "Path inside Quark Drive, e.g. Agent_Hub/note.md"},
                "mode": {"type": "string", "enum": ["auto", "text", "base64", "link"], "default": "auto"},
            },
            "required": ["remote_path"],
        },
    },
]


def handle_mcp_rpc(payload):
    method = payload.get("method", "")
    req_id = payload.get("id")
    params = payload.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "quark-drive-mcp", "version": "1.0.0"},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "quark_status":
                res = tool_quark_status()
            elif name == "quark_list":
                res = tool_quark_list(args.get("folder", DEFAULT_FOLDER))
            elif name == "quark_mkdir":
                res = tool_quark_mkdir(args["folder"])
            elif name == "quark_upload":
                res = tool_quark_upload(
                    args.get("source", ""),
                    args.get("remote_folder", DEFAULT_FOLDER),
                    args.get("filename", ""),
                    args.get("content_text", ""),
                    args.get("content_base64", ""),
                )
            elif name == "quark_download":
                res = tool_quark_download(args["remote_path"], args.get("mode", "auto"))
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                    "isError": not bool(res.get("ok", True)),
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}}


def make_http_handler(bearer_token: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, code, data):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _check_auth(self):
            auth = self.headers.get("Authorization", "")
            token_q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("token", [""])[0]
            if auth == f"Bearer {bearer_token}" or token_q == bearer_token:
                return True
            self._send_json(401, {"ok": False, "error": "Unauthorized"})
            return False

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(200, tool_quark_status())
                return
            if not self._check_auth():
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id")
            self.end_headers()

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            url_authed = parsed.path == f"/mcp/{bearer_token}"
            if not url_authed and not self._check_auth():
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            payload = json.loads(raw)
            if parsed.path == "/mcp" or url_authed:
                resp = handle_mcp_rpc(payload)
                if resp is None:
                    self.send_response(204)
                    self.end_headers()
                else:
                    self._send_json(200, resp)
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

    return Handler


def run_stdio():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_mcp_rpc(payload)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Quark Drive MCP Server")
    parser.add_argument("--stdio", action="store_true", help="Run over stdio instead of HTTP")
    args = parser.parse_args()
    if args.stdio or os.environ.get("MCP_TRANSPORT", "").lower() == "stdio":
        run_stdio()
    else:
        token = load_bearer_token()
        srv = ThreadingHTTPServer((HOST, PORT), make_http_handler(token))
        print(f"[Quark Drive MCP] Listening on http://{HOST}:{PORT}/mcp")
        srv.serve_forever()
