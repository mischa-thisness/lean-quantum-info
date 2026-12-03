#!/usr/bin/env python3
"""
lean_quantum_info_mcp.py — AI-Native Zero-Dependency MCP, Streamable HTTP, REST, OpenAPI 3.1 & SSE Server
for Lean-QuantumInfo (PhysProof Lean 4.32.2 compatibility fork).

Pure Python 3.11+ stdlib (zero pip packages required). Works on macOS, Windows, and Linux:
  1. Stdio MCP (default): JSON-RPC 2.0 over stdin/stdout (proxies to LQI_MCP_URL if set, else runs directly).
  2. Streamable HTTP MCP + REST API v1 + OpenAPI 3.1 + Live SSE (--http --port 18438):
     - POST /mcp                  Streamable HTTP MCP JSON-RPC 2.0 (2024-11-05 .. 2026-01-26)
     - GET  /.well-known/agent.json  Machine-readable agent discovery manifest
     - GET  /openapi.json         OpenAPI 3.1.0 specification
     - GET  /api/v1/*             Read-only inspection endpoints + Live SSE (/api/v1/events)
     - POST /api/v1/*             Lean verification, safe write, theorem stub, build & generic tool endpoints
  3. Config generator (--print-config [http|stdio|claude|cursor|antigravity|codex|vscode]).
  4. Isolated verification (--self-test): tests all read tools against the repo and all write/security/HTTP
     paths inside an ephemeral temp workspace without mutating any real repository files or user config.

Usage:
  python3 mcp/lean_quantum_info_mcp.py                                # Start stdio MCP server
  python3 mcp/lean_quantum_info_mcp.py --http --port 18438            # Start Streamable HTTP + REST + SSE
  python3 mcp/lean_quantum_info_mcp.py --print-config http            # Print MCP client JSON snippet
  python3 mcp/lean_quantum_info_mcp.py --self-test                    # Run isolated end-to-end self-test
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

SERVER_NAME = "lean-quantum-info-mcp"
# Diagnostics go to stderr only: stdout carries the stdio MCP framing.
LOG = logging.getLogger(SERVER_NAME)
SERVER_VERSION = "1.0.0"
DEFAULT_PORT = 18438
DEFAULT_HOST = "127.0.0.1"
MAX_BODY_BYTES = 4 * 1024 * 1024
# Socket timeout per HTTP connection: an idle keep-alive or a client that stops sending
# (or reading) releases its thread after this long. Tool run time is not limited by it.
HTTP_SOCKET_TIMEOUT_SECONDS = 30.0
# Each SSE stream holds one server thread for as long as the client stays connected.
MAX_SSE_SUBSCRIBERS = 16
SUPPORTED_PROTOCOLS = {
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
    "2026-01-26",
}

# The PhysProof closure is defined by the imports of this aggregator module
# (QuantumInfo/PhysProof.lean). PHYSPROOF_CLOSURE_ROOTS is only the fallback
# used when the aggregator file is missing (e.g. a checkout older than it).
PHYSPROOF_AGGREGATOR = "QuantumInfo.PhysProof"
PHYSPROOF_CLOSURE_ROOTS = [
    "QuantumInfo.Finite.MState",
    "QuantumInfo.Finite.CPTPMap.Bundled",
    "QuantumInfo.Finite.CPTPMap.CPTP",
    "QuantumInfo.Finite.Entropy.VonNeumann",
    "QuantumInfo.Finite.Entropy.SSA",
]

# Tracked lexical sorry budget for the PhysProof closure (repo-relative). The self-test
# fails unless the closure's sorry/admit/stop lines match it exactly, so the number can
# only go down, and only by editing this file in the same change that removes a sorry.
PHYSPROOF_SORRY_BUDGET_FILE = "physproof-closure-sorrys.json"

# Audit categories that leave a proof incomplete (`stop` discards the rest of a tactic block).
SORRY_LIKE_CATEGORIES = ("sorry", "admit", "stop")

# Axioms every Mathlib proof may use; lqi_check_module(print_axioms=true) flags any other.
STANDARD_AXIOMS = ("propext", "Classical.choice", "Quot.sound")

# A line at column 0 that starts one of these commands ends the preceding declaration's
# span, so trailing `example`s, `#guard_msgs`, `end` etc. are not attributed to it.
DECL_SPAN_BREAK_RX = re.compile(
    r"^(?:end\b|namespace\b|section\b|noncomputable\s+section\b|example\b|#[A-Za-z_]|open\b|variable\b|"
    r"universe\b|set_option\b|attribute\b|@\[|/--|mutual\b|deriving\b|omit\b|include\b)"
)

# Optional attribute and modifier prefix of a declaration header (leading indentation allowed).
_DECL_PREFIX = r"^\s*(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|noncomputable|partial|local|scoped|nonrec)\s+)*"

PROTECTED_WRITE_FILES = {
    "lakefile.lean",
    "lakefile.toml",
    "lake-manifest.json",
    "lean-toolchain",
    ".gitignore",
    "license",
}

# Tools whose calls are appended to the audit log (JSON Lines, git-ignored with the backups).
AUDITED_TOOLS = ("lqi_write_module", "lqi_append_theorem_stub", "lqi_restore_backup", "lqi_run_build")
# Tools that change files or run Lake; --read-only (agent_allow_writes=false) refuses them.
WRITE_TOOLS = ("lqi_write_module", "lqi_append_theorem_stub", "lqi_restore_backup", "lqi_run_build")
BACKUP_DIR_REL = ".lqi-mcp-backups"
AUDIT_LOG_REL = ".lqi-mcp-backups/audit.jsonl"
# Backup folder names: UTC stamp with microseconds (older servers wrote seconds), optional -<n>.
BACKUP_STAMP_RX = re.compile(r"^(\d{8}T\d{6})(\d{6})?Z(?:-(\d{1,6}))?$")
MAX_BACKUP_LIST = 500
HISTORY_RESOURCE_ENTRIES = 200
# Who is calling, for the audit log: "stdio", or "http <client address>" (set per request thread).
_REQUEST_CONTEXT = threading.local()
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

# Directories no tool may read or write through the path sandbox (compared case-insensitively).
PROTECTED_DIRS = (".git", ".lake", ".lqi-mcp-backups")
# Windows device names: "CON.lean" or "nul" opens a device, not a file.
WINDOWS_RESERVED_NAMES = frozenset(
    ["con", "prn", "aux", "nul", "conin$", "conout$"] + [f"{d}{i}" for d in ("com", "lpt") for i in range(1, 10)]
)

TOP_LIBRARIES = ("QuantumInfo", "ClassicalInfo", "StatMech")

DECL_KINDS = (
    "theorem",
    "lemma",
    "def",
    "irreducible_def",
    "structure",
    "class",
    "instance",
    "abbrev",
    "axiom",
    "inductive",
    "opaque",
)

DECL_LINE_RX = re.compile(
    r"^(?:@\[[^\]]+\]\s+)*"
    r"(?P<mods>(?:(?:private|protected|noncomputable|partial|unsafe|local|scoped|nonrec)\s+)*)"
    r"(?P<kind>theorem|lemma|def|irreducible_def|structure|class|instance|abbrev|axiom|inductive|opaque)\b"
    r"(?:\s+(?P<name>[^\s:(\{\[«»]+|«[^»]+»))?"
)

IMPORT_LINE_RX = re.compile(r"^\s*import\s+([A-Za-z0-9_.'`]+)")
NAMESPACE_RX = re.compile(r"^\s*namespace\s+([A-Za-z0-9_.'`]+)")
SECTION_RX = re.compile(r"^\s*section(?:\s+([A-Za-z0-9_.'`]+))?\s*$")
END_RX = re.compile(r"^\s*end(?:\s+([A-Za-z0-9_.'`]+))?\s*$")
LEAN_DIAG_RX = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<col>\d+):\s*(?P<severity>error|warning|info|information):\s*(?P<message>.*)$"
)
# One Lake build target: a library or module name (optionally `+Module`) with an optional
# `:facet`. It can never start with '-', so Lake cannot read it as an option such as
# --update, -d/--dir, -f/--file or -o, which would rewrite the manifest or leave the repo.
SAFE_TARGET_TOKEN_RX = re.compile(r"^\+?[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*(?::[A-Za-z_][A-Za-z0-9_\-]*)?$")
MAX_BUILD_TARGETS = 32
# Lake prints diagnostics severity-first: `error: path/X.lean:12:2: message`.
LAKE_DIAG_RX = re.compile(
    r"^(?P<severity>error|warning|info):\s*(?P<file>.+?):(?P<line>\d+):(?P<col>\d+):\s*(?P<message>.*)$"
)
LAKE_BAD_IMPORT_RX = re.compile(r"^error:\s*(?P<file>.+?\.lean):\s*(?P<message>bad import.*)$", re.IGNORECASE)
# Lake summary lines that repeat a failure already reported by a real diagnostic.
LAKE_META_LINE_RX = re.compile(
    r"^error:\s*(?:Lean exited with code \d+|build failed|Some required (?:targets|builds) logged failures.*|\d+ jobs? failed.*)$",
    re.IGNORECASE,
)
SORRY_WARNING_RX = re.compile(r"declaration uses ['`\u2018\u2019]sorry['`\u2018\u2019]")
SAFE_LEAN_FLAG_RX = re.compile(r"^(?:--json|--tstack=\d+)$")
LEAN_OPTION_FLAG_RX = re.compile(r"^-D(?P<name>[A-Za-z0-9_.]+)=(?P<value>true|false|\d+)$")
# -D options lqi_check_module accepts. Everything else (debug.*, warn.*, ...) is refused,
# because options such as debug.skipKernelTC or warn.sorry would make a check look
# cleaner than the kernel or the source justify.
LEAN_OPTION_POSITIVE_INT = {"maxHeartbeats", "maxRecDepth", "synthInstance.maxHeartbeats", "synthInstance.maxSize"}
LEAN_OPTION_BOOL = {"warningAsError"}
LEAN_OPTION_PREFIXES = ("pp.", "trace.", "linter.")


def lean_flag_allowed(flag: str) -> bool:
    """Whether lqi_check_module may pass this CLI flag to Lean."""
    if SAFE_LEAN_FLAG_RX.match(flag):
        return True
    m = LEAN_OPTION_FLAG_RX.match(flag)
    if not m:
        return False
    name, value = m.group("name"), m.group("value")
    if name in LEAN_OPTION_POSITIVE_INT:
        return value.isdigit() and int(value) > 0
    if name in LEAN_OPTION_BOOL:
        return value in ("true", "false")
    return name.startswith(LEAN_OPTION_PREFIXES)
VALID_LEAN_IDENT_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*$")

# Tokens that could end the stub's statement or binders and start a new Lean command
# (or a comment that hides the rest of the stub). Lean resumes at the next command
# after a parse error, so a statement like `P := rfl #eval ...` would run code.
STUB_FORBIDDEN_TOKEN_RX = re.compile(
    r":=|--|/-|-/|@\[|#[A-Za-z_]|(?<![\w.'])(?:"
    r"theorem|lemma|def|example|instance|abbrev|axiom|opaque|structure|class|inductive|"
    r"macro|macro_rules|syntax|elab|elab_rules|notation|infix|infixl|infixr|prefix|postfix|"
    r"initialize|builtin_initialize|run_cmd|run_elab|run_meta|run_tac|by_elab|set_option|attribute|"
    r"namespace|section|end|variable|universe|import|deriving|mutual|where|"
    r"private|protected|noncomputable|unsafe|partial|export|omit|include|declare_syntax_cat"
    r")(?![\w'!?])"
)

# Heuristic vacuity screen for lqi_append_theorem_stub (not a decision procedure).
TRIVIAL_STATEMENTS_NORM = {
    "true",
    "1=1",
    "0=0",
    "true∧true",
    "true∨false",
    "false→false",
    "∀x,x=x",
    "∀(x:_),x=x",
}

SECRET_KEY_SUBSTRINGS = ("token", "secret", "password", "passwd", "api_key", "apikey", "credential")

# Host header values the HTTP server answers to (with the server's own port). Anything
# else, e.g. a DNS-rebinding name, needs an explicit agent_allowed_hosts entry.
LOOPBACK_HOST_NAMES = ("127.0.0.1", "localhost", "[::1]")

# User-supplied regexes run in a separate, killable process: CPython's re holds the
# GIL, so a catastrophic pattern would otherwise freeze the whole server.
MAX_REGEX_PATTERN_LENGTH = 256
REGEX_TIMEOUT_SECONDS = 5.0
_REGEX_WORKER_SRC = (
    "import json, re, sys\n"
    "d = json.loads(sys.stdin.buffer.read().decode('utf-8'))\n"
    "try:\n"
    "    rx = re.compile(d['pattern'], d['flags'])\n"
    "except re.error as exc:\n"
    "    sys.stdout.write(json.dumps({'error': str(exc)}))\n"
    "    sys.exit(0)\n"
    "hits = [i for i, row in enumerate(d['rows']) if any(rx.search(t) for t in row)]\n"
    "sys.stdout.write(json.dumps({'hits': hits}))\n"
)


# ---------------------------------------------------------------------------
# Configuration, Security & Path Sandbox Helpers
# ---------------------------------------------------------------------------

def default_repo_root() -> Path:
    env_root = os.environ.get("LQI_REPO_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


APP_DIR_NAME = "lean-quantum-info"


def platform_config_dir(
    platform: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Per-OS directory for config.json and the HTTP token file.

    Windows: %APPDATA%\\lean-quantum-info; macOS: ~/Library/Application Support/lean-quantum-info;
    elsewhere: $XDG_CONFIG_HOME/lean-quantum-info or ~/.config/lean-quantum-info.
    Upgrade path: if the old location ~/.config/lean-quantum-info exists and the new one
    does not, the old one keeps being used, so existing configs and tokens still apply.
    """
    platform = platform if platform is not None else sys.platform
    env = env if env is not None else dict(os.environ)
    home = home if home is not None else Path.home()
    legacy = home / ".config" / APP_DIR_NAME
    if platform.startswith("win"):
        appdata = env.get("APPDATA", "").strip()
        preferred = Path(appdata) / APP_DIR_NAME if appdata else legacy
    elif platform == "darwin":
        preferred = home / "Library" / "Application Support" / APP_DIR_NAME
    else:
        xdg = env.get("XDG_CONFIG_HOME", "").strip()
        preferred = Path(xdg) / APP_DIR_NAME if xdg and Path(xdg).is_absolute() else legacy
    if preferred != legacy and legacy.is_dir() and not preferred.exists():
        return legacy
    return preferred


def default_config_path() -> Path:
    env_cfg = os.environ.get("LQI_CONFIG_PATH", "").strip()
    if env_cfg:
        return Path(env_cfg).expanduser()
    return platform_config_dir() / "config.json"


def display_path(path: Path) -> str:
    """Show ``path`` with the home directory abbreviated to '~' (keeps user names out of output)."""
    try:
        return "~/" + path.resolve().relative_to(Path.home().resolve()).as_posix()
    except (ValueError, OSError, RuntimeError):
        return str(path)


TOKEN_FILE_NAME = "http-token"


def default_token_path(config_path: Optional[Path] = None) -> Path:
    """Where the HTTP bearer token lives when it is not given inline.

    LQI_MCP_TOKEN_FILE wins; otherwise the token sits next to the runtime config
    (``http-token`` in :func:`platform_config_dir` by default).
    """
    env_file = os.environ.get("LQI_MCP_TOKEN_FILE", "").strip()
    if env_file:
        return Path(env_file).expanduser()
    cfg = config_path if config_path is not None else default_config_path()
    return cfg.parent / TOKEN_FILE_NAME


def read_token_file(path: Path) -> str:
    """Return the first non-empty line of a token file, or "" if it is missing or unreadable."""
    try:
        if not path.is_file():
            return ""
        if os.name != "nt":
            try:
                if path.stat().st_mode & 0o077:
                    sys.stderr.write(
                        f"[{SERVER_NAME}] warning: token file {path} is readable by other users; run 'chmod 600' on it.\n"
                    )
            except OSError:
                pass
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                return line.strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return ""


def write_token_file(path: Path, token: str) -> None:
    """Write a token to ``path`` readable only by the current user (0600 on POSIX).

    On Windows the file inherits the ACL of the user profile directory, which is
    private to the user by default.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass


def ensure_http_token(config: Dict[str, Any]) -> Tuple[str, str]:
    """Make sure HTTP mode has a bearer token; generate and persist one if none is configured.

    Returns ``(source, token_file)`` where source is "configured" or "generated".
    """
    token = str(config.get("agent_remote_token", "") or "").strip()
    token_file = str(config.get("agent_remote_token_file", "") or "")
    if token:
        return "configured", token_file
    path = Path(token_file) if token_file else default_token_path(Path(config["config_path"]))
    token = secrets.token_urlsafe(32)
    write_token_file(path, token)
    config["agent_remote_token"] = token
    config["agent_remote_token_file"] = str(path)
    return "generated", str(path)


def resolve_client_token() -> str:
    """Token the stdio proxy sends: LQI_MCP_TOKEN, else the token file the server writes."""
    token = os.environ.get("LQI_MCP_TOKEN", "").strip()
    if token:
        return token
    return read_token_file(default_token_path())


def _parse_bool(val: Any, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    return default


class ToolArgumentError(ValueError):
    """A tool argument has the wrong type or value; reported to the caller as invalid_argument."""

    def __init__(self, argument: str, detail: str) -> None:
        super().__init__(f"{argument}: {detail}")
        self.argument = argument
        self.detail = detail


def _int_arg(args: Dict[str, Any], key: str, default: int, lo: Optional[int] = None, hi: Optional[int] = None) -> int:
    """Read an integer tool argument and clamp it to [lo, hi].

    Missing, null and blank values give ``default``; numeric strings ("25") and integral
    floats (25.0) are accepted, since LLM clients send both. Booleans, fractions and any
    other value raise ToolArgumentError instead of escaping as a crash.
    """
    val = args.get(key)
    if val is None or (isinstance(val, str) and not val.strip()):
        n = default
    elif isinstance(val, bool):
        raise ToolArgumentError(key, "expected an integer, got a boolean")
    elif isinstance(val, int):
        n = val
    elif isinstance(val, float):
        if not val.is_integer():  # also rejects nan and inf
            raise ToolArgumentError(key, f"expected an integer, got {val!r}")
        n = int(val)
    elif isinstance(val, str):
        try:
            n = int(val.strip(), 10)
        except ValueError:
            raise ToolArgumentError(key, f"expected an integer, got {val[:40]!r}") from None
    else:
        raise ToolArgumentError(key, f"expected an integer, got {type(val).__name__}")
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


def load_runtime_config(
    config_path: Optional[Path] = None,
    overrides: Optional[Dict[str, Any]] = None,
    *,
    http_mode: bool = False,
) -> Dict[str, Any]:
    """Resolve runtime config from the config file, environment and CLI overrides.

    In HTTP mode writes default to OFF: writing a .lean file and then checking or
    building it runs arbitrary code (#eval), so a network-reachable server only
    allows it when agent_allow_writes / LQI_ALLOW_WRITES / --allow-writes says so.

    agent_allow_exec (LQI_ALLOW_EXEC, default true) gates every tool that starts Lean
    or Lake (lqi_check_module, lqi_run_build, post-write verification). Lean
    elaborates the lakefile and the target file, both of which can run code, so
    --read-only turns it off together with writes.
    """
    cfg_file = config_path if config_path is not None else default_config_path()
    data: Dict[str, Any] = {}
    try:
        if cfg_file.exists():
            parsed = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                data.update(parsed)
    except Exception:
        pass

    repo = data.get("repo_root") or str(default_repo_root())
    if os.environ.get("LQI_REPO_ROOT", "").strip():
        repo = os.environ["LQI_REPO_ROOT"].strip()

    mcp_enabled = _parse_bool(data.get("agent_mcp_enabled", True), True)
    if "LQI_MCP_ENABLED" in os.environ:
        mcp_enabled = _parse_bool(os.environ["LQI_MCP_ENABLED"], mcp_enabled)

    writes_default = not http_mode
    allow_writes = _parse_bool(data.get("agent_allow_writes", writes_default), writes_default)
    if "LQI_ALLOW_WRITES" in os.environ:
        allow_writes = _parse_bool(os.environ["LQI_ALLOW_WRITES"], allow_writes)

    allow_exec = _parse_bool(data.get("agent_allow_exec", True), True)
    if "LQI_ALLOW_EXEC" in os.environ:
        allow_exec = _parse_bool(os.environ["LQI_ALLOW_EXEC"], allow_exec)

    token = str(data.get("agent_remote_token", "") or "").strip()
    if "LQI_MCP_TOKEN" in os.environ:
        token = os.environ["LQI_MCP_TOKEN"].strip()

    # Token file: CLI override > LQI_MCP_TOKEN_FILE > config "agent_remote_token_file" > default.
    token_file_raw = ""
    if overrides and overrides.get("agent_remote_token_file"):
        token_file_raw = str(overrides["agent_remote_token_file"])
    elif os.environ.get("LQI_MCP_TOKEN_FILE", "").strip():
        token_file_raw = os.environ["LQI_MCP_TOKEN_FILE"].strip()
    elif str(data.get("agent_remote_token_file", "") or "").strip():
        token_file_raw = str(data["agent_remote_token_file"]).strip()
    token_file = Path(token_file_raw).expanduser() if token_file_raw else cfg_file.parent / TOKEN_FILE_NAME
    if overrides and overrides.get("agent_remote_token_file"):
        # An explicit --token-file wins over inline/env tokens (if it holds one; else it is generated there).
        token = read_token_file(token_file)
    elif not token:
        token = read_token_file(token_file)

    audit_log = _parse_bool(data.get("agent_audit_log", True), True)
    if "LQI_MCP_AUDIT_LOG" in os.environ:
        audit_log = _parse_bool(os.environ["LQI_MCP_AUDIT_LOG"], audit_log)

    allowed_hosts = _parse_host_list(data.get("agent_allowed_hosts", []))
    if "LQI_MCP_ALLOWED_HOSTS" in os.environ:
        allowed_hosts = _parse_host_list(os.environ["LQI_MCP_ALLOWED_HOSTS"])

    timeout_s = 120
    try:
        timeout_s = max(5, min(1800, int(data.get("lake_timeout_seconds", 120))))
    except Exception:
        timeout_s = 120

    resolved: Dict[str, Any] = {
        "repo_root": str(Path(repo).expanduser().resolve()),
        "config_path": str(cfg_file),
        "agent_mcp_enabled": mcp_enabled,
        "agent_allow_writes": allow_writes,
        "agent_allow_exec": allow_exec,
        "agent_remote_token": token,
        "agent_remote_token_file": str(token_file),
        "agent_allowed_hosts": allowed_hosts,
        "agent_audit_log": audit_log,
        "lake_timeout_seconds": timeout_s,
    }
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                resolved[k] = v
    resolved["repo_root"] = str(Path(resolved["repo_root"]).expanduser().resolve())
    return resolved


def _split_host_header(value: str) -> Optional[Tuple[str, Optional[int]]]:
    """Split a Host header into (lower-case name, port or None); None if malformed."""
    v = (value or "").strip().lower()
    if not v:
        return None
    if v.startswith("["):
        end = v.find("]")
        if end == -1:
            return None
        name, rest = v[: end + 1], v[end + 1 :]
        if not rest:
            return name, None
        if not rest.startswith(":"):
            return None
        port_s = rest[1:]
    elif v.count(":") == 1:
        name, port_s = v.split(":")
    elif ":" in v:
        return None  # unbracketed IPv6 is not a valid Host value
    else:
        return v.rstrip("."), None
    if not port_s.isdigit() or not name:
        return None
    return name.rstrip("."), int(port_s)


def host_header_allowed(value: Optional[str], port: int, bind_host: str, extra_hosts: Iterable[str]) -> bool:
    """DNS-rebinding defence: accept only Host values that name this server.

    Loopback names (and the bind address, if specific) must carry the server's port.
    Entries in ``extra_hosts`` (agent_allowed_hosts / LQI_MCP_ALLOWED_HOSTS, for a
    reverse proxy) match any port when given as ``name`` or one port as ``name:port``.
    """
    parsed = _split_host_header(value or "")
    if parsed is None:
        return False
    name, hport = parsed
    effective_port = hport if hport is not None else 80
    local_names = set(LOOPBACK_HOST_NAMES)
    bh = (bind_host or "").strip().lower()
    if bh and bh not in ("0.0.0.0", "::"):
        local_names.add(f"[{bh}]" if ":" in bh else bh)
    if name in local_names and effective_port == port:
        return True
    for entry in extra_hosts:
        ep = _split_host_header(str(entry))
        if ep is None:
            continue
        en, eport = ep
        if en == name and (eport is None or eport == effective_port):
            return True
    return False


def is_loopback_host(host: Optional[str]) -> bool:
    """True for localhost and loopback IP literals (127.0.0.0/8, ::1)."""
    h = (host or "").strip().strip("[]").lower().rstrip(".")
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


IDENTITY_NONCE_RX = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


def identity_proof(token: str, nonce: str, address: str) -> str:
    """Token-bound answer to an identity challenge; only a holder of the token can produce it.

    ``address`` is the server's own socket address for the connection (see
    :func:`sockaddr_label`). Binding it in means a process that squats another
    address (e.g. [::1]:<port> while the server listens on 127.0.0.1:<port>, both
    reached via "localhost") cannot relay the challenge to the real server and pass.
    """
    msg = b"lqi-identity-v2:" + nonce.encode("utf-8") + b"|" + address.encode("utf-8")
    return hmac.new(token.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def sockaddr_label(sockaddr: Any) -> str:
    """Canonical "ip:port" / "[ipv6]:port" for a socket address tuple (IPv4-mapped IPv6 shown as IPv4)."""
    try:
        ip = ipaddress.ip_address(str(sockaddr[0]).split("%", 1)[0])
        port = int(sockaddr[1])
    except (ValueError, TypeError, IndexError):
        return ""
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return f"[{ip.compressed}]:{port}" if ip.version == 6 else f"{ip}:{port}"


def _parse_host_list(val: Any) -> List[str]:
    if isinstance(val, str):
        items = val.split(",")
    elif isinstance(val, (list, tuple)):
        items = [str(x) for x in val]
    else:
        return []
    return [x.strip() for x in items if x and x.strip()]


def find_executable(name: str) -> Optional[str]:
    """Absolute path of a toolchain binary (lake, lean, elan), never one from the current directory.

    shutil.which and CreateProcess on Windows look in the current directory before PATH,
    so a lake.exe or elan.exe shipped in an inspected checkout would run. This searches
    only absolute PATH entries other than the current directory, then $ELAN_HOME/bin
    (default ~/.elan/bin), and on Windows only .exe/.com files (no .bat/.cmd shims).
    """
    try:
        cwd: Optional[Path] = Path.cwd().resolve()
    except OSError:
        cwd = None
    exts = (".exe", ".com") if os.name == "nt" else ("",)
    dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d.strip()]
    elan_home = os.environ.get("ELAN_HOME", "").strip()
    try:
        dirs.append(str(Path(elan_home).expanduser() / "bin") if elan_home else str(Path.home() / ".elan" / "bin"))
    except RuntimeError:  # no home directory
        pass
    for d in dirs:
        base = Path(d.strip().strip('"')).expanduser()
        if not base.is_absolute():
            continue  # "." and other relative entries mean "the current directory"
        try:
            base = base.resolve()
        except OSError:
            continue
        if cwd is not None and base == cwd:
            continue
        for ext in exts:
            cand = base / (name + ext)
            try:
                if cand.is_file() and os.access(cand, os.X_OK):
                    return str(cand)
            except OSError:
                continue
    return None


def run_text_command(cmd: List[str], **kwargs: Any) -> "subprocess.CompletedProcess[str]":
    """subprocess.run with captured output decoded as UTF-8, never the ANSI code page.

    Lean, Lake and elan print UTF-8 (goals are full of ℝ, ρ, ⊗). ``text=True`` alone
    decodes with the locale encoding, which on Windows is cp1252 and raises on bytes
    such as 0x81 (part of ρ) or 0x9D (part of ℝ). Undecodable bytes become U+FFFD.
    """
    kwargs.setdefault("check", False)
    proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", **kwargs)
    proc.stdout = proc.stdout or ""
    proc.stderr = proc.stderr or ""
    return proc


def configure_stdio_utf8() -> None:
    """Make the process's text streams speak UTF-8 regardless of the OS code page.

    MCP stdio framing is UTF-8 JSON, one message per line. On Windows the console and
    pipe encoding defaults to the ANSI code page, so without this ρ/ℝ in a request
    crashes the server and ⊗ turns into mojibake in written .lean files. stdout also
    emits bare '\\n' so the line framing is identical on every OS.
    """
    for name, kw in (
        ("stdin", {"encoding": "utf-8", "errors": "strict"}),
        ("stdout", {"encoding": "utf-8", "errors": "strict", "newline": "\n"}),
        ("stderr", {"encoding": "utf-8", "errors": "backslashreplace"}),
    ):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(**kw)
        except (ValueError, OSError):
            pass


def iter_stdin_messages() -> Any:
    """Yield ``(line, error)`` for each stdin line, decoding raw bytes as UTF-8.

    ``error`` is a message when the line is not valid UTF-8 (the caller answers with a
    JSON-RPC parse error instead of dying on UnicodeDecodeError).
    """
    buf = getattr(sys.stdin, "buffer", None)
    if buf is None:
        for raw in sys.stdin:
            yield raw, None
        return
    for raw_bytes in buf:
        try:
            yield raw_bytes.decode("utf-8"), None
        except UnicodeDecodeError as exc:
            yield "", f"Request is not valid UTF-8: {exc}"


def decode_source(data: bytes) -> Tuple[str, str]:
    """Decode a source file's bytes to ``(text with '\\n' newlines, original line ending)``.

    The line ending is "\\r\\n" when the file uses CRLF, else "\\n". Edits work on the
    normalised text and :func:`write_source` puts the original style back.
    """
    text = data.decode("utf-8", errors="replace")
    eol = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), eol


def normalize_newlines(text: str) -> str:
    """Turn CRLF from a client into '\\n' so it matches the normalised file text."""
    return text.replace("\r\n", "\n")


def write_source(path: Path, text: str, eol: str = "\n") -> int:
    """Write ``text`` (with '\\n' newlines) as UTF-8 using ``eol``, byte-exact on every OS.

    ``Path.write_text`` translates '\\n' to os.linesep, which turned every edited file
    into CRLF on Windows. Returns the number of bytes written.
    """
    data = (text.replace("\n", eol) if eol != "\n" else text).encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(data)
    return len(data)


def encode_source(text: str, eol: str = "\n") -> bytes:
    """The bytes :func:`write_source` writes for ``text`` and ``eol``."""
    return (text.replace("\n", eol) if eol != "\n" else text).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def diff_line_stats(diff_lines: Iterable[str]) -> Tuple[int, int]:
    """(lines added, lines removed) of a unified diff, without its ---/+++ file headers.

    Headers are skipped by position (everything before the first @@ hunk), because a
    removed Lean comment line also starts with "---".
    """
    added = removed = 0
    in_hunk = False
    for ln in diff_lines:
        if ln.startswith("@@"):
            in_hunk = True
        elif not in_hunk:
            continue
        elif ln.startswith("+"):
            added += 1
        elif ln.startswith("-"):
            removed += 1
    return added, removed


def regex_match_isolated(
    pattern: str,
    flags: int,
    rows: List[List[str]],
    timeout: float = REGEX_TIMEOUT_SECONDS,
) -> Tuple[Optional[Set[int]], Optional[str], str]:
    """Return indices of rows where any string matches ``pattern``, computed in a child process.

    Returns ``(hits, None, "")`` on success or ``(None, error_code, detail)``.
    """
    if len(pattern) > MAX_REGEX_PATTERN_LENGTH:
        return None, "regex_too_long", f"Regex patterns are limited to {MAX_REGEX_PATTERN_LENGTH} characters."
    if not sys.executable:
        return None, "regex_unavailable", "No Python interpreter path available to run the regex worker."
    payload = json.dumps({"pattern": pattern, "flags": int(flags), "rows": rows}).encode("utf-8")
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-c", _REGEX_WORKER_SRC],
            input=payload,
            capture_output=True,
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return None, "regex_timeout", f"Pattern did not finish within {timeout:g}s (likely catastrophic backtracking)."
    except OSError as exc:
        return None, "regex_worker_failed", str(exc)
    try:
        out = json.loads(proc.stdout.decode("utf-8"))
    except Exception:
        return None, "regex_worker_failed", proc.stderr.decode("utf-8", errors="replace")[-400:]
    if "error" in out:
        return None, "invalid_regex", str(out["error"])
    return {int(i) for i in out.get("hits", [])}, None, ""


def redact_secrets(obj: Any) -> Any:
    if isinstance(obj, dict):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(sub in kl for sub in SECRET_KEY_SUBSTRINGS):
                out[k] = "***REDACTED***" if v else ""
            else:
                out[k] = redact_secrets(v)
        return out
    if isinstance(obj, list):
        return [redact_secrets(x) for x in obj]
    return obj


def client_path(raw: Any, repo_root: Path) -> str:
    """A local path as shown to API clients: repo-relative, else ~-relative (see display_path)."""
    text = str(raw or "")
    if not text:
        return text
    p = Path(text).expanduser()
    try:
        rel = p.resolve().relative_to(repo_root.resolve())
        return rel.as_posix()
    except (ValueError, OSError):
        return display_path(p)


def _is_relative_to(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def module_name_from_rel(rel_posix: str) -> str:
    p = rel_posix.replace("\\", "/")
    if p.endswith(".lean"):
        p = p[:-5]
    return p.replace("/", ".")


def resolve_repo_path(
    repo_root: Path,
    raw_ref: str,
    *,
    require_lean: bool = True,
    for_write: bool = False,
) -> Tuple[Optional[Path], Optional[str], Optional[str]]:
    """
    Resolve a Lean module name or repo-relative path strictly inside repo_root.
    Returns (resolved_path, rel_posix, error_code).
    """
    ref = str(raw_ref or "").strip()
    if not ref:
        return None, None, "empty_path"
    if "\x00" in ref or "\n" in ref or "\r" in ref:
        return None, None, "invalid_path_characters"

    # Reject absolute paths, drive letters, UNC paths, tilde home paths
    if ref.startswith(("/", "\\", "~")) or ":" in ref:
        return None, None, "absolute_path_forbidden"

    norm = ref.replace("\\", "/")
    # Allow Lean dot module syntax like QuantumInfo.Finite.MState
    if "/" not in norm and not norm.endswith(".lean"):
        if norm.startswith(".") or norm.endswith(".") or ".." in norm:
            return None, None, "path_traversal_forbidden"
        norm = norm.replace(".", "/") + ".lean"

    parts = [p for p in norm.split("/") if p != ""]
    if not parts:
        return None, None, "empty_path"
    if any(p in (".", "..") for p in parts):
        return None, None, "path_traversal_forbidden"
    if any(p.startswith("-") for p in parts):
        # The path is passed to `lake env lean` as an argument; '-x' would be read as an option.
        return None, None, "invalid_path_characters"
    if any(p.endswith((".", " ")) for p in parts):
        # Win32 drops a trailing '.' or ' ' from each segment, so ".lake." would name ".lake".
        return None, None, "invalid_path_segment"
    if any(p.split(".", 1)[0].lower() in WINDOWS_RESERVED_NAMES for p in parts):
        return None, None, "invalid_path_segment"
    if any(p.lower() in PROTECTED_DIRS for p in parts):
        return None, None, "protected_directory_forbidden"

    rel_posix = "/".join(parts)
    if require_lean and not rel_posix.endswith(".lean"):
        return None, None, "lean_extension_required"

    if for_write and rel_posix.lower() in PROTECTED_WRITE_FILES:
        return None, None, "protected_file_forbidden"

    root_resolved = repo_root.resolve()
    candidate = root_resolved.joinpath(*parts)

    # Check both existing/resolved target and every existing ancestor against symlink escapes
    check_node = candidate
    while not check_node.exists() and check_node != check_node.parent:
        check_node = check_node.parent
    if not _is_relative_to(check_node.resolve(), root_resolved):
        return None, None, "symlink_escape_forbidden"

    resolved_target = candidate.resolve(strict=False)
    if not _is_relative_to(resolved_target, root_resolved):
        return None, None, "path_escape_forbidden"

    # Check the protections again on the path the OS will actually open: name
    # normalisation, 8.3 short names or an in-repo symlink can all lead into .lake/.git.
    resolved_rel = resolved_target.relative_to(root_resolved)
    if any(p.lower() in PROTECTED_DIRS for p in resolved_rel.parts):
        return None, None, "protected_directory_forbidden"
    if for_write and resolved_rel.as_posix().lower() in PROTECTED_WRITE_FILES:
        return None, None, "protected_file_forbidden"

    return resolved_target, rel_posix, None


# ---------------------------------------------------------------------------
# Comment-Aware Lean 4 Parser & Repository Analyzer
# ---------------------------------------------------------------------------

def strip_lean_comments_and_strings(src: str) -> str:
    """
    Strip Lean 4 `--` comments, nested `/- ... -/` block comments, and `"..."` strings
    while replacing them with spaces and preserving exact newline offsets (1:1 line map).
    """
    out: List[str] = []
    i = 0
    n = len(src)
    depth = 0
    in_str = False

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if depth > 0:
            if ch == "/" and nxt == "-":
                depth += 1
                out.append("  ")
                i += 2
            elif ch == "-" and nxt == "/":
                depth -= 1
                out.append("  ")
                i += 2
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
        elif in_str:
            if ch == "\\" and i + 1 < n:
                out.append(" \n" if nxt == "\n" else "  ")
                i += 2
            elif ch == '"':
                in_str = False
                out.append(" ")
                i += 1
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
        else:
            if ch == "-" and nxt == "-":
                while i < n and src[i] != "\n":
                    out.append(" ")
                    i += 1
            elif ch == "/" and nxt == "-":
                depth = 1
                out.append("  ")
                i += 2
            elif ch == '"':
                in_str = True
                out.append(" ")
                i += 1
            else:
                out.append(ch)
                i += 1

    return "".join(out)


def _extract_leading_docstring(raw_lines: List[str], decl_idx_0: int) -> str:
    """Walk backwards above decl_idx_0 (skipping @[...] / blank lines / set_option) to capture `/-- ... -/`."""
    j = decl_idx_0 - 1
    while j >= 0:
        s = raw_lines[j].strip()
        if (
            not s
            or s.startswith("@[")
            or s.startswith("--")
            or s.startswith("set_option ")
            or s.startswith("variable ")
            or s.startswith("open ")
        ):
            j -= 1
            continue
        break
    if j < 0 or not raw_lines[j].rstrip().endswith("-/"):
        return ""
    end_j = j
    while j >= 0:
        if "/--" in raw_lines[j]:
            snippet = "\n".join(raw_lines[j : end_j + 1]).strip()
            snippet = re.sub(r"^/--\s*", "", snippet)
            snippet = re.sub(r"\s*-/$", "", snippet)
            return snippet.strip()
        if "/-" in raw_lines[j] and "/--" not in raw_lines[j]:
            return ""
        j -= 1
    return ""


def _extract_signature(raw_lines: List[str], start_idx_0: int, end_idx_0: int) -> str:
    buf: List[str] = []
    for k in range(start_idx_0, min(end_idx_0 + 1, start_idx_0 + 8)):
        line = raw_lines[k].rstrip()
        if ":=" in line:
            head = line.split(":=", 1)[0].rstrip()
            if head:
                buf.append(head)
            break
        if re.search(r"\bwhere\s*$", line):
            buf.append(line)
            break
        buf.append(line)
    sig = " ".join(s.strip() for s in buf if s.strip())
    if len(sig) > 320:
        sig = sig[:317] + "..."
    return sig


def parse_lean_file(path: Path, repo_root: Path) -> Dict[str, Any]:
    rel_posix = path.resolve().relative_to(repo_root.resolve()).as_posix()
    mod_name = module_name_from_rel(rel_posix)
    top_lib = rel_posix.split("/", 1)[0].replace(".lean", "")
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    raw_lines = raw_text.splitlines()
    clean_text = strip_lean_comments_and_strings(raw_text)
    clean_lines = clean_text.splitlines()

    imports: List[str] = []
    decls: List[Dict[str, Any]] = []
    scope_stack: List[Tuple[str, List[str]]] = []

    for idx, cline in enumerate(clean_lines):
        # Skip indented lines for top-level constructs
        stripped = cline.strip()
        if not stripped:
            continue

        if not cline[:1].isspace():
            im = IMPORT_LINE_RX.match(cline)
            if im:
                imports.append(im.group(1))
                continue

            nm = NAMESPACE_RX.match(cline)
            if nm:
                parts = [p for p in nm.group(1).split(".") if p]
                scope_stack.append(("namespace", parts))
                continue

            sm = SECTION_RX.match(cline)
            if sm:
                sec_name = sm.group(1)
                scope_stack.append(("section", [sec_name] if sec_name else []))
                continue

            em = END_RX.match(cline)
            if em:
                target_end = em.group(1)
                if not target_end:
                    if scope_stack:
                        scope_stack.pop()
                else:
                    end_parts = [p for p in target_end.split(".") if p]
                    # Pop matching scope entry from top of stack
                    for rev_i in range(len(scope_stack) - 1, -1, -1):
                        kind_s, segs = scope_stack[rev_i]
                        if segs == end_parts or (segs and segs[-len(end_parts):] == end_parts):
                            scope_stack.pop(rev_i)
                            break
                continue

            dm = DECL_LINE_RX.match(cline)
            if dm:
                kind = dm.group("kind")
                mods = [m for m in (dm.group("mods") or "").split() if m]
                raw_name = (dm.group("name") or "").strip()
                if not raw_name or raw_name.startswith((":", "(", "[", "{", "|")):
                    raw_name = "<anonymous>"

                active_ns: List[str] = []
                for sc_kind, sc_parts in scope_stack:
                    if sc_kind == "namespace":
                        active_ns.extend(sc_parts)
                ns_str = ".".join(active_ns)

                if raw_name == "<anonymous>":
                    full_name = f"{ns_str}.<anonymous>" if ns_str else "<anonymous>"
                elif raw_name.startswith("_root_."):
                    full_name = raw_name[len("_root_.") :]
                elif ns_str:
                    full_name = f"{ns_str}.{raw_name}"
                else:
                    full_name = raw_name

                decls.append(
                    {
                        "name": raw_name,
                        "full_name": full_name,
                        "namespace": ns_str,
                        "kind": kind,
                        "modifiers": mods,
                        "module": mod_name,
                        "path": rel_posix,
                        "line": idx + 1,
                        "end_line": len(raw_lines),
                        "signature": "",
                        "has_sorry": False,
                        "doc": _extract_leading_docstring(raw_lines, idx),
                    }
                )

    # Compute end_line, signature, and per-declaration sorry flag
    sorry_rx = re.compile(r"\b(?:sorry|admit)\b|(?<![\w.'])stop(?![\w'!?])")
    for i, d in enumerate(decls):
        start_0 = d["line"] - 1
        end_0 = (decls[i + 1]["line"] - 2) if (i + 1 < len(decls)) else (len(raw_lines) - 1)
        for j in range(start_0 + 1, end_0 + 1):
            if DECL_SPAN_BREAK_RX.match(clean_lines[j]):
                end_0 = j - 1
                break
        # Trim trailing blank/comment-only lines from declaration span
        while end_0 > start_0 and not clean_lines[end_0].strip():
            end_0 -= 1
        d["end_line"] = end_0 + 1
        d["signature"] = _extract_signature(raw_lines, start_0, end_0)
        body_clean = "\n".join(clean_lines[start_0 : end_0 + 1])
        d["has_sorry"] = bool(sorry_rx.search(body_clean))

    # Epistemic audit scan on comment-stripped text
    audit_findings: List[Dict[str, Any]] = []

    def enclosing_decl_name(line_1: int) -> Optional[str]:
        found_name: Optional[str] = None
        for d in decls:
            if d["line"] <= line_1 <= d["end_line"]:
                found_name = d["full_name"]
        return found_name

    patterns = [
        ("sorry", "warning", re.compile(r"\bsorry\b")),
        ("admit", "warning", re.compile(r"\badmit\b")),
        ("stop", "warning", re.compile(r"(?<![\w.'])stop(?![\w'!?])")),
        ("axiom", "high", re.compile(_DECL_PREFIX + r"axiom\b")),
        ("sorryAx", "critical", re.compile(r"\bsorryAx\b")),
        ("native_decide", "high", re.compile(r"\bnative_decide\b|\bdecide\s*\+\s*native\b")),
        ("reduce_bool", "critical", re.compile(r"\b(?:Lean\.)?(?:ofReduceBool|ofReduceNat|trustCompiler)\b")),
        ("unsafe_decl", "high", re.compile(_DECL_PREFIX + r"unsafe\b")),
        ("implemented_by", "high", re.compile(r"\bimplemented_by\b")),
        ("extern", "high", re.compile(r"@\[[^\]]*\bextern\b")),
        ("opaque", "info", re.compile(_DECL_PREFIX + r"opaque\b")),
        (
            "kernel_bypass_option",
            "critical",
            re.compile(r"\bset_option\s+(?:debug\.skipKernelTC|warn\.sorry\s+false)\b"),
        ),
        # `#exit` stops elaboration: nothing after it in the file is checked.
        ("exit_command", "high", re.compile(r"^\s*#exit\b")),
    ]

    for idx, cline in enumerate(clean_lines):
        if not cline.strip():
            continue
        raw_snippet = raw_lines[idx].strip()
        if len(raw_snippet) > 160:
            raw_snippet = raw_snippet[:157] + "..."
        for cat, sev, rx in patterns:
            matches = rx.findall(cline)
            if matches:
                audit_findings.append(
                    {
                        "category": cat,
                        "severity": sev,
                        "module": mod_name,
                        "path": rel_posix,
                        "line": idx + 1,
                        "occurrences": len(matches),
                        "declaration": enclosing_decl_name(idx + 1),
                        "snippet": raw_snippet,
                    }
                )

    counts_by_kind: Dict[str, int] = {}
    for d in decls:
        k = d["kind"]
        counts_by_kind[k] = counts_by_kind.get(k, 0) + 1

    # sorry_count counts occurrences (two `sorry` on one line count twice); sorry_lines
    # counts lines, which is what the tracked closure budget uses.
    sorry_count = sum(f["occurrences"] for f in audit_findings if f["category"] in SORRY_LIKE_CATEGORIES)
    sorry_lines = len({f["line"] for f in audit_findings if f["category"] in SORRY_LIKE_CATEGORIES})
    axiom_count = sum(1 for f in audit_findings if f["category"] == "axiom")

    return {
        "module": mod_name,
        "path": rel_posix,
        "library": top_lib,
        "lines": len(raw_lines),
        "imports": imports,
        "declarations": decls,
        "declaration_count": len(decls),
        "counts_by_kind": counts_by_kind,
        "sorry_count": sorry_count,
        "sorry_lines": sorry_lines,
        "axiom_count": axiom_count,
        "audit_findings": audit_findings,
    }


def list_lean_files(repo_root: Path) -> List[Path]:
    root = repo_root.resolve()
    files: List[Path] = []
    for p in sorted(root.rglob("*.lean")):
        rel_parts = p.relative_to(root).parts
        if any(part in (".git", ".lake", ".lqi-mcp-backups", "build", "lake-packages") for part in rel_parts):
            continue
        if p.name == "lakefile.lean" and len(rel_parts) == 1:
            continue
        if not _is_relative_to(p.resolve(), root):
            continue  # a symlink pointing outside the repository: never read or report it
        files.append(p)
    return files


def load_closure_sorry_budget(repo_root: Path) -> Optional[Dict[str, Any]]:
    """Read the tracked PhysProof-closure sorry budget, or None if missing or malformed."""
    try:
        data = json.loads((repo_root / PHYSPROOF_SORRY_BUDGET_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    lines = data.get("sorry_lines")
    modules = data.get("modules", {})
    if not isinstance(lines, int) or isinstance(lines, bool) or lines < 0 or not isinstance(modules, dict):
        return None
    return data


def scan_repository(repo_root: Path) -> Dict[str, Any]:
    """Parse all Lean modules in repo_root and compute import graph + PhysProof closure."""
    files = list_lean_files(repo_root)
    modules: Dict[str, Dict[str, Any]] = {}
    for f in files:
        parsed = parse_lean_file(f, repo_root)
        modules[parsed["module"]] = parsed

    local_mod_set = set(modules.keys())
    imports_local: Dict[str, List[str]] = {}
    imports_external: Dict[str, List[str]] = {}
    imported_by: Dict[str, List[str]] = {m: [] for m in modules}

    for m, info in modules.items():
        loc: List[str] = []
        ext: List[str] = []
        for imp in info["imports"]:
            if imp in local_mod_set:
                loc.append(imp)
                imported_by[imp].append(m)
            else:
                ext.append(imp)
        imports_local[m] = sorted(set(loc))
        imports_external[m] = sorted(set(ext))

    for m in imported_by:
        imported_by[m] = sorted(set(imported_by[m]))

    # Compute transitive local import closure of the modules PhysProof imports.
    # The roots are the local imports of QuantumInfo/PhysProof.lean; the
    # aggregator itself is not counted as part of the closure.
    if PHYSPROOF_AGGREGATOR in local_mod_set:
        pp_roots = list(imports_local.get(PHYSPROOF_AGGREGATOR, []))
    else:
        pp_roots = [r for r in PHYSPROOF_CLOSURE_ROOTS if r in local_mod_set]
    pp_closure: Set[str] = set()
    stack = list(pp_roots)
    while stack:
        cur = stack.pop()
        if cur in pp_closure:
            continue
        pp_closure.add(cur)
        for dep in imports_local.get(cur, []):
            if dep not in pp_closure:
                stack.append(dep)

    return {
        "modules": modules,
        "imports_local": imports_local,
        "imports_external": imports_external,
        "imported_by": imported_by,
        "physproof_closure": sorted(pp_closure),
        "physproof_roots": pp_roots,
        "physproof_aggregator": PHYSPROOF_AGGREGATOR if PHYSPROOF_AGGREGATOR in local_mod_set else None,
    }


def inspect_toolchain_info(repo_root: Path) -> Dict[str, Any]:
    root = repo_root.resolve()
    tc_file = root / "lean-toolchain"
    lakefile = root / "lakefile.lean"
    manifest_file = root / "lake-manifest.json"

    required_tc = tc_file.read_text(encoding="utf-8").strip() if tc_file.exists() else ""
    lakefile_text = lakefile.read_text(encoding="utf-8") if lakefile.exists() else ""

    manifest: Dict[str, Any] = {}
    if manifest_file.exists():
        try:
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}

    mathlib_pin: Dict[str, Any] = {}
    for pkg in manifest.get("packages", []):
        if isinstance(pkg, dict) and pkg.get("name") == "mathlib":
            mathlib_pin = {
                "url": pkg.get("url"),
                "inputRev": pkg.get("inputRev"),
                "rev": pkg.get("rev"),
            }
            break

    lake_bin = find_executable("lake")
    lean_bin = find_executable("lean")
    elan_bin = find_executable("elan")

    installed_toolchains: List[str] = []
    if elan_bin:
        try:
            res = run_text_command([elan_bin, "toolchain", "list"], timeout=5)
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    cleaned = line.strip().split(" ", 1)[0]
                    if cleaned and not cleaned.startswith("no "):
                        installed_toolchains.append(cleaned)
        except Exception:
            pass

    lake_dir = root / ".lake"
    lake_packages_dir = lake_dir / "packages"
    lake_build_dir = lake_dir / "build"

    return {
        "required_toolchain": required_tc,
        "lakefile_present": lakefile.exists(),
        "lakefile_libraries": re.findall(r"lean_lib\s+([A-Za-z0-9_]+)", lakefile_text),
        "mathlib": mathlib_pin,
        "manifest_package_count": len(manifest.get("packages", [])) if isinstance(manifest.get("packages"), list) else 0,
        "local_environment": {
            "lake_available": bool(lake_bin),
            "lean_available": bool(lean_bin),
            "elan_available": bool(elan_bin),
            "installed_toolchains": installed_toolchains,
            "required_toolchain_installed": bool(required_tc and required_tc in installed_toolchains),
            "lake_dir_exists": lake_dir.exists(),
            "lake_packages_ready": lake_packages_dir.exists() and any(lake_packages_dir.iterdir()) if lake_packages_dir.exists() else False,
            "lake_build_exists": lake_build_dir.exists(),
        },
    }


def parse_lean_diagnostics(output: str, probe_from_line: Optional[int] = None) -> Dict[str, Any]:
    """Parse diagnostics from `lean` (file-first), `lake build` (severity-first) or `lean --json` output.

    Lake summary lines (`error: Lean exited with code 1`, `error: build failed`, ...) are
    counted separately as `lake_meta_errors`, not as root errors. `declaration uses 'sorry'`
    warnings are also reported as `sorry_warnings` with their locations. With
    `probe_from_line`, errors at or after that line come from appended `#print axioms`
    probes and are returned as `probe_errors` instead of being counted.
    """
    diags: List[Dict[str, Any]] = []
    root_errors = 0
    cascade_errors = 0
    warnings = 0
    meta_errors = 0
    sorry_locations: List[Dict[str, Any]] = []
    probe_errors: List[Dict[str, Any]] = []

    def add(file: str, line_no: int, col: int, sev: str, msg: str) -> None:
        nonlocal root_errors, cascade_errors, warnings
        sev = "info" if sev == "information" else sev
        if probe_from_line is not None and line_no >= probe_from_line:
            if sev == "error":
                probe_errors.append({"line": line_no, "message": msg})
            return
        diags.append({"file": file, "line": line_no, "column": col, "severity": sev, "message": msg})
        if sev == "error":
            if "bad import" in msg.lower():
                cascade_errors += 1
            else:
                root_errors += 1
        elif sev == "warning":
            warnings += 1
            if SORRY_WARNING_RX.search(msg):
                sorry_locations.append({"file": file, "line": line_no, "column": col})

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("{") and '"severity"' in line:
            try:
                j = json.loads(line)
            except ValueError:
                j = None
            if isinstance(j, dict) and isinstance(j.get("severity"), str):
                pos = j.get("pos") if isinstance(j.get("pos"), dict) else {}
                data = j.get("data")
                add(
                    str(j.get("fileName", "") or ""),
                    int(pos.get("line", 0) or 0),
                    int(pos.get("column", 0) or 0),
                    j["severity"],
                    data if isinstance(data, str) else json.dumps(data),
                )
                continue
        m = LAKE_DIAG_RX.match(line)
        if m:
            add(m.group("file"), int(m.group("line")), int(m.group("col")), m.group("severity"), m.group("message"))
            continue
        m = LEAN_DIAG_RX.match(line)
        if m:
            add(m.group("file"), int(m.group("line")), int(m.group("col")), m.group("severity"), m.group("message"))
            continue
        if LAKE_META_LINE_RX.match(line):
            meta_errors += 1
            continue
        m = LAKE_BAD_IMPORT_RX.match(line)
        if m:
            add(m.group("file"), 0, 0, "error", m.group("message"))
            continue
        if line.startswith("error:"):
            add("", 0, 0, "error", line[len("error:") :].strip())
        elif line.startswith("warning:"):
            add("", 0, 0, "warning", line[len("warning:") :].strip())

    return {
        "diagnostics": diags[:200],
        "total_diagnostics": len(diags),
        "root_errors": root_errors,
        "cascade_bad_import_errors": cascade_errors,
        "warnings": warnings,
        "sorry_warnings": len(sorry_locations),
        "sorry_locations": sorry_locations[:200],
        "lake_meta_errors": meta_errors,
        "probe_errors": probe_errors[:200],
    }


# ---------------------------------------------------------------------------
# Event Hub for Live SSE (/api/v1/events)
# ---------------------------------------------------------------------------

class EventHub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: Set[queue.Queue] = set()

    def subscribe(self, limit: Optional[int] = None) -> Optional[queue.Queue]:
        """Register a subscriber queue, or return None when ``limit`` streams are already open."""
        q: queue.Queue = queue.Queue(maxsize=64)
        with self._lock:
            if limit is not None and len(self._subs) >= limit:
                return None
            self._subs.add(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subs.discard(q)

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)

    def publish(self, event_type: str, payload: Dict[str, Any]) -> None:
        msg = {
            "event": event_type,
            "timestamp": _utc_now_iso(),
            "data": payload,
        }
        with self._lock:
            dead: List[queue.Queue] = []
            for q in self._subs:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subs.discard(q)


# ---------------------------------------------------------------------------
# MCP Schema Specifications (10 Tools, 4 Resources, 3 Prompts)
# ---------------------------------------------------------------------------

def _tool_spec(
    name: str,
    title: str,
    description: str,
    properties: Dict[str, Any],
    *,
    required: Optional[List[str]] = None,
    read_only: bool = False,
    destructive: bool = False,
    idempotent: bool = True,
    open_world: bool = False,
) -> Dict[str, Any]:
    schema: Dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": schema,
        "annotations": {
            "title": title,
            "readOnlyHint": read_only,
            "destructiveHint": destructive,
            "idempotentHint": idempotent,
            "openWorldHint": open_world,
        },
    }


TOOLS_SPEC: List[Dict[str, Any]] = [
    _tool_spec(
        "lqi_overview",
        "Get Lean-QuantumInfo Repository Overview",
        "Inspect toolchain, libraries (QuantumInfo, ClassicalInfo, StatMech), total modules/lines/declarations/sorrys/axioms, PhysProof 5-module closure status, and local Lake readiness.",
        {},
        read_only=True,
    ),
    _tool_spec(
        "lqi_list_modules",
        "List Lean Modules & Metrics",
        "List Lean 4 modules across QuantumInfo, ClassicalInfo, and StatMech with line counts, declaration breakdowns, sorry/axiom counts, and imports.",
        {
            "library": {"type": "string", "enum": ["all", "QuantumInfo", "ClassicalInfo", "StatMech"], "default": "all"},
            "prefix": {"type": "string", "description": "Optional module or path prefix filter (e.g. 'QuantumInfo.Finite.Entropy')."},
            "only_with_sorrys": {"type": "boolean", "default": False},
            "sort_by": {"type": "string", "enum": ["module", "lines", "declarations", "sorrys"], "default": "module"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 200},
        },
        read_only=True,
    ),
    _tool_spec(
        "lqi_search_declarations",
        "Search Lean Declarations",
        "Search theorem, lemma, def, structure, class, instance, abbrev, axiom, inductive, and opaque declarations by substring or regex with file, line, namespace, signature, docstring, and sorry status.",
        {
            "query": {"type": "string", "description": "Substring or regex to match against declaration name, full name, or signature."},
            "regex": {
                "type": "boolean",
                "default": False,
                "description": f"Treat query as a Python regex (at most {MAX_REGEX_PATTERN_LENGTH} characters, matched in a separate process with a {REGEX_TIMEOUT_SECONDS:g}s timeout).",
            },
            "kind": {"type": "string", "enum": ["all"] + list(DECL_KINDS), "default": "all"},
            "namespace": {"type": "string", "description": "Optional namespace substring filter."},
            "module": {"type": "string", "description": "Optional module/path substring filter."},
            "case_sensitive": {"type": "boolean", "default": False},
            "only_with_sorrys": {"type": "boolean", "default": False},
            "limit": {"type": "integer", "minimum": 1, "maximum": 250, "default": 50},
        },
        required=["query"],
        read_only=True,
    ),
    _tool_spec(
        "lqi_read_module",
        "Read Lean Module or Declaration Body",
        "Read a Lean 4 module by dot name (e.g. 'QuantumInfo.Finite.MState') or relative path, optionally sliced by line range or extracted by exact declaration name.",
        {
            "module": {"type": "string", "description": "Lean module name or relative .lean path."},
            "start_line": {"type": "integer", "minimum": 1},
            "end_line": {"type": "integer", "minimum": 1},
            "declaration": {"type": "string", "description": "Optional declaration name (short or full) to extract its exact docstring + body."},
            "include_line_numbers": {"type": "boolean", "default": True},
            "max_lines": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 250},
        },
        required=["module"],
        read_only=True,
    ),
    _tool_spec(
        "lqi_audit_sorrys_and_axioms",
        "Audit Sorrys, Axioms & Kernel Escapes",
        "Comment-aware lexical (text) scan for sorry, admit, stop, axiom, sorryAx, native_decide / decide +native, ofReduceBool / trustCompiler, unsafe declarations, implemented_by, extern, opaque, #exit, and kernel bypass options across the library. A fast pre-check, not a proof: it cannot see sorry reached through other declarations or check that files compile; use lqi_check_module(print_axioms=true) for Lean's own answer.",
        {
            "module": {"type": "string", "description": "Optional module or path prefix filter."},
            "include_escapes": {"type": "boolean", "default": True},
            "physproof_closure_only": {"type": "boolean", "default": False},
        },
        read_only=True,
    ),
    _tool_spec(
        "lqi_import_graph",
        "Compute Module Import Dependency Graph",
        "Compute direct and transitive local module imports and reverse dependents, cycle detection, and optional Mermaid graph rendering.",
        {
            "module": {"type": "string", "description": "Optional focus module to compute direct & transitive dependencies and reverse dependents."},
            "include_external": {"type": "boolean", "default": False},
            "format": {"type": "string", "enum": ["json", "mermaid"], "default": "json"},
        },
        read_only=True,
    ),
    _tool_spec(
        "lqi_check_module",
        "Type-Check Lean Module with Lake",
        "Invoke 'lake env lean <file>' when Lake and the toolchain cache are available, returning structured file:line:col diagnostics or clean toolchain availability status. ok is true only if the file compiled, no declaration uses sorry and the file contains no in-file escape (`set_option warn.sorry false` or debug.skipKernelTC, `#exit`; see source_escapes) (compiled, sorry_free and sorry_locations give the details). Not read-only: Lean elaborates the lakefile and the file, which can run code (#eval, IO), and force_run can make Lake download packages. Disabled by --read-only / agent_allow_exec=false.",
        {
            "module": {"type": "string", "description": "Lean module name or relative .lean path."},
            "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 600, "default": 120},
            "extra_args": {"type": "array", "items": {"type": "string"}, "description": "Optional Lean CLI flags from a fixed allowlist: --json, --tstack=<n>, -DmaxHeartbeats=<n>0>, -DmaxRecDepth=<n>0>, -DsynthInstance.maxHeartbeats=<n>0>, -DsynthInstance.maxSize=<n>0>, -DwarningAsError=<bool>, -Dpp.*, -Dtrace.*, -Dlinter.*. debug.* and warn.* options are refused. Any extra flag sets trust_degraded=true in the result."},
            "force_run": {"type": "boolean", "default": False, "description": "Attempt to run lake even if .lake/packages cache is missing."},
            "print_axioms": {
                "type": "boolean",
                "default": False,
                "description": "Also run `#print axioms` on every named declaration of the file (in a temporary copy outside the repo) and report each one's axioms, the declarations that depend on sorryAx (also through other modules) and any axiom beyond propext, Classical.choice and Quot.sound. ok is then false if any declaration depends on sorryAx or a nonstandard axiom, or if Lean did not answer every probe (axioms_complete=false, e.g. after #exit), or if a repo file can redefine `#print axioms` (print_axioms_overrides). Not compatible with -Dpp.* flags.",
            },
        },
        required=["module"],
        read_only=False,
        destructive=False,
        idempotent=True,
        open_world=True,
    ),
    _tool_spec(
        "lqi_write_module",
        "Safely Create or Edit a Lean Module",
        "Create, overwrite, or surgically edit a .lean file strictly inside the repository sandbox with path-traversal protection, unified diff preview, mandatory backup of any existing file, dry_run support, and optional post-write Lean check that by default undoes the write if the file no longer compiles. Destructive: overwrite replaces the whole file; lqi_restore_backup undoes a write.",
        {
            "path": {"type": "string", "description": "Repo-relative .lean path or dot module name (must remain inside repository; cannot edit lakefile/manifest/toolchain/.git)."},
            "mode": {"type": "string", "enum": ["overwrite", "create", "replace_range", "replace_text"], "default": "overwrite"},
            "content": {"type": "string", "description": "Full file text (create/overwrite) or replacement block (replace_range)."},
            "old_text": {"type": "string", "description": "Exact target text for mode='replace_text'."},
            "new_text": {"type": "string", "description": "Replacement text for mode='replace_text'."},
            "start_line": {"type": "integer", "minimum": 1, "description": "1-indexed start line for mode='replace_range'."},
            "end_line": {"type": "integer", "minimum": 1, "description": "1-indexed inclusive end line for mode='replace_range'."},
            "dry_run": {"type": "boolean", "default": False, "description": "Compute unified diff preview without modifying disk."},
            "create_backup": {"type": "boolean", "default": True, "description": "Deprecated and ignored: a timestamped backup is always saved inside .lqi-mcp-backups/ before an existing file is changed."},
            "verify_with_lean": {"type": "boolean", "default": False, "description": "Run lqi_check_module immediately after writing. The result's ok (and isError) then reflect the check: ok is true only if Lean ran, the file compiled and no declaration uses sorry."},
            "rollback_on_error": {"type": "boolean", "description": "With verify_with_lean: if Lean checked the file and it did not compile, put the previous contents back (or remove a newly created file) and report rolled_back=true; the failed version is kept as failed_edit_backup_path. Defaults to true when verify_with_lean is set. A sorry warning, or a check that could not run, never rolls back. Set false to keep a partial fix to a file that already failed to compile."},
        },
        required=["path"],
        read_only=False,
        destructive=True,
        idempotent=False,
    ),
    _tool_spec(
        "lqi_append_theorem_stub",
        "Append Typed Theorem or Lemma Stub",
        "Append a properly typed theorem/lemma stub ending in `sorry` to a target or scratch .lean file (backing up an existing file first). A heuristic screen rejects obvious vacuous statements (True, True ∧ True, a = a); it does not prove a statement is meaningful. Statement and binders must be single-line and may not contain `:=`, comments, `#` commands or command keywords.",
        {
            "path": {"type": "string", "description": "Target .lean path or scratch file inside repo (e.g. 'QuantumInfo/Scratch/MyLemma.lean')."},
            "name": {"type": "string", "description": "Valid Lean declaration identifier (e.g. 'my_entropy_bound')."},
            "kind": {"type": "string", "enum": ["theorem", "lemma"], "default": "theorem"},
            "binders": {"type": "string", "description": "Optional single-line typeclass/variable binders (e.g. '{d : Type*} [Fintype d] [DecidableEq d] (ρ : MState d)')."},
            "statement": {"type": "string", "description": "Non-trivial single-line Prop statement (type after `:`)."},
            "docstring": {"type": "string", "description": "Optional mathematical docstring placed in `/-- ... -/` (may not contain `/-` or `-/`)."},
            "namespace": {"type": "string", "description": "Optional namespace wrapper."},
            "imports": {"type": "array", "items": {"type": "string"}, "description": "Optional module names to import when creating a new file (e.g. 'Mathlib')."},
            "create_if_missing": {"type": "boolean", "default": True},
            "dry_run": {"type": "boolean", "default": False},
        },
        required=["path", "name", "statement"],
        read_only=False,
        destructive=False,
        idempotent=False,
    ),
    _tool_spec(
        "lqi_list_backups",
        "List Saved Backups of Lean Modules",
        "List the byte-exact copies the server saved in .lqi-mcp-backups/ before each write, stub append, rollback or restore (newest first), with stamp, file, size, SHA-256 and whether the file currently has the same contents. Use with lqi_restore_backup to undo an agent edit. Reads only the backup folder.",
        {
            "path": {"type": "string", "description": "Optional repo-relative .lean path or dot module name; only backups of this file are listed."},
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_BACKUP_LIST, "default": 50},
        },
        read_only=True,
    ),
    _tool_spec(
        "lqi_restore_backup",
        "Restore a Lean Module from a Backup",
        "Put a file back to a copy saved in .lqi-mcp-backups/ (see lqi_list_backups), byte for byte. The current contents are backed up first, so a restore can itself be undone. Supports dry_run with a unified diff preview. Needs agent_allow_writes.",
        {
            "stamp": {"type": "string", "description": "Backup folder name from lqi_list_backups (e.g. '20261202T210642123456Z')."},
            "path": {"type": "string", "description": "Repo-relative .lean path or dot module name of the file to restore."},
            "dry_run": {"type": "boolean", "default": False, "description": "Show the diff from the current file to the backup without writing."},
        },
        required=["stamp", "path"],
        read_only=False,
        destructive=True,
        idempotent=True,
    ),
    _tool_spec(
        "lqi_run_build",
        "Run Lake Build Target",
        "Trigger 'lake build <target>' (or target='physproof_closure' to build the QuantumInfo.PhysProof aggregator of the modules PhysProof imports) with timeout, structured root-vs-cascade error counts, `declaration uses sorry` warning counts (sorry_warnings, sorry_free; ok reflects the exit code only), and clean toolchain checks. Runs Lake and Lean (code execution); force_run can make Lake download packages. Needs both agent_allow_writes and agent_allow_exec.",
        {
            "target": {"type": "string", "description": "Optional space-separated Lake build targets (library or module names such as 'QuantumInfo.Finite.Entropy.SSA', '+Module', 'name:facet', or 'physproof_closure'; empty builds the default target). Lake options and paths are rejected."},
            "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 1800, "default": 300},
            "force_run": {"type": "boolean", "default": False, "description": "Attempt to run lake build even if .lake/packages cache is not populated yet."},
        },
        read_only=False,
        destructive=False,
        idempotent=True,
        open_world=True,
    ),
]

RESOURCES_SPEC: List[Dict[str, Any]] = [
    {"uri": "lqi://overview", "name": "Repository Overview", "description": "Toolchain, library counts, declaration/sorry totals, and PhysProof closure health.", "mimeType": "application/json"},
    {"uri": "lqi://modules", "name": "Lean Module Index", "description": "All Lean 4 modules with lines, declarations, sorry counts, and imports.", "mimeType": "application/json"},
    {"uri": "lqi://sorrys", "name": "Lexical Sorry & Axiom Scan", "description": "Comment-aware lexical scan for sorry, admit, stop, axiom, and kernel escapes (a pre-check; `#print axioms` is authoritative).", "mimeType": "application/json"},
    {"uri": "lqi://history", "name": "Agent Write & Build History", "description": f"The last {HISTORY_RESOURCE_ENTRIES} entries of .lqi-mcp-backups/audit.jsonl: which client wrote, restored, stubbed or built what, when, with file hashes and outcome (no file contents).", "mimeType": "application/json"},
    {"uri": "lqi://toolchain", "name": "Toolchain & Lake Manifest", "description": "lean-toolchain, lakefile libraries, Mathlib pin, local Lake readiness, and redacted MCP config.", "mimeType": "application/json"},
]

PROMPTS_SPEC: List[Dict[str, Any]] = [
    {
        "name": "explore-quantum-info",
        "description": "Map definitions, theorems, and dependencies for a quantum information topic in Lean-QuantumInfo.",
        "arguments": [
            {"name": "topic", "description": "Concept or symbol to explore (e.g. 'MState', 'CPTPMap', 'VonNeumann', 'SSA', 'SteinsLemma').", "required": False},
        ],
    },
    {
        "name": "discharge-sorry",
        "description": "Evidence-driven workflow to discharge a sorry in a Lean 4 module without weakening the theorem statement.",
        "arguments": [
            {"name": "module", "description": "Target Lean module name or path.", "required": True},
            {"name": "declaration", "description": "Optional specific theorem/lemma name to prove.", "required": False},
        ],
    },
    {
        "name": "epistemic-audit",
        "description": "Run a PhysProof-grade epistemic soundness audit over the library or PhysProof import closure.",
        "arguments": [
            {"name": "scope", "description": "'all' or 'physproof_closure' (default: 'all').", "required": False},
        ],
    },
]


# ---------------------------------------------------------------------------
# Core Engine (Tool Execution, Resource Read, Prompt Generation, JSON-RPC 2.0)
# ---------------------------------------------------------------------------

AXIOM_PROBE_KINDS = {"theorem", "lemma", "def", "irreducible_def", "abbrev", "instance", "structure", "class", "inductive", "axiom", "opaque"}
MAX_AXIOM_PROBES = 2000
_PLAIN_NAME_PART_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_'!?]*$")


def axiom_probe_names(declarations: List[Dict[str, Any]]) -> List[str]:
    """Full names to pass to `#print axioms`, from the lexical declaration index."""
    names: List[str] = []
    seen: Set[str] = set()
    for d in declarations:
        full = str(d.get("full_name", ""))
        if d.get("kind") not in AXIOM_PROBE_KINDS or not full or "<anonymous>" in full:
            continue
        if "«" not in full:
            parts = full.split(".")
            if not all(parts):
                continue
            full = ".".join(p if _PLAIN_NAME_PART_RX.match(p) else f"«{p}»" for p in parts)
        if full not in seen:
            seen.add(full)
            names.append(full)
        if len(names) >= MAX_AXIOM_PROBES:
            break
    return names


_PRINT_AXIOMS_RX = re.compile(
    r"'(?P<name>[^\n]+?)' (?:depends on axioms: \[(?P<axioms>[^\]]*)\]|(?P<none>does not depend on any axioms))"
)

# Source-level constructs that make a plain `lake env lean` run look cleaner than the
# kernel justifies (`set_option warn.sorry false` hides sorry warnings, debug.skipKernelTC
# skips the kernel, `#exit` leaves the rest of the file unchecked). lqi_check_module
# reports them as source_escapes and never returns ok=true while one is present.
CHECK_SOURCE_ESCAPE_CATEGORIES = ("kernel_bypass_option", "exit_command")

# Syntax that can redefine what `#print axioms` prints (a string atom or quotation
# starting with `#print`, or an elaborator attached to printAxioms). A repo file that
# contains one makes the print_axioms report untrustworthy.
PRINT_AXIOMS_OVERRIDE_RX = re.compile(r"\"\s*#print\b|`\(\s*#print\b|\bprintAxioms\b")


def parse_print_axioms(output: str) -> Dict[str, List[str]]:
    """Map declaration name -> axioms from `#print axioms` output (lists may wrap across lines).

    When a name is reported more than once the last report wins: the probes run after
    everything in the checked file, so text the file prints earlier cannot override them.
    """
    result: Dict[str, List[str]] = {}
    for m in _PRINT_AXIOMS_RX.finditer(output):
        if m.group("none"):
            result[m.group("name")] = []
        else:
            result[m.group("name")] = sorted(
                a.strip() for a in (m.group("axioms") or "").replace("\n", " ").split(",") if a.strip()
            )
    return result


def _probe_name_key(name: str) -> str:
    """Compare probe names with Lean's output regardless of «» quoting."""
    return name.replace("«", "").replace("»", "")


def print_axioms_overrides(repo_root: Path) -> List[str]:
    """Repo .lean files whose text could redefine `#print axioms` (see PRINT_AXIOMS_OVERRIDE_RX)."""
    hits: List[str] = []
    for p in list_lean_files(repo_root):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if PRINT_AXIOMS_OVERRIDE_RX.search(text):
            hits.append(p.relative_to(repo_root.resolve()).as_posix())
    return hits


def statement_looks_vacuous(statement: str) -> bool:
    """Heuristic screen for placeholder statements; it catches common forms, not every vacuous Prop.

    Flags `True`, `False`, `sorry`, Boolean combinations of `True`/`False`, and `a = a`
    (both sides textually equal after whitespace and outer parentheses are removed).
    """
    norm = re.sub(r"\s+", "", statement).lower()

    def strip_parens(t: str) -> str:
        while len(t) >= 2 and t[0] == "(" and t[-1] == ")":
            depth = 0
            balanced = True
            for i, ch in enumerate(t):
                depth += 1 if ch == "(" else -1 if ch == ")" else 0
                if depth == 0 and i < len(t) - 1:
                    balanced = False
                    break
            if not balanced:
                break
            t = t[1:-1]
        return t

    norm = strip_parens(norm)
    if norm in TRIVIAL_STATEMENTS_NORM or norm in ("sorry", "false"):
        return True
    if norm and re.fullmatch(r"(?:true|false|[()∧∨→↔¬]|/\\|\\/|->|<->)+", norm):
        return True
    sides = re.split(r"(?<![<>!≠=:])=(?![=>])", norm)
    if len(sides) == 2 and sides[0] and strip_parens(sides[0]) == strip_parens(sides[1]):
        return True
    return False


class LQIEngine:
    def __init__(
        self,
        config: Dict[str, Any],
        events: Optional[EventHub] = None,
    ) -> None:
        self.config = config
        self.repo_root = Path(config["repo_root"]).resolve()
        self.events = events if events is not None else EventHub()
        self._audit_lock = threading.Lock()
        self._backup_lock = threading.Lock()

    def is_mcp_enabled(self) -> bool:
        return bool(self.config.get("agent_mcp_enabled", True))

    def writes_allowed(self) -> bool:
        return bool(self.config.get("agent_allow_writes", True))

    def exec_allowed(self) -> bool:
        """Whether tools may start Lean/Lake, which runs code from the lakefile and .lean files."""
        return bool(self.config.get("agent_allow_exec", True))

    # --- Tool Implementations ---

    def tool_overview(self) -> Tuple[bool, Dict[str, Any]]:
        scan = scan_repository(self.repo_root)
        mods = scan["modules"]
        tc = inspect_toolchain_info(self.repo_root)
        pp_set = set(scan["physproof_closure"])

        by_lib: Dict[str, Dict[str, int]] = {}
        total_lines = 0
        total_decls = 0
        decl_kinds_total: Dict[str, int] = {}
        total_sorrys = 0
        total_sorry_lines = 0
        total_axioms = 0
        pp_sorrys = 0
        pp_sorry_occurrences = 0
        pp_axioms = 0
        pp_sorry_modules: Dict[str, int] = {}

        for m, info in mods.items():
            lib = info["library"]
            bucket = by_lib.setdefault(lib, {"modules": 0, "lines": 0, "declarations": 0, "sorrys": 0, "axioms": 0})
            bucket["modules"] += 1
            bucket["lines"] += info["lines"]
            bucket["declarations"] += info["declaration_count"]
            bucket["sorrys"] += info["sorry_count"]
            bucket["axioms"] += info["axiom_count"]

            total_lines += info["lines"]
            total_decls += info["declaration_count"]
            total_sorrys += info["sorry_count"]
            total_sorry_lines += info["sorry_lines"]
            total_axioms += info["axiom_count"]
            for k, v in info["counts_by_kind"].items():
                decl_kinds_total[k] = decl_kinds_total.get(k, 0) + v
            if m in pp_set:
                pp_sorrys += info["sorry_lines"]
                pp_sorry_occurrences += info["sorry_count"]
                pp_axioms += info["axiom_count"]
                if info["sorry_lines"]:
                    pp_sorry_modules[m] = info["sorry_lines"]

        budget = load_closure_sorry_budget(self.repo_root)

        return True, {
            "ok": True,
            "repository": "lean-quantum-info",
            "upstream": "Timeroot/Lean-QuantumInfo",
            "fork_purpose": "PhysProof Lean v4.32.2 compatibility fork",
            "license": "MIT",
            "toolchain": tc["required_toolchain"],
            "mathlib": tc["mathlib"],
            "libraries": tc["lakefile_libraries"],
            "totals": {
                "modules": len(mods),
                "lines": total_lines,
                "declarations": total_decls,
                "declarations_by_kind": decl_kinds_total,
                "sorrys": total_sorrys,
                "sorry_lines": total_sorry_lines,
                "axioms": total_axioms,
            },
            "audit_method": "lexical",
            "audit_note": "Counts come from a comment-aware text scan, not from Lean. Use lqi_check_module(print_axioms=true) "
            "or `#print axioms` for what a declaration really depends on.",
            "by_library": by_lib,
            "physproof_closure": {
                "aggregator": scan["physproof_aggregator"],
                "build_target": scan["physproof_aggregator"] or " ".join(scan["physproof_roots"]),
                "root_modules": scan["physproof_roots"],
                "transitive_module_count": len(pp_set),
                "sorry_lines": pp_sorrys,
                "sorry_occurrences": pp_sorry_occurrences,
                "sorry_modules": dict(sorted(pp_sorry_modules.items())),
                "sorry_budget_file": PHYSPROOF_SORRY_BUDGET_FILE,
                "sorry_budget": budget["sorry_lines"] if budget else None,
                "sorry_within_budget": bool(budget) and pp_sorrys <= budget["sorry_lines"],
                "axiom_count": pp_axioms,
                "axiom_free": (pp_axioms == 0),
                "ssa_sorry_count": mods.get("QuantumInfo.Finite.Entropy.SSA", {}).get("sorry_count", 0),
            },
            "local_environment": tc["local_environment"],
            "agent_guardrails": {
                "agent_mcp_enabled": self.is_mcp_enabled(),
                "agent_allow_writes": self.writes_allowed(),
                "agent_allow_exec": self.exec_allowed(),
            },
        }

    def tool_list_modules(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        scan = scan_repository(self.repo_root)
        mods = scan["modules"]
        pp_set = set(scan["physproof_closure"])

        lib_filter = str(args.get("library", "all") or "all")
        prefix = str(args.get("prefix", "") or "").strip()
        only_sorrys = bool(args.get("only_with_sorrys", False))
        sort_by = str(args.get("sort_by", "module") or "module")
        limit = _int_arg(args, "limit", 200, 1, 500)

        items: List[Dict[str, Any]] = []
        for m, info in mods.items():
            if lib_filter != "all" and info["library"] != lib_filter:
                continue
            if prefix and not (m.startswith(prefix) or info["path"].startswith(prefix)):
                continue
            if only_sorrys and info["sorry_count"] == 0:
                continue
            items.append(
                {
                    "module": m,
                    "path": info["path"],
                    "library": info["library"],
                    "lines": info["lines"],
                    "declaration_count": info["declaration_count"],
                    "counts_by_kind": info["counts_by_kind"],
                    "sorry_count": info["sorry_count"],
                    "sorry_lines": info["sorry_lines"],
                    "axiom_count": info["axiom_count"],
                    "local_import_count": len(scan["imports_local"].get(m, [])),
                    "external_import_count": len(scan["imports_external"].get(m, [])),
                    "imports": info["imports"],
                    "physproof_closure": m in pp_set,
                }
            )

        if sort_by == "lines":
            items.sort(key=lambda x: (-x["lines"], x["module"]))
        elif sort_by == "declarations":
            items.sort(key=lambda x: (-x["declaration_count"], x["module"]))
        elif sort_by == "sorrys":
            items.sort(key=lambda x: (-x["sorry_count"], x["module"]))
        else:
            items.sort(key=lambda x: x["module"])

        total_matched = len(items)
        return True, {
            "ok": True,
            "total_matched": total_matched,
            "returned": min(total_matched, limit),
            "modules": items[:limit],
        }

    def tool_search_declarations(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        query = str(args.get("query", "") or "").strip()
        if not query:
            return False, {"ok": False, "error": "missing_query"}

        use_regex = bool(args.get("regex", False))
        kind_filter = str(args.get("kind", "all") or "all")
        ns_filter = str(args.get("namespace", "") or "").strip()
        mod_filter = str(args.get("module", "") or "").strip()
        case_sensitive = bool(args.get("case_sensitive", False))
        only_sorrys = bool(args.get("only_with_sorrys", False))
        limit = _int_arg(args, "limit", 50, 1, 250)

        flags = 0 if case_sensitive else re.IGNORECASE
        if use_regex and len(query) > MAX_REGEX_PATTERN_LENGTH:
            return False, {
                "ok": False,
                "error": "regex_too_long",
                "detail": f"Regex patterns are limited to {MAX_REGEX_PATTERN_LENGTH} characters.",
            }

        scan = scan_repository(self.repo_root)
        matches: List[Dict[str, Any]] = []

        candidates: List[Dict[str, Any]] = []
        for m in sorted(scan["modules"].keys()):
            info = scan["modules"][m]
            if mod_filter and mod_filter.lower() not in m.lower() and mod_filter.lower() not in info["path"].lower():
                continue
            for d in info["declarations"]:
                if kind_filter != "all" and d["kind"] != kind_filter:
                    continue
                if only_sorrys and not d["has_sorry"]:
                    continue
                if ns_filter:
                    ns_hay = f"{d['namespace']}.{d['full_name']}"
                    if ns_filter.lower() not in ns_hay.lower():
                        continue
                candidates.append(d)

        if use_regex:
            # Caller-supplied pattern: match in a killable child process with a timeout.
            hits, rx_err, rx_detail = regex_match_isolated(
                query, flags, [[d["name"], d["full_name"], d["signature"]] for d in candidates]
            )
            if hits is None:
                return False, {"ok": False, "error": rx_err, "detail": rx_detail}
            selected = [d for i, d in enumerate(candidates) if i in hits]
        else:
            rx = re.compile(re.escape(query), flags)
            selected = [d for d in candidates if rx.search(d["name"]) or rx.search(d["full_name"]) or rx.search(d["signature"])]

        total_matched = len(selected)
        for d in selected[:limit]:
            matches.append(
                {
                    "name": d["name"],
                    "full_name": d["full_name"],
                    "namespace": d["namespace"],
                    "kind": d["kind"],
                    "modifiers": d["modifiers"],
                    "module": d["module"],
                    "path": d["path"],
                    "line": d["line"],
                    "end_line": d["end_line"],
                    "signature": d["signature"],
                    "has_sorry": d["has_sorry"],
                    "doc": (d["doc"][:240] + "...") if len(d["doc"]) > 240 else d["doc"],
                }
            )

        return True, {
            "ok": True,
            "query": query,
            "regex": use_regex,
            "total_matched": total_matched,
            "returned": len(matches),
            "declarations": matches,
        }

    def tool_read_module(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        mod_ref = str(args.get("module", "") or "").strip()
        target, rel_posix, err = resolve_repo_path(self.repo_root, mod_ref, require_lean=True, for_write=False)
        if err or target is None or rel_posix is None:
            return False, {"ok": False, "error": err or "invalid_module", "module": mod_ref}
        if not target.exists():
            return False, {"ok": False, "error": "module_not_found", "path": rel_posix}

        raw_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        total_lines = len(raw_lines)
        include_nums = bool(args.get("include_line_numbers", True))
        max_lines = _int_arg(args, "max_lines", 250, 1, 1000)
        decl_name = str(args.get("declaration", "") or "").strip()

        decl_match: Optional[Dict[str, Any]] = None
        if decl_name:
            parsed = parse_lean_file(target, self.repo_root)
            exact = [d for d in parsed["declarations"] if d["full_name"] == decl_name or d["name"] == decl_name]
            if not exact:
                exact = [
                    d
                    for d in parsed["declarations"]
                    if decl_name.lower() in d["full_name"].lower() or decl_name.lower() in d["name"].lower()
                ]
            if not exact:
                return False, {
                    "ok": False,
                    "error": "declaration_not_found",
                    "module": parsed["module"],
                    "declaration": decl_name,
                }
            decl_match = exact[0]
            # Include any leading docstring / attributes up to 5 lines above declaration
            s_line = max(1, decl_match["line"] - (4 if decl_match["doc"] else 1))
            e_line = min(total_lines, decl_match["end_line"])
        else:
            s_line = max(1, _int_arg(args, "start_line", 1) or 1)
            if args.get("end_line") is None or str(args.get("end_line")).strip() == "":
                e_line = min(total_lines, s_line + max_lines - 1)
            else:
                e_line = min(total_lines, _int_arg(args, "end_line", s_line))

        if e_line < s_line:
            e_line = s_line

        truncated = False
        if (e_line - s_line + 1) > max_lines:
            e_line = s_line + max_lines - 1
            truncated = True
        elif e_line < total_lines and decl_name == "" and args.get("end_line") is None:
            truncated = True

        slice_lines = raw_lines[s_line - 1 : e_line]
        if include_nums:
            content = "\n".join(f"{s_line + i}: {ln}" for i, ln in enumerate(slice_lines))
        else:
            content = "\n".join(slice_lines)

        payload: Dict[str, Any] = {
            "ok": True,
            "module": module_name_from_rel(rel_posix),
            "path": rel_posix,
            "total_lines": total_lines,
            "start_line": s_line,
            "end_line": e_line,
            "truncated": truncated,
            "content": content,
        }
        if decl_match is not None:
            payload["declaration_match"] = {
                "name": decl_match["name"],
                "full_name": decl_match["full_name"],
                "kind": decl_match["kind"],
                "line": decl_match["line"],
                "end_line": decl_match["end_line"],
                "has_sorry": decl_match["has_sorry"],
            }
        return True, payload

    def tool_audit_sorrys_and_axioms(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        scan = scan_repository(self.repo_root)
        mod_filter = str(args.get("module", "") or "").strip()
        include_escapes = bool(args.get("include_escapes", True))
        pp_only = bool(args.get("physproof_closure_only", False))
        pp_set = set(scan["physproof_closure"])

        core_cats = {"sorry", "admit", "stop", "axiom"}
        findings: List[Dict[str, Any]] = []
        counts_by_cat: Dict[str, int] = {}
        occ_by_cat: Dict[str, int] = {}
        by_module_map: Dict[str, Dict[str, Any]] = {}
        pp_closure_axioms = 0
        pp_closure_sorrys = 0

        for m in sorted(scan["modules"].keys()):
            info = scan["modules"][m]
            for f in info["audit_findings"]:
                if m in pp_set:
                    if f["category"] == "axiom":
                        pp_closure_axioms += 1
                    elif f["category"] in SORRY_LIKE_CATEGORIES:
                        pp_closure_sorrys += 1
                if pp_only and m not in pp_set:
                    continue
                if mod_filter and not (m.startswith(mod_filter) or info["path"].startswith(mod_filter)):
                    continue
                if not include_escapes and f["category"] not in core_cats:
                    continue
                findings.append(f)
                cat = f["category"]
                counts_by_cat[cat] = counts_by_cat.get(cat, 0) + 1
                occ_by_cat[cat] = occ_by_cat.get(cat, 0) + f.get("occurrences", 1)
                bm = by_module_map.setdefault(
                    m,
                    {"module": m, "path": info["path"], "physproof_closure": m in pp_set, "total": 0, "categories": {}},
                )
                bm["total"] += 1
                bm["categories"][cat] = bm["categories"].get(cat, 0) + 1

        by_module = sorted(by_module_map.values(), key=lambda x: (-x["total"], x["module"]))

        return True, {
            "ok": True,
            "method": "lexical",
            "limitations": "Comment-aware regex scan of source text, not of elaborated terms: it cannot see sorry reached "
            "through other declarations, sorry-producing macros defined under other names, or whether a file compiles. "
            "Treat it as a fast pre-check; lqi_check_module(print_axioms=true) or `#print axioms` is authoritative.",
            "summary": {
                "total_findings": len(findings),
                "files_affected": len(by_module),
                "counts_by_category": counts_by_cat,
                "occurrences_by_category": occ_by_cat,
                "sorry_count": occ_by_cat.get("sorry", 0),
                "admit_count": occ_by_cat.get("admit", 0),
                "stop_count": occ_by_cat.get("stop", 0),
                "axiom_count": counts_by_cat.get("axiom", 0),
                "physproof_closure_axiom_free": (pp_closure_axioms == 0),
                "physproof_closure_sorry_lines": pp_closure_sorrys,
                "physproof_closure_modules": len(pp_set),
            },
            "by_module": by_module,
            "findings": findings,
        }

    def tool_import_graph(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        scan = scan_repository(self.repo_root)
        mods = scan["modules"]
        imp_local = scan["imports_local"]
        imp_ext = scan["imports_external"]
        imp_by = scan["imported_by"]

        focus_raw = str(args.get("module", "") or "").strip()
        include_external = bool(args.get("include_external", False))
        fmt = str(args.get("format", "json") or "json")

        focus: Optional[str] = None
        if focus_raw:
            if focus_raw in mods:
                focus = focus_raw
            else:
                _, rel_posix, err = resolve_repo_path(self.repo_root, focus_raw, require_lean=True)
                if not err and rel_posix:
                    cand = module_name_from_rel(rel_posix)
                    if cand in mods:
                        focus = cand
            if focus is None:
                return False, {"ok": False, "error": "module_not_found", "module": focus_raw}

        def bfs(start: str, adj: Dict[str, List[str]]) -> List[str]:
            seen: Set[str] = set()
            stack = list(adj.get(start, []))
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                for nxt in adj.get(cur, []):
                    if nxt not in seen:
                        stack.append(nxt)
            return sorted(seen)

        # Cycle check via DFS coloring
        color: Dict[str, int] = {}
        cycles: List[List[str]] = []

        def dfs(u: str, trail: List[str]) -> None:
            color[u] = 1
            trail.append(u)
            for v in imp_local.get(u, []):
                c = color.get(v, 0)
                if c == 1:
                    idx = trail.index(v)
                    cycles.append(trail[idx:] + [v])
                elif c == 0:
                    dfs(v, trail)
            trail.pop()
            color[u] = 2

        for m in sorted(mods.keys()):
            if color.get(m, 0) == 0:
                dfs(m, [])

        payload: Dict[str, Any] = {
            "ok": True,
            "module_count": len(mods),
            "edge_count": sum(len(v) for v in imp_local.values()),
            "acyclic": len(cycles) == 0,
            "cycles": cycles[:10],
        }

        if focus:
            trans_deps = bfs(focus, imp_local)
            trans_rev = bfs(focus, imp_by)
            payload["focus"] = {
                "module": focus,
                "direct_imports": imp_local.get(focus, []),
                "direct_imported_by": imp_by.get(focus, []),
                "transitive_imports": trans_deps,
                "transitive_imported_by": trans_rev,
                "external_imports": imp_ext.get(focus, []) if include_external else [],
            }
            if fmt == "mermaid":
                lines = ["flowchart LR"]
                subset = set([focus] + imp_local.get(focus, []) + imp_by.get(focus, []))
                for u in sorted(subset):
                    for v in imp_local.get(u, []):
                        if v in subset:
                            lines.append(f'  "{u}" --> "{v}"')
                payload["mermaid"] = "\n".join(lines)
        else:
            roots = sorted(m for m in mods if not imp_by.get(m))
            leaves = sorted(m for m in mods if not imp_local.get(m))
            payload["roots"] = roots
            payload["leaves"] = leaves
            payload["imports"] = imp_local
            payload["imported_by"] = imp_by
            if include_external:
                payload["external_imports"] = imp_ext
            if fmt == "mermaid":
                lines = ["flowchart LR"]
                for u in sorted(imp_local.keys()):
                    for v in imp_local[u]:
                        lines.append(f'  "{u}" --> "{v}"')
                payload["mermaid"] = "\n".join(lines)

        return True, payload

    def tool_check_module(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if not self.exec_allowed():
            return False, {
                "ok": False,
                "checked": False,
                "error": "exec_disabled",
                "hint": "lqi_check_module runs Lean, which executes code from the lakefile and the file. "
                "Enable agent_allow_exec or LQI_ALLOW_EXEC=1 (and do not pass --read-only).",
            }
        mod_ref = str(args.get("module", "") or "").strip()
        target, rel_posix, err = resolve_repo_path(self.repo_root, mod_ref, require_lean=True, for_write=False)
        if err or target is None or rel_posix is None:
            return False, {"ok": False, "error": err or "invalid_module", "module": mod_ref}
        if not target.exists():
            return False, {"ok": False, "error": "module_not_found", "path": rel_posix}

        timeout_s = _int_arg(args, "timeout_seconds", _int_arg(self.config, "lake_timeout_seconds", 120), 5, 600)
        force_run = bool(args.get("force_run", False))
        print_axioms = bool(args.get("print_axioms", False))
        extra_args_raw = args.get("extra_args") or []
        extra_args: List[str] = []
        if isinstance(extra_args_raw, list):
            for flag in extra_args_raw:
                fs = str(flag).strip()
                if not lean_flag_allowed(fs):
                    return False, {
                        "ok": False,
                        "error": "disallowed_lean_flag",
                        "flag": fs,
                        "hint": "Allowed: --json, --tstack=<n>, -DmaxHeartbeats=<n>0>, -DmaxRecDepth=<n>0>, "
                        "-DsynthInstance.maxHeartbeats/maxSize=<n>0>, -DwarningAsError=<bool>, -Dpp.*, -Dtrace.*, -Dlinter.*.",
                    }
                extra_args.append(fs)
        if print_axioms and "--json" in extra_args:
            return False, {"ok": False, "error": "print_axioms_incompatible_with_json"}
        if print_axioms and any(f.startswith("-Dpp.") for f in extra_args):
            # pp.* options change how `#print axioms` output is printed and parsed.
            return False, {"ok": False, "error": "print_axioms_incompatible_with_pp_flags"}

        tc = inspect_toolchain_info(self.repo_root)
        env = tc["local_environment"]
        if not env["lake_available"]:
            return True, {
                "ok": True,
                "checked": False,
                "toolchain_available": False,
                "module": module_name_from_rel(rel_posix),
                "path": rel_posix,
                "required_toolchain": tc["required_toolchain"],
                "hint": "Install elan/Lean 4 (https://elan.lean-lang.org) and run `lake exe cache get` to enable live Lean type-checking.",
            }

        if not force_run and (not env["lake_packages_ready"] or not env["required_toolchain_installed"]):
            return True, {
                "ok": True,
                "checked": False,
                "toolchain_available": True,
                "lake_cache_ready": env["lake_packages_ready"],
                "required_toolchain_installed": env["required_toolchain_installed"],
                "required_toolchain": tc["required_toolchain"],
                "installed_toolchains": env["installed_toolchains"],
                "module": module_name_from_rel(rel_posix),
                "path": rel_posix,
                "hint": "Populate Mathlib oleans with `lake exe cache get` (and install toolchain `"
                + tc["required_toolchain"]
                + "`), or pass `force_run: true` to invoke `lake env lean` directly.",
            }

        probe_dir: Optional[tempfile.TemporaryDirectory] = None
        probe_from_line: Optional[int] = None
        probe_names: List[str] = []
        lean_target = rel_posix
        if print_axioms:
            # Check a copy with `#print axioms` probes appended, so one Lean run gives both the
            # file's diagnostics and Lean's own account of what each declaration depends on.
            src_text, _ = decode_source(target.read_bytes())
            probe_names = axiom_probe_names(parse_lean_file(target, self.repo_root)["declarations"])
            src_text = src_text.rstrip("\n")
            # Lean counts lines by "\n" only (str.splitlines also splits on \f, \u2028, ...).
            probe_from_line = src_text.count("\n") + 3
            probe_dir = tempfile.TemporaryDirectory(prefix="lqi_axioms_")
            probe_file = Path(probe_dir.name) / target.name
            probe_file.write_text(
                src_text + "\n\n" + "".join(f"set_option pp.fullNames true in #print axioms {n}\n" for n in probe_names),
                encoding="utf-8",
                newline="\n",
            )
            lean_target = str(probe_file)

        lake_bin = find_executable("lake")
        if lake_bin is None:
            return False, {"ok": False, "checked": False, "error": "lake_not_found", "path": rel_posix}
        cmd = [lake_bin, "env", "lean"] + extra_args + [lean_target]
        t0 = time.monotonic()
        try:
            proc = run_text_command(cmd, cwd=str(self.repo_root), timeout=timeout_s)
            elapsed = round(time.monotonic() - t0, 3)
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            diag = parse_lean_diagnostics(combined, probe_from_line=probe_from_line)
            if probe_dir is not None:
                for d in diag["diagnostics"]:
                    if d["file"] and Path(d["file"]).name == target.name:
                        d["file"] = rel_posix
                for loc in diag["sorry_locations"]:
                    if loc["file"] and Path(loc["file"]).name == target.name:
                        loc["file"] = rel_posix
            clean_exit = proc.returncode == 0 or bool(diag["probe_errors"])
            compiled = clean_exit and diag["root_errors"] == 0 and diag["cascade_bad_import_errors"] == 0
            sorry_free = diag["sorry_warnings"] == 0
            # Lean exits 0 for a file full of sorry (it only warns), so `ok` also requires
            # that no declaration uses sorry. `compiled` keeps the bare compile result.
            ok = compiled and sorry_free
            # In-file escapes (`set_option warn.sorry false`, debug.skipKernelTC, `#exit`)
            # make Lean's own result look cleaner than it is, so they also block ok.
            source_escapes = [
                {"category": f["category"], "line": f["line"], "snippet": f["snippet"]}
                for f in parse_lean_file(target, self.repo_root)["audit_findings"]
                if f["category"] in CHECK_SOURCE_ESCAPE_CATEGORIES
            ]
            ok = ok and not source_escapes
            axiom_report: Dict[str, Any] = {}
            if print_axioms:
                # Lean prints messages on stdout; stderr is ignored so a file cannot append
                # fake reports after the probes' own output.
                axioms = parse_print_axioms(proc.stdout)
                sorry_dependent = sorted(n for n, ax in axioms.items() if "sorryAx" in ax)
                nonstandard = {
                    n: [a for a in ax if a not in STANDARD_AXIOMS and a != "sorryAx"]
                    for n, ax in sorted(axioms.items())
                    if any(a not in STANDARD_AXIOMS and a != "sorryAx" for a in ax)
                }
                # A probe Lean never answered (e.g. after `#exit`, or a name it could not
                # resolve) is an unchecked declaration, so it cannot count as clean.
                resolved = {_probe_name_key(n) for n in axioms}
                unresolved = [n for n in probe_names if _probe_name_key(n) not in resolved]
                axioms_complete = not diag["probe_errors"] and not unresolved
                # A repo file that redefines `#print axioms` could make every probe report clean.
                overrides = print_axioms_overrides(self.repo_root)
                axioms_clean = compiled and axioms_complete and not sorry_dependent and not nonstandard and not overrides
                ok = ok and axioms_clean
                axiom_report = {
                    "axioms_checked": True,
                    "axioms_clean": axioms_clean,
                    "axioms_complete": axioms_complete,
                    "declarations_probed": len(probe_names),
                    "declarations_resolved": len(probe_names) - len(unresolved),
                    "unresolved_declarations": unresolved[:200],
                    "print_axioms_overrides": overrides,
                    "sorry_dependent_declarations": sorry_dependent,
                    "nonstandard_axioms": nonstandard,
                    "axioms": axioms,
                    "axiom_probe_errors": diag["probe_errors"],
                }
            payload = {
                "ok": ok,
                "checked": True,
                "compiled": compiled,
                "sorry_free": sorry_free,
                "source_escapes": source_escapes,
                "toolchain_available": True,
                "module": module_name_from_rel(rel_posix),
                "path": rel_posix,
                "command": ["lake"] + cmd[1:],  # resolved binary path not echoed to clients
                "extra_args": extra_args,
                "trust_degraded": bool(extra_args),
                "exit_code": proc.returncode,
                "duration_seconds": elapsed,
                "diagnostics": diag["diagnostics"],
                "root_errors": diag["root_errors"],
                "cascade_bad_import_errors": diag["cascade_bad_import_errors"],
                "warnings": diag["warnings"],
                "sorry_warnings": diag["sorry_warnings"],
                "sorry_locations": diag["sorry_locations"],
                **axiom_report,
                "output_tail": combined[-4000:],
            }
            self.events.publish("check_finished", {"module": payload["module"], "exit_code": proc.returncode, "duration_seconds": elapsed})
            return ok, payload
        except subprocess.TimeoutExpired:
            return False, {
                "ok": False,
                "checked": False,
                "error": "lean_check_timeout",
                "module": module_name_from_rel(rel_posix),
                "timeout_seconds": timeout_s,
            }
        finally:
            if probe_dir is not None:
                probe_dir.cleanup()

    def _backup_file(self, rel_posix: str, old_bytes: bytes) -> str:
        """Save a byte-exact copy of a file under .lqi-mcp-backups/<UTC stamp>/ and return its repo path.

        The stamp has microseconds; if a backup of the same file already exists under it
        (two writes within one microsecond, or a coarse clock), a -<n> suffix keeps both.
        """
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backups_root = self.repo_root / ".lqi-mcp-backups"
        if backups_root.is_symlink() or not _is_relative_to(backups_root.resolve(), self.repo_root):
            # A checkout that ships .lqi-mcp-backups as a link must not get file copies written
            # elsewhere; failing here also stops the write that needed the backup.
            raise OSError(f"{BACKUP_DIR_REL} is a link or leaves the repository; refusing to write backups")
        bfile = backups_root / stamp / rel_posix
        n = 0
        with self._backup_lock:
            while bfile.exists():
                n += 1
                bfile = backups_root / f"{stamp}-{n}" / rel_posix
            bfile.parent.mkdir(parents=True, exist_ok=True)
            # "xb": never overwrite an existing backup, even if another process raced us.
            with open(bfile, "xb") as fh:
                fh.write(old_bytes)
        return bfile.relative_to(self.repo_root).as_posix()

    def tool_write_module(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if not self.writes_allowed():
            return False, {"ok": False, "error": "writes_disabled", "hint": "Enable agent_allow_writes or LQI_ALLOW_WRITES=1."}

        raw_path = str(args.get("path", "") or "").strip()
        target, rel_posix, err = resolve_repo_path(self.repo_root, raw_path, require_lean=True, for_write=True)
        if err or target is None or rel_posix is None:
            return False, {"ok": False, "error": err or "invalid_path", "path": raw_path}

        mode = str(args.get("mode", "overwrite") or "overwrite")
        dry_run = bool(args.get("dry_run", False))
        # Backups are mandatory: `create_backup` is still accepted for compatibility but ignored.
        verify_lean = bool(args.get("verify_with_lean", False))

        existed = target.exists()
        # Edit on '\n'-normalised text; write back with the file's own line ending
        # (new files get '\n'), so an edit never turns an LF file into CRLF or back.
        old_bytes = target.read_bytes() if existed else b""
        old_content, eol = decode_source(old_bytes)

        if mode == "create":
            if existed:
                return False, {"ok": False, "error": "file_already_exists", "path": rel_posix}
            if "content" not in args or args["content"] is None:
                return False, {"ok": False, "error": "missing_content"}
            new_content = normalize_newlines(str(args["content"]))
        elif mode == "overwrite":
            if "content" not in args or args["content"] is None:
                return False, {"ok": False, "error": "missing_content"}
            new_content = normalize_newlines(str(args["content"]))
        elif mode == "replace_text":
            if not existed:
                return False, {"ok": False, "error": "module_not_found", "path": rel_posix}
            old_text = normalize_newlines(str(args.get("old_text", "") or ""))
            new_text = normalize_newlines(str(args.get("new_text", "") if args.get("new_text") is not None else ""))
            if not old_text:
                return False, {"ok": False, "error": "missing_old_text"}
            occ = old_content.count(old_text)
            if occ == 0:
                return False, {"ok": False, "error": "old_text_not_found", "path": rel_posix}
            if occ > 1:
                return False, {"ok": False, "error": "old_text_ambiguous", "occurrences": occ, "path": rel_posix}
            new_content = old_content.replace(old_text, new_text, 1)
        elif mode == "replace_range":
            if not existed:
                return False, {"ok": False, "error": "module_not_found", "path": rel_posix}
            s_line = _int_arg(args, "start_line", 0)
            e_line = _int_arg(args, "end_line", 0)
            if s_line < 1 or e_line < s_line:
                return False, {"ok": False, "error": "invalid_line_range", "start_line": s_line, "end_line": e_line}
            lines = old_content.splitlines(keepends=True)
            if s_line > len(lines) + 1:
                return False, {"ok": False, "error": "start_line_out_of_bounds", "total_lines": len(lines)}
            repl = normalize_newlines(str(args.get("content", "") if args.get("content") is not None else ""))
            if repl and not repl.endswith("\n"):
                repl += "\n"
            new_content = "".join(lines[: s_line - 1]) + repl + "".join(lines[e_line:])
        else:
            return False, {"ok": False, "error": "unknown_write_mode", "mode": mode}

        diff_lines = list(
            difflib.unified_diff(
                old_content.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{rel_posix}",
                tofile=f"b/{rel_posix}",
                n=3,
            )
        )
        diff_preview = "".join(diff_lines)
        if len(diff_preview) > 8000:
            diff_preview = diff_preview[:7960] + "\n... [diff truncated]\n"
        lines_added, lines_removed = diff_line_stats(diff_lines)
        new_bytes = encode_source(new_content, eol)

        backup_rel: Optional[str] = None
        bytes_written = 0
        if not dry_run:
            if existed:
                backup_rel = self._backup_file(rel_posix, old_bytes)

            target.parent.mkdir(parents=True, exist_ok=True)
            bytes_written = write_source(target, new_content, eol)
            self.events.publish(
                "module_written",
                {
                    "path": rel_posix,
                    "module": module_name_from_rel(rel_posix),
                    "mode": mode,
                    "created": not existed,
                    "bytes": bytes_written,
                },
            )

        payload: Dict[str, Any] = {
            "ok": True,
            "written": not dry_run,
            "path": rel_posix,
            "module": module_name_from_rel(rel_posix),
            "mode": mode,
            "dry_run": dry_run,
            "created": not existed,
            "bytes_written": bytes_written,
            "line_ending": "crlf" if eol == "\r\n" else "lf",
            "lines_before": len(old_content.splitlines()),
            "lines_after": len(new_content.splitlines()),
            "lines_added": lines_added,
            "lines_removed": lines_removed,
            "sha256_before": sha256_hex(old_bytes) if existed else None,
            "sha256_after": sha256_hex(new_bytes),
            "backup_path": backup_rel,
            "diff_preview": diff_preview,
        }

        if verify_lean and not dry_run:
            chk_ok, chk = self.tool_check_module({"module": rel_posix})
            payload["lean_check"] = chk
            # The caller asked for a verified edit: report failure (isError) unless Lean
            # actually checked the file, it compiled and no declaration uses sorry.
            verified = bool(chk_ok and chk.get("checked") and chk.get("ok"))
            payload["verified"] = verified
            payload["ok"] = verified
            rollback = _parse_bool(args.get("rollback_on_error"), True)
            payload["rolled_back"] = False
            # Only a file Lean checked and found broken is undone. A sorry is an honest open
            # goal (typed-sorry policy), and a check that did not run says nothing about the edit.
            if rollback and chk.get("checked") is True and chk.get("compiled") is False:
                payload.update(self._rollback_write(target, rel_posix, existed, old_bytes, new_bytes))
            return verified, payload

        return True, payload

    def _rollback_write(self, target: Path, rel_posix: str, existed: bool, old_bytes: bytes, new_bytes: bytes) -> Dict[str, Any]:
        """Undo a write whose Lean check failed: restore old_bytes, or remove a file the write created.

        The failed version is saved as a backup first, so nothing the agent wrote is lost. If
        the file changed again since the write (another client), it is left alone.
        """
        try:
            current = target.read_bytes() if target.exists() else None
        except OSError:
            current = None
        if current != new_bytes:
            return {"rolled_back": False, "rollback_skipped": "file_changed_since_write"}
        failed_rel = self._backup_file(rel_posix, new_bytes)
        if existed:
            with open(target, "wb") as fh:
                fh.write(old_bytes)
        else:
            target.unlink()
        self.events.publish("module_rolled_back", {"path": rel_posix, "module": module_name_from_rel(rel_posix), "removed": not existed})
        return {
            "rolled_back": True,
            "removed_created_file": not existed,
            "failed_edit_backup_path": failed_rel,
            "hint": "Lean reported errors, so the previous contents were put back. The failed version is at "
            "failed_edit_backup_path; pass rollback_on_error=false to keep a partial edit.",
        }

    def tool_append_theorem_stub(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if not self.writes_allowed():
            return False, {"ok": False, "error": "writes_disabled", "hint": "Enable agent_allow_writes or LQI_ALLOW_WRITES=1."}

        raw_path = str(args.get("path", "") or "").strip()
        target, rel_posix, err = resolve_repo_path(self.repo_root, raw_path, require_lean=True, for_write=True)
        if err or target is None or rel_posix is None:
            return False, {"ok": False, "error": err or "invalid_path", "path": raw_path}

        name = str(args.get("name", "") or "").strip()
        if not name or not VALID_LEAN_IDENT_RX.match(name):
            return False, {"ok": False, "error": "invalid_declaration_name", "name": name}

        kind = str(args.get("kind", "theorem") or "theorem")
        if kind not in ("theorem", "lemma"):
            return False, {"ok": False, "error": "invalid_stub_kind", "kind": kind}

        statement = str(args.get("statement", "") or "").strip()
        if not statement:
            return False, {"ok": False, "error": "empty_statement"}

        if statement_looks_vacuous(statement):
            return False, {
                "ok": False,
                "error": "vacuous_statement_rejected",
                "policy": "typed-sorry-over-weakening",
                "hint": "Provide the genuine mathematical Prop statement with `sorry` rather than a trivial/vacuous placeholder.",
            }

        binders = str(args.get("binders", "") or "").strip()
        docstring = str(args.get("docstring", "") or "").strip()
        namespace = str(args.get("namespace", "") or "").strip()
        imports_raw = args.get("imports") or []
        create_if_missing = bool(args.get("create_if_missing", True))
        dry_run = bool(args.get("dry_run", False))

        if namespace and not VALID_LEAN_IDENT_RX.match(namespace):
            return False, {"ok": False, "error": "invalid_namespace", "namespace": namespace}

        # The stub is spliced into Lean source, so its fields must not be able to end the
        # declaration and start another command (which Lean would run on the next check).
        for field_name, field_val in (("statement", statement), ("binders", binders)):
            if "\n" in field_val or "\r" in field_val:
                return False, {"ok": False, "error": "invalid_stub_field", "field": field_name, "reason": "newline_not_allowed"}
            bad = STUB_FORBIDDEN_TOKEN_RX.search(field_val)
            if bad:
                return False, {
                    "ok": False,
                    "error": "invalid_stub_field",
                    "field": field_name,
                    "reason": "forbidden_token",
                    "token": bad.group(0),
                    "hint": "Statements and binders may not contain `:=`, comments, attributes, `#` commands or command "
                    "keywords. Write `Finset.card s` instead of `#s`; use lqi_write_module for anything else.",
                }
        if "/-" in docstring or "-/" in docstring:
            return False, {"ok": False, "error": "invalid_stub_field", "field": "docstring", "reason": "comment_delimiter_not_allowed"}
        if not isinstance(imports_raw, list):
            return False, {"ok": False, "error": "invalid_stub_field", "field": "imports", "reason": "must_be_a_list"}
        imports: List[str] = []
        for imp in imports_raw:
            im_s = str(imp).strip()
            if not im_s:
                continue
            if not VALID_LEAN_IDENT_RX.match(im_s):
                return False, {"ok": False, "error": "invalid_stub_field", "field": "imports", "reason": "invalid_module_name", "import": im_s}
            imports.append(im_s)

        existed = target.exists()
        if not existed and not create_if_missing:
            return False, {"ok": False, "error": "module_not_found", "path": rel_posix}

        old_bytes = target.read_bytes() if existed else b""
        old_content, eol = decode_source(old_bytes)
        if existed:
            parsed = parse_lean_file(target, self.repo_root)
            existing_names = {d["name"] for d in parsed["declarations"]} | {d["full_name"] for d in parsed["declarations"]}
            cand_full = f"{namespace}.{name}" if namespace else name
            if name in existing_names or cand_full in existing_names:
                return False, {"ok": False, "error": "duplicate_declaration_name", "name": name, "path": rel_posix}

        stub_lines: List[str] = []
        if docstring:
            stub_lines.append(f"/-- {docstring} -/")
        header = f"{kind} {name}"
        if binders:
            header += f" {binders}"
        header += f" :\n    {statement} := by"
        stub_lines.append(header)
        stub_lines.append("  -- TODO: discharge sorry without weakening the statement")
        stub_lines.append("  sorry")

        block = normalize_newlines("\n".join(stub_lines))
        if namespace:
            block = f"namespace {namespace}\n\n{block}\n\nend {namespace}"

        if existed:
            sep = "\n\n" if old_content.endswith("\n") else "\n\n"
            new_content = old_content.rstrip("\n") + sep + block + "\n"
        else:
            header_parts = [f"import {im_s}" for im_s in imports]
            prefix_txt = ("\n".join(header_parts) + "\n\n") if header_parts else ""
            new_content = prefix_txt + block + "\n"

        stub_diff = list(
            difflib.unified_diff(
                old_content.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{rel_posix}",
                tofile=f"b/{rel_posix}",
                n=2,
            )
        )
        diff_preview = "".join(stub_diff)
        lines_added, lines_removed = diff_line_stats(stub_diff)

        backup_rel: Optional[str] = None
        if not dry_run:
            if existed:
                backup_rel = self._backup_file(rel_posix, old_bytes)
            target.parent.mkdir(parents=True, exist_ok=True)
            write_source(target, new_content, eol)
            self.events.publish(
                "theorem_stub_appended",
                {"path": rel_posix, "module": module_name_from_rel(rel_posix), "kind": kind, "name": name},
            )

        return True, {
            "ok": True,
            "path": rel_posix,
            "module": module_name_from_rel(rel_posix),
            "kind": kind,
            "name": name,
            "created": not existed,
            "dry_run": dry_run,
            "lines_added": lines_added,
            "lines_removed": lines_removed,
            "sha256_before": sha256_hex(old_bytes) if existed else None,
            "sha256_after": sha256_hex(encode_source(new_content, eol)),
            "backup_path": backup_rel,
            "vacuity_check": "heuristic",
            "stub": block,
            "diff_preview": diff_preview,
        }

    @staticmethod
    def _stamp_sort_key(stamp: str) -> Tuple[str, int, int]:
        m = BACKUP_STAMP_RX.match(stamp)
        if not m:
            return ("", 0, 0)
        return (m.group(1), int(m.group(2) or 0), int(m.group(3) or 0))

    @staticmethod
    def _stamp_iso(stamp: str) -> Optional[str]:
        m = BACKUP_STAMP_RX.match(stamp)
        if not m:
            return None
        try:
            dt = datetime.strptime(m.group(1) + (m.group(2) or "000000"), "%Y%m%dT%H%M%S%f")
        except ValueError:
            return None
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _backup_source(self, stamp: str, rel_posix: str) -> Tuple[Optional[Path], Optional[str]]:
        """The backup file for (stamp, file) as a regular, non-symlinked file inside .lqi-mcp-backups/."""
        broot = self.repo_root / BACKUP_DIR_REL
        node = broot
        parts = [stamp] + rel_posix.split("/")
        if node.is_symlink():
            return None, "backup_path_escape_forbidden"
        for part in parts:
            node = node / part
            if node.is_symlink():
                return None, "backup_path_escape_forbidden"
        if not node.is_file():
            return None, "backup_not_found"
        try:
            if not _is_relative_to(node.resolve(strict=True), broot.resolve(strict=True)):
                return None, "backup_path_escape_forbidden"
        except OSError:
            return None, "backup_not_found"
        return node, None

    def tool_list_backups(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        limit = _int_arg(args, "limit", 50, 1, MAX_BACKUP_LIST)
        raw_path = str(args.get("path", "") or "").strip()
        want: Optional[str] = None
        if raw_path:
            _, want, err = resolve_repo_path(self.repo_root, raw_path, require_lean=True)
            if err or want is None:
                return False, {"ok": False, "error": err or "invalid_path", "path": raw_path}

        broot = self.repo_root / BACKUP_DIR_REL
        found: List[Tuple[str, str, Path]] = []
        if broot.is_dir() and not broot.is_symlink():
            stamp_dirs = sorted(
                (d for d in broot.iterdir() if BACKUP_STAMP_RX.match(d.name) and d.is_dir() and not d.is_symlink()),
                key=lambda d: self._stamp_sort_key(d.name),
                reverse=True,
            )
            for sdir in stamp_dirs:
                if want is not None:
                    bfile, berr = self._backup_source(sdir.name, want)
                    if bfile is not None and berr is None:
                        found.append((sdir.name, want, bfile))
                else:
                    files: List[Tuple[str, Path]] = []
                    for dirpath, dirnames, filenames in os.walk(sdir):  # does not descend into symlinked dirs
                        dirnames.sort()
                        for fname in sorted(filenames):
                            fpath = Path(dirpath) / fname
                            if fname.endswith(".lean") and not fpath.is_symlink() and fpath.is_file():
                                files.append((fpath.relative_to(sdir).as_posix(), fpath))
                    found.extend((sdir.name, rel, fp) for rel, fp in files)
                if len(found) > limit:
                    break

        truncated = len(found) > limit
        current_hash: Dict[str, Optional[str]] = {}
        backups: List[Dict[str, Any]] = []
        for stamp, rel, bfile in found[:limit]:
            if rel not in current_hash:
                cur = self.repo_root / rel
                try:
                    current_hash[rel] = sha256_hex(cur.read_bytes()) if cur.is_file() else None
                except OSError:
                    current_hash[rel] = None
            data = bfile.read_bytes()
            digest = sha256_hex(data)
            backups.append(
                {
                    "stamp": stamp,
                    "saved_at": self._stamp_iso(stamp),
                    "path": rel,
                    "backup_path": bfile.relative_to(self.repo_root).as_posix(),
                    "bytes": len(data),
                    "sha256": digest,
                    "current_exists": current_hash[rel] is not None,
                    "matches_current": digest == current_hash[rel],
                }
            )
        return True, {
            "ok": True,
            "backup_dir": BACKUP_DIR_REL,
            "path_filter": want,
            "count": len(backups),
            "truncated": truncated,
            "backups": backups,
            "hint": "Undo an edit with lqi_restore_backup(stamp=..., path=...); try dry_run=true first.",
        }

    def tool_restore_backup(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if not self.writes_allowed():
            return False, {"ok": False, "error": "writes_disabled", "hint": "Enable agent_allow_writes or LQI_ALLOW_WRITES=1."}

        stamp = str(args.get("stamp", "") or "").strip()
        if not BACKUP_STAMP_RX.match(stamp):
            return False, {"ok": False, "error": "invalid_backup_stamp", "stamp": stamp[:100], "hint": "Use a stamp from lqi_list_backups."}
        raw_path = str(args.get("path", "") or "").strip()
        target, rel_posix, err = resolve_repo_path(self.repo_root, raw_path, require_lean=True, for_write=True)
        if err or target is None or rel_posix is None:
            return False, {"ok": False, "error": err or "invalid_path", "path": raw_path}
        bfile, berr = self._backup_source(stamp, rel_posix)
        if berr or bfile is None:
            return False, {"ok": False, "error": berr or "backup_not_found", "stamp": stamp, "path": rel_posix}
        dry_run = bool(args.get("dry_run", False))

        data = bfile.read_bytes()
        existed = target.exists()
        cur = target.read_bytes() if existed else b""
        restored_from = bfile.relative_to(self.repo_root).as_posix()
        base: Dict[str, Any] = {
            "path": rel_posix,
            "module": module_name_from_rel(rel_posix),
            "stamp": stamp,
            "restored_from": restored_from,
            "dry_run": dry_run,
        }
        if existed and cur == data:
            return True, dict(base, ok=True, restored=False, already_current=True, sha256_after=sha256_hex(data))

        old_text, _ = decode_source(cur)
        new_text, _ = decode_source(data)
        diff_lines = list(
            difflib.unified_diff(
                old_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=f"a/{rel_posix}",
                tofile=f"b/{rel_posix}",
                n=3,
            )
        )
        diff_preview = "".join(diff_lines)
        if len(diff_preview) > 8000:
            diff_preview = diff_preview[:7960] + "\n... [diff truncated]\n"
        lines_added, lines_removed = diff_line_stats(diff_lines)

        backup_rel: Optional[str] = None
        if not dry_run:
            # Back up what is there now, so the restore itself can be undone.
            if existed:
                backup_rel = self._backup_file(rel_posix, cur)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "wb") as fh:  # byte-exact: the backup keeps its own line endings
                fh.write(data)
            self.events.publish(
                "module_restored",
                {"path": rel_posix, "module": module_name_from_rel(rel_posix), "stamp": stamp, "created": not existed},
            )
        return True, dict(
            base,
            ok=True,
            restored=not dry_run,
            already_current=False,
            created=not existed,
            bytes=len(data),
            lines_added=lines_added,
            lines_removed=lines_removed,
            sha256_before=sha256_hex(cur) if existed else None,
            sha256_after=sha256_hex(data),
            backup_path=backup_rel,
            diff_preview=diff_preview,
        )

    def audit_history(self, limit: int = HISTORY_RESOURCE_ENTRIES) -> Dict[str, Any]:
        """The newest ``limit`` audit.jsonl entries (oldest first), read from the end of the file."""
        log_file = self.repo_root / AUDIT_LOG_REL
        enabled = bool(self.writes_allowed() and self.config.get("agent_audit_log", True))
        entries: List[Dict[str, Any]] = []
        try:
            if log_file.is_file() and not log_file.is_symlink():
                with open(log_file, "rb") as fh:
                    fh.seek(0, os.SEEK_END)
                    size = fh.tell()
                    tail_bytes = min(size, 2 * 1024 * 1024)
                    fh.seek(size - tail_bytes)
                    # Split on "\n" only: str.splitlines also splits on U+2028, U+0085, ...,
                    # which a crafted path or argument could use to hide its own entry.
                    tail = [ln.rstrip("\r") for ln in fh.read().decode("utf-8", errors="replace").split("\n") if ln.strip()]
                if tail_bytes < size and tail:
                    tail = tail[1:]  # first line may be cut in half
                for ln in tail[-limit:]:
                    try:
                        row = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        entries.append(row)
        except OSError as exc:
            return {"ok": False, "error": "audit_log_unreadable", "detail": self._error_detail(exc), "audit_log": AUDIT_LOG_REL}
        return {
            "ok": True,
            "audit_log": AUDIT_LOG_REL,
            "logging_enabled": enabled,
            "count": len(entries),
            "entries": entries,
        }

    def tool_run_build(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if not self.writes_allowed():
            return False, {"ok": False, "error": "writes_disabled", "hint": "Enable agent_allow_writes or LQI_ALLOW_WRITES=1."}
        if not self.exec_allowed():
            return False, {"ok": False, "error": "exec_disabled", "hint": "Enable agent_allow_exec or LQI_ALLOW_EXEC=1."}

        raw_target = str(args.get("target", "") or "").strip()
        timeout_s = _int_arg(args, "timeout_seconds", 300, 5, 1800)
        force_run = bool(args.get("force_run", False))

        targets: List[str] = []
        if raw_target == "physproof_closure":
            agg_rel = Path(*PHYSPROOF_AGGREGATOR.split(".")).with_suffix(".lean")
            if (self.repo_root / agg_rel).is_file():
                targets = [PHYSPROOF_AGGREGATOR]
            else:
                targets = list(PHYSPROOF_CLOSURE_ROOTS)
        elif raw_target:
            targets = [t for t in raw_target.split() if t]
            bad = [t for t in targets if not SAFE_TARGET_TOKEN_RX.match(t)]
            if bad or len(targets) > MAX_BUILD_TARGETS:
                return False, {
                    "ok": False,
                    "error": "invalid_build_target",
                    "target": raw_target,
                    "rejected": bad[:10],
                    "hint": "Space-separated Lake targets: library or module names such as QuantumInfo.Finite.Entropy.SSA, "
                    "optionally +Module or name:facet. Options (anything starting with '-') and paths are not accepted.",
                }

        tc = inspect_toolchain_info(self.repo_root)
        env = tc["local_environment"]
        if not env["lake_available"]:
            return True, {
                "ok": True,
                "built": False,
                "toolchain_available": False,
                "targets": targets,
                "required_toolchain": tc["required_toolchain"],
                "hint": "Install elan/Lean 4 (https://elan.lean-lang.org) and run `lake exe cache get` before building.",
            }

        if not force_run and (not env["lake_packages_ready"] or not env["required_toolchain_installed"]):
            return True, {
                "ok": True,
                "built": False,
                "toolchain_available": True,
                "lake_cache_ready": env["lake_packages_ready"],
                "required_toolchain_installed": env["required_toolchain_installed"],
                "required_toolchain": tc["required_toolchain"],
                "installed_toolchains": env["installed_toolchains"],
                "targets": targets,
                "hint": "Run `lake exe cache get` (with toolchain `"
                + tc["required_toolchain"]
                + "`) first, or pass `force_run: true` to invoke `lake build` directly.",
            }

        lake_bin = find_executable("lake")
        if lake_bin is None:
            return False, {"ok": False, "built": False, "error": "lake_not_found", "targets": targets}
        cmd = [lake_bin, "build"] + targets
        t0 = time.monotonic()
        try:
            proc = run_text_command(cmd, cwd=str(self.repo_root), timeout=timeout_s)
            elapsed = round(time.monotonic() - t0, 3)
            combined = (proc.stdout + "\n" + proc.stderr).strip()
            diag = parse_lean_diagnostics(combined)
            payload = {
                "ok": proc.returncode == 0,
                "built": True,
                "toolchain_available": True,
                "command": ["lake"] + cmd[1:],  # resolved binary path not echoed to clients
                "targets": targets,
                "exit_code": proc.returncode,
                "duration_seconds": elapsed,
                "root_errors": diag["root_errors"],
                "cascade_bad_import_errors": diag["cascade_bad_import_errors"],
                "lake_meta_errors": diag["lake_meta_errors"],
                "warnings": diag["warnings"],
                "sorry_warnings": diag["sorry_warnings"],
                "sorry_locations": diag["sorry_locations"],
                "sorry_free": diag["sorry_warnings"] == 0,
                "diagnostics": diag["diagnostics"],
                "output_tail": combined[-6000:],
            }
            self.events.publish("build_finished", {"targets": targets, "exit_code": proc.returncode, "duration_seconds": elapsed})
            return proc.returncode == 0, payload
        except subprocess.TimeoutExpired:
            return False, {
                "ok": False,
                "built": False,
                "error": "lake_build_timeout",
                "targets": targets,
                "timeout_seconds": timeout_s,
            }

    def execute_tool(self, name: str, args: Optional[Dict[str, Any]] = None) -> Tuple[bool, Dict[str, Any]]:
        if not self.is_mcp_enabled():
            return False, {"ok": False, "error": "agent_mcp_disabled"}
        a = args if isinstance(args, dict) else {}
        dispatch = {
            "lqi_overview": lambda: self.tool_overview(),
            "lqi_list_modules": lambda: self.tool_list_modules(a),
            "lqi_search_declarations": lambda: self.tool_search_declarations(a),
            "lqi_read_module": lambda: self.tool_read_module(a),
            "lqi_audit_sorrys_and_axioms": lambda: self.tool_audit_sorrys_and_axioms(a),
            "lqi_import_graph": lambda: self.tool_import_graph(a),
            "lqi_check_module": lambda: self.tool_check_module(a),
            "lqi_write_module": lambda: self.tool_write_module(a),
            "lqi_append_theorem_stub": lambda: self.tool_append_theorem_stub(a),
            "lqi_list_backups": lambda: self.tool_list_backups(a),
            "lqi_restore_backup": lambda: self.tool_restore_backup(a),
            "lqi_run_build": lambda: self.tool_run_build(a),
        }
        fn = dispatch.get(name)
        if fn is None:
            return False, {"ok": False, "error": "unknown_tool", "tool": name}
        try:
            ok, payload = fn()
        except ToolArgumentError as exc:
            ok, payload = False, {"ok": False, "error": "invalid_argument", "tool": name, "argument": exc.argument, "detail": exc.detail}
        except Exception as exc:
            # One failing tool must not take the server (and every other tool) down with it.
            LOG.exception("tool %s raised", name)
            ok, payload = False, {"ok": False, "error": "internal_error", "tool": name, "detail": self._error_detail(exc)}
        self.events.publish("tool_call", {"tool": name, "ok": ok})
        if name in AUDITED_TOOLS:
            self._audit(name, a, ok, payload)
        else:
            LOG.debug("tool %s ok=%s", name, ok)
        return ok, payload

    def _audit(self, name: str, args: Dict[str, Any], ok: bool, payload: Dict[str, Any]) -> None:
        """Log a write/stub/build call to stderr and append it to .lqi-mcp-backups/audit.jsonl.

        The file is only written while writes are enabled, so a --read-only server never
        creates it; set agent_audit_log=false or LQI_MCP_AUDIT_LOG=0 to turn the file off.
        """
        entry: Dict[str, Any] = {
            "timestamp": _utc_now_iso(),
            "client": str(getattr(_REQUEST_CONTEXT, "client", "") or "local"),
            "tool": name,
            "ok": bool(ok),
            "error": payload.get("error"),
            # Caller-controlled strings are clipped, so one huge argument cannot bloat the log
            # or push earlier entries out of the window lqi://history reads.
            "path": str(payload.get("path") or args.get("path") or "")[:300] or None,
            "mode": args.get("mode")[:40] if isinstance(args.get("mode"), str) else None,
            "dry_run": payload.get("dry_run"),
            # Hashes of the whole file before and after the change, and diff line counts;
            # enough to match the log against git or a backup without storing contents.
            "sha256_before": payload.get("sha256_before"),
            "sha256_after": payload.get("sha256_after"),
            "lines_added": payload.get("lines_added"),
            "lines_removed": payload.get("lines_removed"),
            "backup_path": payload.get("backup_path"),
            "restored_from": payload.get("restored_from"),
            "rolled_back": payload.get("rolled_back"),
            "failed_edit_backup_path": payload.get("failed_edit_backup_path"),
            "targets": payload.get("targets"),
            "exit_code": payload.get("exit_code"),
        }
        entry = {k: v for k, v in entry.items() if v is not None}
        # ASCII-only JSON: no raw U+2028/U+0085 that line-based readers treat as line breaks.
        line = json.dumps(entry, ensure_ascii=True)
        LOG.info("audit %s", line)
        if not (self.writes_allowed() and self.config.get("agent_audit_log", True)):
            return
        log_file = self.repo_root / AUDIT_LOG_REL
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            if not _is_relative_to(log_file.resolve(), self.repo_root):
                LOG.warning("audit log path leaves the repository (symlink?); not writing it")
                return
            with self._audit_lock, open(log_file, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
        except OSError as exc:
            LOG.warning("could not append to %s: %s", AUDIT_LOG_REL, exc)

    def public_config(self) -> Dict[str, Any]:
        """Runtime config for lqi://toolchain: secrets redacted and paths repo- or ~-relative."""
        cfg = redact_secrets(self.config)
        cfg["repo_root"] = "."
        for key in ("config_path", "agent_remote_token_file"):
            if isinstance(cfg.get(key), str) and cfg[key] and cfg[key] != "***REDACTED***":
                cfg[key] = client_path(cfg[key], self.repo_root)
        return cfg

    def _error_detail(self, exc: BaseException) -> str:
        """Short exception summary for clients, with the absolute repository path elided."""
        text = f"{type(exc).__name__}: {exc}"
        for root in {str(self.repo_root), str(self.repo_root.resolve())}:
            text = text.replace(root, "<repo>")
        return text[:500]

    def _rpc_internal_error(self, rid: Any, exc: BaseException) -> Dict[str, Any]:
        if isinstance(exc, ToolArgumentError):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Invalid params: {exc}"}}
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": f"Internal error: {self._error_detail(exc)}"}}

    # --- Resources ---

    def read_resource(self, uri: str) -> Tuple[bool, str, str]:
        if uri == "lqi://overview":
            _, data = self.tool_overview()
            return True, "application/json", json.dumps(data, indent=2)
        if uri == "lqi://modules":
            _, data = self.tool_list_modules({"limit": 500})
            return True, "application/json", json.dumps(data, indent=2)
        if uri == "lqi://sorrys":
            _, data = self.tool_audit_sorrys_and_axioms({"include_escapes": True})
            return True, "application/json", json.dumps(data, indent=2)
        if uri == "lqi://history":
            return True, "application/json", json.dumps(self.audit_history(HISTORY_RESOURCE_ENTRIES), indent=2)
        if uri == "lqi://toolchain":
            tc = inspect_toolchain_info(self.repo_root)
            tc["mcp_config"] = self.public_config()
            return True, "application/json", json.dumps(tc, indent=2)
        return False, "application/json", json.dumps({"ok": False, "error": "unknown_resource", "uri": uri}, indent=2)

    # --- Prompts ---

    def get_prompt(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Tuple[bool, Dict[str, Any]]:
        a = arguments if isinstance(arguments, dict) else {}
        if name == "explore-quantum-info":
            topic = str(a.get("topic", "MState and VonNeumann entropy") or "MState and VonNeumann entropy")
            return True, {
                "description": f"Explore Lean-QuantumInfo formalization for topic: {topic}",
                "messages": [
                    {
                        "role": "user",
                        "content": {
                            "type": "text",
                            "text": (
                                f"Map the Lean 4 formalization of `{topic}` in Lean-QuantumInfo:\n"
                                "1. Call `lqi_overview` to inspect the toolchain and library structure.\n"
                                f"2. Call `lqi_search_declarations` with query `{topic}` to locate definitions, structures, and theorems.\n"
                                "3. Call `lqi_import_graph` on the most central module to inspect local dependencies and reverse dependents.\n"
                                "4. Call `lqi_read_module` on the key declarations and summarize conventions (HermitianMat, Loewner order, MState, CPTPMap, CFC, entropy) with exact module:line citations."
                            ),
                        },
                    }
                ],
            }
        if name == "discharge-sorry":
            mod = str(a.get("module", "") or "").strip()
            decl = str(a.get("declaration", "") or "").strip()
            if not mod:
                return False, {"error": "missing_required_argument", "argument": "module"}
            target_desc = f"`{decl}` in `{mod}`" if decl else f"a sorry in `{mod}`"
            return True, {
                "description": f"Discharge sorry for {target_desc} without weakening the theorem statement",
                "messages": [
                    {
                        "role": "user",
                        "content": {
                            "type": "text",
                            "text": (
                                f"Discharge {target_desc} in Lean-QuantumInfo (Lean v4.32.2):\n"
                                f"1. Call `lqi_audit_sorrys_and_axioms` filtered to module `{mod}` to find every sorry site.\n"
                                f"2. Call `lqi_read_module` on `{mod}` (or specific declaration `{decl or '<name>'}`) and `lqi_search_declarations` for helper lemmas.\n"
                                "3. Preserve the theorem statement verbatim (typed-sorry-over-weakening: NEVER weaken hypotheses or conclusions). "
                                "Exception: if the statement is false (you have a concrete counterexample), do not try to prove it and do not turn it into an `axiom`; "
                                "stop and report the counterexample so the statement can be corrected in a separate, clearly flagged change.\n"
                                "4. Keep Lean 4.31/4.32 pitfalls in mind (`simpa ... using! h`, explicit `case ... =>` after `convert`, `Strictness` `Option Q(PartialOrder _)` pattern).\n"
                                "5. Preview edits with `lqi_write_module(..., dry_run=true)` first, then apply with `verify_with_lean=true` or follow with `lqi_check_module`."
                            ),
                        },
                    }
                ],
            }
        if name == "epistemic-audit":
            scope = str(a.get("scope", "all") or "all")
            pp_only = scope.lower() in ("physproof", "physproof_closure", "closure")
            return True, {
                "description": f"Run a PhysProof-grade epistemic audit (scope={scope})",
                "messages": [
                    {
                        "role": "user",
                        "content": {
                            "type": "text",
                            "text": (
                                f"Run a rigorous epistemic soundness audit of Lean-QuantumInfo (scope: `{scope}`):\n"
                                "1. Call `lqi_overview` to inspect toolchain, Mathlib pin, and PhysProof 5-module closure summary.\n"
                                f"2. Call `lqi_audit_sorrys_and_axioms(include_escapes=true, physproof_closure_only={str(pp_only).lower()})` as a fast lexical pre-check (it reads source text only).\n"
                                "3. Check every `sorry`, `admit`, `stop`, custom `axiom`, `sorryAx`, `native_decide`, `unsafe` declaration, `implemented_by`, `extern`, `opaque`, `#exit`, and kernel-bypass option, then confirm with Lean: `lqi_check_module(module=..., print_axioms=true)` reports each declaration's axioms, including sorry reached through other modules.\n"
                                "4. Call `lqi_import_graph` on `QuantumInfo.Finite.Entropy.SSA` to confirm whether any custom axiom (e.g. `sandwichedRenyiEntropy_DPI_ax`) enters PhysProof's import closure.\n"
                                "5. Report verified counts with exact file:line citations."
                            ),
                        },
                    }
                ],
            }
        return False, {"error": "unknown_prompt", "name": name}

    # --- MCP JSON-RPC 2.0 Router ---

    def handle_rpc(self, req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(req, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        method = str(req.get("method", "") or "")
        if "id" not in req or method.startswith("notifications/"):
            return None
        rid = req["id"]
        params = req.get("params")
        if not isinstance(params, dict):
            params = {}

        if method == "initialize":
            ver = str(params.get("protocolVersion", "2025-11-25"))
            chosen = ver if ver in SUPPORTED_PROTOCOLS else "2025-11-25"
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": chosen,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                        "prompts": {"listChanged": False},
                    },
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    "instructions": (
                        "Lean-QuantumInfo MCP server (PhysProof Lean v4.32.2 compatibility fork). "
                        "Use lqi_overview, lqi_search_declarations, lqi_read_module, and lqi_audit_sorrys_and_axioms "
                        "before editing Lean modules; never weaken theorem statements."
                    ),
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": rid, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS_SPEC}}

        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": rid, "result": {"resources": RESOURCES_SPEC}}

        if method == "resources/read":
            uri = str(params.get("uri", "") or "")
            try:
                ok, mime, text = self.read_resource(uri)
            except Exception as exc:
                LOG.exception("resources/read %s raised", uri)
                return self._rpc_internal_error(rid, exc)
            if not ok:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Unknown resource: {uri}"}}
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {"contents": [{"uri": uri, "mimeType": mime, "text": text}]},
            }

        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": rid, "result": {"prompts": PROMPTS_SPEC}}

        if method == "prompts/get":
            pname = str(params.get("name", "") or "")
            try:
                ok, result = self.get_prompt(pname, params.get("arguments"))
            except Exception as exc:
                LOG.exception("prompts/get %s raised", pname)
                return self._rpc_internal_error(rid, exc)
            if not ok:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": json.dumps(result)}}
            return {"jsonrpc": "2.0", "id": rid, "result": result}

        if method == "tools/call":
            if not self.is_mcp_enabled():
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": "agent_mcp_disabled"}}
            tname = str(params.get("name", "") or "")
            targs = params.get("arguments") or {}
            if not isinstance(targs, dict):
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid params: arguments must be a JSON object"}}
            ok, payload = self.execute_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                    "structuredContent": payload,
                    "isError": not ok,
                },
            }

        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


# ---------------------------------------------------------------------------
# OpenAPI 3.1 & /.well-known/agent.json Generators
# ---------------------------------------------------------------------------

def build_agent_manifest(host: str, port: int, engine: LQIEngine) -> Dict[str, Any]:
    base = f"http://{host}:{port}"
    return {
        "schema_version": "1.0",
        "name": "Lean-QuantumInfo",
        "description": "AI-native MCP, REST, OpenAPI 3.1, and SSE interface for the Lean-QuantumInfo Lean 4 formalization library (PhysProof v4.32.2 compatibility fork).",
        "version": SERVER_VERSION,
        "license": "MIT",
        "mcp_enabled": engine.is_mcp_enabled(),
        "writes_enabled": engine.writes_allowed(),
        "exec_enabled": engine.exec_allowed(),
        "transports": {
            "streamable_http_mcp": f"{base}/mcp",
            "stdio_mcp": "python3 mcp/lean_quantum_info_mcp.py",
            "rest_api": f"{base}/api/v1",
            "sse_events": f"{base}/api/v1/events",
            "openapi": f"{base}/openapi.json",
        },
        "mcp_protocols": sorted(SUPPORTED_PROTOCOLS),
        "tools": [t["name"] for t in TOOLS_SPEC],
        "resources": [r["uri"] for r in RESOURCES_SPEC],
        "prompts": [p["name"] for p in PROMPTS_SPEC],
        "security": {
            "loopback_only_default": True,
            "browser_origin_blocked": True,
            "bearer_token_required": True,
            "bearer_token_configured": bool(engine.config.get("agent_remote_token")),
            "repo_path_sandbox": True,
            "protected_files": sorted(PROTECTED_WRITE_FILES),
        },
    }


def build_openapi_spec(host: str, port: int) -> Dict[str, Any]:
    base = f"http://{host}:{port}"
    tool_schemas = {t["name"]: t["inputSchema"] for t in TOOLS_SPEC}
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Lean-QuantumInfo Local Agent & MCP API",
            "version": SERVER_VERSION,
            "description": "Local zero-dependency REST, SSE, and Streamable HTTP MCP API for exploring, auditing, editing, and type-checking Lean-QuantumInfo.",
            "license": {"name": "MIT"},
        },
        "servers": [{"url": base}],
        "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
        "security": [{"bearerAuth": []}],
        "paths": {
            "/mcp": {
                "post": {
                    "summary": "Streamable HTTP MCP JSON-RPC 2.0 endpoint",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "JSON-RPC 2.0 response"}, "202": {"description": "Notification accepted"}},
                }
            },
            "/.well-known/agent.json": {
                "get": {"summary": "Agent discovery manifest", "responses": {"200": {"description": "Manifest JSON"}}}
            },
            "/openapi.json": {
                "get": {"summary": "OpenAPI 3.1 specification", "responses": {"200": {"description": "OpenAPI JSON"}}}
            },
            "/api/v1/status": {
                "get": {"summary": "Repository overview and MCP server status", "responses": {"200": {"description": "Status JSON"}}}
            },
            "/api/v1/identity": {
                "get": {
                    "summary": "Token-bound identity challenge (no bearer token required): returns the server's socket address and HMAC-SHA256(token, 'lqi-identity-v2:' + nonce + '|' + address)",
                    "security": [],
                    "parameters": [{"name": "nonce", "in": "query", "required": True, "schema": {"type": "string", "pattern": "^[A-Za-z0-9_-]{16,128}$"}}],
                    "responses": {"200": {"description": "Identity proof JSON"}, "400": {"description": "Invalid nonce"}},
                }
            },
            "/api/v1/overview": {
                "get": {"summary": "Repository overview", "responses": {"200": {"description": "Overview JSON"}}}
            },
            "/api/v1/modules": {
                "get": {
                    "summary": "List Lean modules",
                    "parameters": [
                        {"name": "library", "in": "query", "schema": {"type": "string"}},
                        {"name": "prefix", "in": "query", "schema": {"type": "string"}},
                        {"name": "only_with_sorrys", "in": "query", "schema": {"type": "boolean"}},
                        {"name": "sort_by", "in": "query", "schema": {"type": "string"}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Module list JSON"}},
                }
            },
            "/api/v1/declarations": {
                "get": {
                    "summary": "Search Lean declarations",
                    "parameters": [
                        {"name": "query", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "kind", "in": "query", "schema": {"type": "string"}},
                        {"name": "namespace", "in": "query", "schema": {"type": "string"}},
                        {"name": "module", "in": "query", "schema": {"type": "string"}},
                        {"name": "regex", "in": "query", "schema": {"type": "boolean"}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Matching declarations JSON"}},
                }
            },
            "/api/v1/module": {
                "get": {
                    "summary": "Read a Lean module or declaration body",
                    "parameters": [
                        {"name": "module", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "start_line", "in": "query", "schema": {"type": "integer"}},
                        {"name": "end_line", "in": "query", "schema": {"type": "integer"}},
                        {"name": "declaration", "in": "query", "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Module source slice JSON"}},
                }
            },
            "/api/v1/audit": {
                "get": {
                    "summary": "Comment-aware lexical scan of sorrys, axioms, and kernel escapes (pre-check, not Lean-backed)",
                    "parameters": [
                        {"name": "module", "in": "query", "schema": {"type": "string"}},
                        {"name": "include_escapes", "in": "query", "schema": {"type": "boolean"}},
                        {"name": "physproof_closure_only", "in": "query", "schema": {"type": "boolean"}},
                    ],
                    "responses": {"200": {"description": "Audit JSON"}},
                }
            },
            "/api/v1/graph": {
                "get": {
                    "summary": "Compute module import graph",
                    "parameters": [
                        {"name": "module", "in": "query", "schema": {"type": "string"}},
                        {"name": "include_external", "in": "query", "schema": {"type": "boolean"}},
                        {"name": "format", "in": "query", "schema": {"type": "string", "enum": ["json", "mermaid"]}},
                    ],
                    "responses": {"200": {"description": "Import graph JSON"}},
                }
            },
            "/api/v1/toolchain": {
                "get": {"summary": "Toolchain, Mathlib pin, and redacted MCP config", "responses": {"200": {"description": "Toolchain JSON"}}}
            },
            "/api/v1/history": {
                "get": {"summary": "Recent agent writes, restores and builds from the audit log (lqi://history)", "responses": {"200": {"description": "Audit history JSON"}}}
            },
            "/api/v1/events": {
                "get": {"summary": "Live Server-Sent Events (SSE) stream", "responses": {"200": {"description": "text/event-stream"}}}
            },
            "/api/v1/check": {
                "post": {
                    "summary": "Run lake env lean on a module",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": tool_schemas["lqi_check_module"]}}},
                    "responses": {"200": {"description": "Lean check result"}},
                }
            },
            "/api/v1/write": {
                "post": {
                    "summary": "Safely create or edit a Lean module inside repo sandbox",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": tool_schemas["lqi_write_module"]}}},
                    "responses": {"200": {"description": "Write result with diff preview"}},
                }
            },
            "/api/v1/stub": {
                "post": {
                    "summary": "Append a typed theorem/lemma sorry stub",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": tool_schemas["lqi_append_theorem_stub"]}}},
                    "responses": {"200": {"description": "Stub append result"}},
                }
            },
            "/api/v1/build": {
                "post": {
                    "summary": "Trigger lake build target",
                    "requestBody": {"required": False, "content": {"application/json": {"schema": tool_schemas["lqi_run_build"]}}},
                    "responses": {"200": {"description": "Build output & diagnostics"}},
                }
            },
            "/api/v1/tool/{tool_name}": {
                "post": {
                    "summary": "Invoke any Lean-QuantumInfo MCP tool over REST",
                    "parameters": [{"name": "tool_name", "in": "path", "required": True, "schema": {"type": "string"}}],
                    "requestBody": {"required": False, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "Structured tool result"}},
                }
            },
        },
    }


# ---------------------------------------------------------------------------
# Streamable HTTP MCP + REST + SSE Server
# ---------------------------------------------------------------------------

class LQIHTTPServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets another process bind the same port and steal
    # connections (and bearer tokens); use SO_EXCLUSIVEADDRUSE there instead.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined]
        super().server_bind()

    def __init__(
        self,
        server_address: Tuple[str, int],
        engine: LQIEngine,
        *,
        sse_keepalive_seconds: float = 15.0,
    ) -> None:
        self.engine = engine
        self.sse_keepalive_seconds = sse_keepalive_seconds
        self.shutdown_event = threading.Event()
        super().__init__(server_address, LQIRequestHandler)

    def server_close(self) -> None:
        self.shutdown_event.set()
        super().server_close()


class LQIRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = HTTP_SOCKET_TIMEOUT_SECONDS

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Request lines only (method, path, status); headers such as Authorization are never logged.
        # Escape control characters like the stdlib does, so a request line cannot inject
        # terminal escapes or fake log lines into stderr.
        message = format % args
        table = getattr(self, "_control_char_table", None)
        if table is not None:
            message = message.translate(table)
        LOG.info("%s %s", self.address_string(), message)

    @property
    def lqi_server(self) -> LQIHTTPServer:
        return self.server  # type: ignore[return-value]

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: Optional[Dict[str, str]] = None,
        *,
        close_conn: bool = False,
    ) -> None:
        body = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        if close_conn or status in (400, 401, 403, 413, 503):
            self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.close_connection:
            self.send_header("Connection", "close")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()

    def _check_security(self, allow_when_disabled: bool = False, require_token: bool = True) -> bool:
        # 0. DNS-rebinding defence: the Host header must name this server. Browsers omit
        #    Origin on same-origin GETs, so the Origin check alone does not cover rebinding.
        engine = self.lqi_server.engine
        if not host_header_allowed(
            self.headers.get("Host"),
            int(self.lqi_server.server_address[1]),
            str(self.lqi_server.server_address[0]),
            engine.config.get("agent_allowed_hosts") or [],
        ):
            self._send_json(
                403,
                {"ok": False, "error": "invalid_host", "hint": "Host must be 127.0.0.1/localhost:<port>, or listed in agent_allowed_hosts / LQI_MCP_ALLOWED_HOSTS."},
            )
            return False

        # 1. Block browser CSRF via Origin header
        if self.headers.get("Origin"):
            self._send_json(403, {"ok": False, "error": "browser_origin_forbidden"})
            return False

        # 2. Bearer token is mandatory on every request, loopback included: any local
        #    user, container or reverse proxy can reach 127.0.0.1, and write + check
        #    amounts to running arbitrary code as the server user.
        token = str(engine.config.get("agent_remote_token", "") or "").strip()
        if not token:
            # Fail closed: serve_http always provisions a token, so this is a misconfiguration.
            self._send_json(503, {"ok": False, "error": "auth_not_configured"})
            return False
        if not require_token:
            return True
        auth = str(self.headers.get("Authorization", "") or "")
        if not auth.startswith("Bearer "):
            self._send_json(
                401,
                {"ok": False, "error": "unauthorized", "hint": "Provide Authorization: Bearer <token> (LQI_MCP_TOKEN or the server's token file)."},
                {"WWW-Authenticate": 'Bearer realm="lean-quantum-info"'},
            )
            return False
        supplied = auth[len("Bearer ") :].strip()
        if not hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8")):
            self._send_json(401, {"ok": False, "error": "unauthorized"}, {"WWW-Authenticate": 'Bearer realm="lean-quantum-info"'})
            return False

        # 3. Master kill switch
        if not allow_when_disabled and not engine.is_mcp_enabled():
            self._send_json(503, {"ok": False, "error": "agent_mcp_disabled"})
            return False

        return True

    def _read_json_body(self) -> Tuple[Optional[Any], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return None, "invalid_content_length"
        if length < 0 or length > MAX_BODY_BYTES:
            return None, "payload_too_large"
        if length == 0:
            return {}, None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8")), None
        except Exception as exc:
            return None, f"invalid_json: {exc}"

    def _query_params(self) -> Tuple[str, Dict[str, str]]:
        parsed = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        flat = {k: v[-1] for k, v in qs.items() if v}
        return parsed.path, flat

    def _handle_sse(self, max_events: Optional[int] = None) -> None:
        engine = self.lqi_server.engine
        q = engine.events.subscribe(limit=MAX_SSE_SUBSCRIBERS)
        if q is None:
            self._send_json(503, {"ok": False, "error": "too_many_sse_streams", "limit": MAX_SSE_SUBSCRIBERS}, {"Retry-After": "5"})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()

        sent = 0
        try:
            init_payload = {
                "server": SERVER_NAME,
                "version": SERVER_VERSION,
                "timestamp": _utc_now_iso(),
                "writes_enabled": engine.writes_allowed(),
                "exec_enabled": engine.exec_allowed(),
            }
            chunk = f"event: connected\ndata: {json.dumps(init_payload)}\n\n".encode("utf-8")
            self.wfile.write(chunk)
            self.wfile.flush()
            sent += 1
            if max_events is not None and sent >= max_events:
                return

            while not self.lqi_server.shutdown_event.is_set():
                try:
                    item = q.get(timeout=self.lqi_server.sse_keepalive_seconds)
                    frame = f"event: {item['event']}\ndata: {json.dumps(item)}\n\n".encode("utf-8")
                    self.wfile.write(frame)
                    self.wfile.flush()
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        return
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            engine.events.unsubscribe(q)

    def _run_guarded(self, handler: Any) -> None:
        """Run a request handler; an unexpected exception becomes a JSON 4xx/5xx, not a dropped connection."""
        # Calls audited during this request record the peer address (one thread per connection).
        _REQUEST_CONTEXT.client = f"http {sockaddr_label(self.client_address)}"
        try:
            handler()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:
            engine = self.lqi_server.engine
            if isinstance(exc, ToolArgumentError):
                status, payload = 400, {"ok": False, "error": "invalid_argument", "argument": exc.argument, "detail": exc.detail}
            else:
                LOG.exception("unhandled error in %s %s", self.command, urllib.parse.urlsplit(self.path).path)
                status, payload = 500, {"ok": False, "error": "internal_error", "detail": engine._error_detail(exc)}
            try:
                self._send_json(status, payload, close_conn=True)
            except OSError:
                self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802
        self._run_guarded(self._do_get)

    def do_POST(self) -> None:  # noqa: N802
        self._run_guarded(self._do_post)

    def do_DELETE(self) -> None:  # noqa: N802
        self._run_guarded(self._do_delete)

    def _do_get(self) -> None:
        path, qs = self._query_params()
        engine = self.lqi_server.engine
        host, port = self.lqi_server.server_address[0], self.lqi_server.server_address[1]

        if path == "/.well-known/agent.json":
            if not self._check_security(allow_when_disabled=True):
                return
            self._send_json(200, build_agent_manifest(host, port, engine))
            return

        if path == "/api/v1/identity":
            # Token-bound identity challenge: lets a client (the stdio proxy) confirm it is
            # talking to the real server BEFORE it sends the bearer token. Reveals nothing
            # but HMAC(token, client nonce + this connection's server address); Host and Origin checks still apply.
            if not self._check_security(allow_when_disabled=True, require_token=False):
                return
            nonce = qs.get("nonce", "")
            if not IDENTITY_NONCE_RX.match(nonce):
                self._send_json(400, {"ok": False, "error": "invalid_nonce", "hint": "nonce must be 16-128 URL-safe characters"})
                return
            token = str(engine.config.get("agent_remote_token", "") or "")
            try:
                local_addr = sockaddr_label(self.connection.getsockname())
            except OSError:
                local_addr = ""
            self._send_json(
                200,
                {"ok": True, "server": SERVER_NAME, "address": local_addr, "proof": identity_proof(token, nonce, local_addr)},
            )
            return

        if not self._check_security():
            return

        if path == "/openapi.json":
            self._send_json(200, build_openapi_spec(host, port))
            return

        if path == "/mcp":
            accept = str(self.headers.get("Accept", "") or "")
            if "text/event-stream" in accept:
                self._handle_sse()
                return
            self._send_json(
                200,
                {
                    "ok": True,
                    "transport": "streamable-http-mcp",
                    "endpoint": "/mcp",
                    "methods": ["POST"],
                    "protocols": sorted(SUPPORTED_PROTOCOLS),
                },
            )
            return

        if path == "/api/v1/events":
            max_ev = int(qs["once"]) if qs.get("once", "").isdigit() else None
            self._handle_sse(max_events=max_ev)
            return

        if path in ("/api/v1/status", "/api/v1/overview"):
            _, data = engine.tool_overview()
            if path == "/api/v1/status":
                data["server"] = {
                    "name": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "mode": "streamable_http",
                    "sse_subscribers": engine.events.subscriber_count(),
                }
            self._send_json(200, data)
            return

        if path == "/api/v1/modules":
            args: Dict[str, Any] = {
                "library": qs.get("library", "all"),
                "prefix": qs.get("prefix", ""),
                "only_with_sorrys": _parse_bool(qs.get("only_with_sorrys"), False),
                "sort_by": qs.get("sort_by", "module"),
            }
            if qs.get("limit", "").isdigit():
                args["limit"] = int(qs["limit"])
            ok, data = engine.tool_list_modules(args)
            self._send_json(200 if ok else 400, data)
            return

        if path == "/api/v1/declarations":
            args = {
                "query": qs.get("query", ""),
                "kind": qs.get("kind", "all"),
                "namespace": qs.get("namespace", ""),
                "module": qs.get("module", ""),
                "regex": _parse_bool(qs.get("regex"), False),
                "case_sensitive": _parse_bool(qs.get("case_sensitive"), False),
                "only_with_sorrys": _parse_bool(qs.get("only_with_sorrys"), False),
            }
            if qs.get("limit", "").isdigit():
                args["limit"] = int(qs["limit"])
            ok, data = engine.tool_search_declarations(args)
            self._send_json(200 if ok else 400, data)
            return

        if path == "/api/v1/module":
            args = {
                "module": qs.get("module", ""),
                "declaration": qs.get("declaration", ""),
                "include_line_numbers": _parse_bool(qs.get("include_line_numbers"), True),
            }
            if qs.get("start_line", "").isdigit():
                args["start_line"] = int(qs["start_line"])
            if qs.get("end_line", "").isdigit():
                args["end_line"] = int(qs["end_line"])
            if qs.get("max_lines", "").isdigit():
                args["max_lines"] = int(qs["max_lines"])
            ok, data = engine.tool_read_module(args)
            self._send_json(200 if ok else 404, data)
            return

        if path == "/api/v1/audit":
            args = {
                "module": qs.get("module", ""),
                "include_escapes": _parse_bool(qs.get("include_escapes"), True),
                "physproof_closure_only": _parse_bool(qs.get("physproof_closure_only"), False),
            }
            ok, data = engine.tool_audit_sorrys_and_axioms(args)
            self._send_json(200 if ok else 400, data)
            return

        if path == "/api/v1/graph":
            args = {
                "module": qs.get("module", ""),
                "include_external": _parse_bool(qs.get("include_external"), False),
                "format": qs.get("format", "json"),
            }
            ok, data = engine.tool_import_graph(args)
            self._send_json(200 if ok else 404, data)
            return

        if path == "/api/v1/toolchain":
            _, _, txt = engine.read_resource("lqi://toolchain")
            self._send_json(200, json.loads(txt))
            return

        if path == "/api/v1/history":
            self._send_json(200, engine.audit_history(HISTORY_RESOURCE_ENTRIES))
            return

        self._send_json(404, {"ok": False, "error": "not_found", "path": path})

    def _do_delete(self) -> None:
        path, _ = self._query_params()
        if not self._check_security():
            return
        if path == "/mcp":
            self._send_empty(204)
            return
        self._send_json(404, {"ok": False, "error": "not_found", "path": path})

    def _do_post(self) -> None:
        path, _ = self._query_params()
        if not self._check_security():
            return

        body, err = self._read_json_body()
        if err is not None:
            status = 413 if err == "payload_too_large" else 400
            self._send_json(status, {"ok": False, "error": err})
            return

        engine = self.lqi_server.engine

        if path == "/mcp":
            if isinstance(body, list):
                responses = [r for r in (engine.handle_rpc(item) for item in body) if r is not None]
                if not responses:
                    self._send_empty(202)
                    return
                self._send_json(200, responses, {"MCP-Protocol-Version": "2025-11-25"})
                return
            resp = engine.handle_rpc(body)
            if resp is None:
                self._send_empty(202)
                return
            proto_hdr = "2025-11-25"
            if isinstance(resp.get("result"), dict) and isinstance(resp["result"].get("protocolVersion"), str):
                proto_hdr = resp["result"]["protocolVersion"]
            self._send_json(200, resp, {"MCP-Protocol-Version": proto_hdr})
            return

        if not isinstance(body, dict):
            self._send_json(400, {"ok": False, "error": "json_object_required"})
            return

        rest_tool_map = {
            "/api/v1/check": "lqi_check_module",
            "/api/v1/write": "lqi_write_module",
            "/api/v1/stub": "lqi_append_theorem_stub",
            "/api/v1/build": "lqi_run_build",
        }
        if path in rest_tool_map:
            ok, payload = engine.execute_tool(rest_tool_map[path], body)
            self._send_json(200 if ok else 400, payload)
            return

        if path.startswith("/api/v1/tool/"):
            tname = path[len("/api/v1/tool/") :].strip("/")
            ok, payload = engine.execute_tool(tname, body)
            code = 200 if ok else (404 if payload.get("error") == "unknown_tool" else 400)
            self._send_json(code, payload)
            return

        self._send_json(404, {"ok": False, "error": "not_found", "path": path})


# ---------------------------------------------------------------------------
# Stdio Transport (with optional Streamable HTTP proxy)
# ---------------------------------------------------------------------------

PROXY_ERROR_CODE = -32001
DEFAULT_PROXY_TIMEOUT_SECONDS = 1860.0  # above the 1800 s maximum lake timeout
_PROXY_VERIFIED: Set[Tuple[str, str]] = set()


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: urllib would re-send the Authorization header to the new URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def validate_proxy_url(base_url: str) -> Optional[str]:
    """Return an error message if LQI_MCP_URL is unsafe to send a bearer token to."""
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme not in ("http", "https"):
        return f"LQI_MCP_URL must be an http:// or https:// URL (got scheme '{parsed.scheme}')."
    if not parsed.hostname:
        return "LQI_MCP_URL has no host."
    if parsed.scheme == "http" and not is_loopback_host(parsed.hostname):
        return "LQI_MCP_URL must use https:// for a non-loopback host; the bearer token would otherwise travel in clear text."
    return None


def _proxy_opener(base_url: str) -> urllib.request.OpenerDirector:
    handlers: List[Any] = [_NoRedirectHandler()]
    host = urllib.parse.urlsplit(base_url).hostname
    if is_loopback_host(host):
        # Never route loopback traffic (and the token) through an HTTP(S)_PROXY from the environment.
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def verify_proxy_server_identity(base_url: str, token: str, opener: urllib.request.OpenerDirector, timeout: float = 10.0) -> Optional[str]:
    """Challenge an https:// server to prove it holds the token before the token is sent to it.

    TLS already authenticates the host, so the server-reported socket address is accepted
    here (behind a TLS proxy it is the backend's). Plain-http loopback URLs use
    :func:`_proxy_loopback_http` instead, which binds the proof to the connection.
    Returns an error message, or None when verified (cached per URL+token).
    """
    key = (base_url, hashlib.sha256(token.encode("utf-8")).hexdigest())
    if key in _PROXY_VERIFIED:
        return None
    nonce = secrets.token_urlsafe(24)
    req = urllib.request.Request(
        f"{base_url}/api/v1/identity?nonce={nonce}", headers={"Accept": "application/json"}, method="GET"
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return f"Could not verify the HTTP MCP server's identity at {base_url}: {exc}"
    proof = str(data.get("proof", "")) if isinstance(data, dict) else ""
    address = str(data.get("address", "")) if isinstance(data, dict) else ""
    if not hmac.compare_digest(proof.encode("utf-8"), identity_proof(token, nonce, address).encode("utf-8")):
        return (
            f"The server at {base_url} failed the identity check (it does not hold the configured token). "
            "Refusing to send the token; check LQI_MCP_URL and LQI_MCP_TOKEN."
        )
    _PROXY_VERIFIED.add(key)
    return None


def _proxy_loopback_http(base_url: str, token: str, payload: bytes, timeout: float) -> Tuple[Optional[str], int, str]:
    """Identity check and request over ONE plain-http loopback connection.

    The proof must cover the peer address this client actually connected to, and the
    token is then sent on that same TCP connection (no reconnect). A squatter on another
    loopback address, or a relay in front of the real server, therefore cannot pass the
    check and never sees the token. Returns ``(error, status, body)``.
    """
    parsed = urllib.parse.urlsplit(base_url)
    prefix = parsed.path.rstrip("/")
    conn = http.client.HTTPConnection(parsed.hostname or "", parsed.port or 80, timeout=10.0)
    try:
        conn.connect()
        conn.auto_open = 0  # never silently reconnect (maybe to another address) before sending the token
        sock = conn.sock
        peer = sockaddr_label(sock.getpeername())
        nonce = secrets.token_urlsafe(24)
        conn.request("GET", f"{prefix}/api/v1/identity?nonce={nonce}", headers={"Accept": "application/json"})
        resp = conn.getresponse()
        raw = resp.read()
        data: Any = None
        if resp.status == 200:
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                data = None
        proof = str(data.get("proof", "")) if isinstance(data, dict) else ""
        if not peer or not hmac.compare_digest(proof.encode("utf-8"), identity_proof(token, nonce, peer).encode("utf-8")):
            return (
                f"The server at {base_url} ({peer or 'unknown address'}) failed the identity check: it does not hold "
                "the configured token, or it is not the MCP server itself (loopback URLs must point straight at the "
                "server, not at a relay). Refusing to send the token; check LQI_MCP_URL and LQI_MCP_TOKEN.",
                0,
                "",
            )
        if conn.sock is not sock:
            return "The HTTP MCP server closed the connection after the identity check; refusing to reconnect.", 0, ""
        sock.settimeout(timeout)
        conn.request(
            "POST",
            f"{prefix}/mcp",
            body=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json", "Authorization": f"Bearer {token}"},
        )
        resp2 = conn.getresponse()
        return None, resp2.status, resp2.read().decode("utf-8", errors="replace")
    finally:
        conn.close()


def _jsonrpc_error_line(raw_line: str, message: str, data: Optional[Dict[str, Any]] = None) -> str:
    """JSON-RPC error for the request in raw_line; "" for notifications (they get no reply)."""
    req_id: Any = None
    try:
        parsed = json.loads(raw_line)
    except Exception:
        parsed = None
    if isinstance(parsed, dict):
        if "id" not in parsed:
            return ""
        req_id = parsed.get("id")
    err: Dict[str, Any] = {"code": PROXY_ERROR_CODE, "message": message}
    if data:
        err["data"] = data
    return json.dumps({"jsonrpc": "2.0", "id": req_id, "error": err})


def proxy_to_http_mcp(
    raw_line: str,
    base_url: Optional[str] = None,
    token: Optional[str] = None,
) -> Optional[Tuple[int, str]]:
    """Forward one stdio JSON-RPC line to the HTTP server named by LQI_MCP_URL.

    Returns None only when no proxy URL is configured. Every failure is reported to
    the client as a JSON-RPC error: the request is never silently re-run locally.
    """
    base_url = (base_url if base_url is not None else os.environ.get("LQI_MCP_URL", "")).strip().rstrip("/")
    if not base_url:
        return None

    def fail(message: str, data: Optional[Dict[str, Any]] = None) -> Tuple[int, str]:
        sys.stderr.write(f"[{SERVER_NAME}] proxy error: {message}\n")
        sys.stderr.flush()
        return 502, _jsonrpc_error_line(raw_line, message, data)

    url_err = validate_proxy_url(base_url)
    if url_err:
        return fail(url_err)
    token = (token if token is not None else resolve_client_token()).strip()
    if not token:
        return fail("No bearer token for LQI_MCP_URL: set LQI_MCP_TOKEN or LQI_MCP_TOKEN_FILE.")

    try:
        timeout = float(os.environ.get("LQI_MCP_PROXY_TIMEOUT", "") or DEFAULT_PROXY_TIMEOUT_SECONDS)
    except ValueError:
        timeout = DEFAULT_PROXY_TIMEOUT_SECONDS

    if urllib.parse.urlsplit(base_url).scheme == "http":
        # validate_proxy_url only admits plain http for loopback hosts.
        try:
            lb_err, lb_status, lb_body = _proxy_loopback_http(base_url, token, raw_line.encode("utf-8"), timeout)
        except Exception as exc:
            return fail(f"HTTP MCP server request failed: {exc}")
        if lb_err:
            return fail(lb_err)
        if not 200 <= lb_status < 300:
            return fail(f"HTTP MCP server returned status {lb_status}", {"status": lb_status, "body": lb_body[:500]})
        return lb_status, lb_body

    opener = _proxy_opener(base_url)
    id_err = verify_proxy_server_identity(base_url, token, opener)
    if id_err:
        return fail(id_err)

    req = urllib.request.Request(
        f"{base_url}/mcp",
        data=raw_line.encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return fail(f"HTTP MCP server returned status {exc.code}", {"status": exc.code, "body": body[:500]})
    except Exception as exc:
        return fail(f"HTTP MCP server request failed: {exc}")


def locally_blocked_tool_call(engine: LQIEngine, line: str) -> bool:
    """Whether a stdio message calls a tool this process's own settings disable.

    Such calls are answered locally (writes_disabled / exec_disabled) instead of being
    proxied to LQI_MCP_URL, so --read-only also holds when the HTTP server allows more.
    """
    blocked: Set[str] = set()
    if not engine.writes_allowed():
        blocked |= set(WRITE_TOOLS)
    if not engine.exec_allowed():
        blocked |= {"lqi_check_module", "lqi_run_build"}
    if not blocked:
        return False
    try:
        msg = json.loads(line)
    except ValueError:
        return False
    for m in msg if isinstance(msg, list) else [msg]:
        if isinstance(m, dict) and m.get("method") == "tools/call":
            params = m.get("params")
            if isinstance(params, dict) and str(params.get("name", "")) in blocked:
                return True
    return False


def serve_stdio(engine: LQIEngine) -> int:
    _REQUEST_CONTEXT.client = "stdio"
    for raw, decode_err in iter_stdin_messages():
        if decode_err is not None:
            err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": decode_err}}
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue
        line = raw.strip()
        if not line:
            continue

        # The resolved runtime token (env > config file > token file) also covers a
        # token or token file named only in config.json; empty falls back to the env/default file.
        try:
            blocked = locally_blocked_tool_call(engine, line)
        except Exception:
            # e.g. RecursionError on deeply nested JSON: answer locally (the parse below
            # reports it) instead of letting the exception end the stdio server.
            blocked = True
        proxied = (
            None
            if blocked
            else proxy_to_http_mcp(line, token=str(engine.config.get("agent_remote_token", "") or "") or None)
        )
        if proxied is not None:
            status, body = proxied
            if status == 202 or not body.strip():
                continue
            try:
                # The HTTP server pretty-prints JSON; stdio framing is one message per line.
                body = json.dumps(json.loads(body))
            except ValueError:
                pass
            sys.stdout.write(body.strip() + "\n")
            sys.stdout.flush()
            continue

        try:
            req = json.loads(line)
        except Exception as exc:
            err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue

        try:
            resp = engine.handle_rpc(req)
        except Exception as exc:
            # Keep serving: a crash here would cost the client every tool for the session.
            LOG.exception("stdio request raised")
            rid = req.get("id") if isinstance(req, dict) else None
            resp = engine._rpc_internal_error(rid, exc)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


def serve_http(engine: LQIEngine, host: str, port: int) -> int:
    token_source, token_file = ensure_http_token(engine.config)
    server = LQIHTTPServer((host, port), engine)
    actual_host, actual_port = server.server_address[0], server.server_address[1]
    sys.stderr.write(
        f"[{SERVER_NAME} v{SERVER_VERSION}] Listening on http://{actual_host}:{actual_port} "
        f"(MCP: /mcp, REST: /api/v1/*, OpenAPI: /openapi.json, SSE: /api/v1/events, repo: {engine.repo_root})\n"
    )
    if token_source == "generated":
        sys.stderr.write(
            f"[{SERVER_NAME}] Generated a bearer token and saved it to {token_file} (owner-only). "
            "Every request must send 'Authorization: Bearer <token>'.\n"
        )
    else:
        sys.stderr.write(f"[{SERVER_NAME}] Bearer token authentication enabled (token from configuration).\n")
    sys.stderr.write(
        f"[{SERVER_NAME}] Writes are {'ENABLED' if engine.writes_allowed() else 'disabled'}"
        + ("" if engine.writes_allowed() else " (enable with --allow-writes or LQI_ALLOW_WRITES=1)")
        + "; Lean/Lake execution is "
        + ("ENABLED" if engine.exec_allowed() else "disabled")
        + ".\n"
    )
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0


# ---------------------------------------------------------------------------
# Client Configuration Snippets
# ---------------------------------------------------------------------------

def stdio_launch_command(
    script_path: str,
    executable: Optional[str] = None,
    platform: Optional[str] = None,
) -> Tuple[str, List[str]]:
    """``(command, args)`` that starts this server over stdio on the current machine.

    Uses the absolute path of the running interpreter: ``python3`` usually does not
    exist on Windows (or opens the Microsoft Store stub). Falls back to the ``py -3``
    launcher on Windows and ``python3`` elsewhere when the path is unknown.
    """
    exe = sys.executable if executable is None else executable
    platform = platform if platform is not None else sys.platform
    if exe:
        return exe, [script_path]
    if platform.startswith("win"):
        return "py", ["-3", script_path]
    return "python3", [script_path]


def print_client_config(client: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    script_path = str(Path(__file__).resolve())
    url = f"http://{host}:{port}/mcp"
    # The HTTP server requires a bearer token. The token itself is never printed here:
    # replace the placeholder with the contents of the token file (or LQI_MCP_TOKEN).
    token_hint = display_path(default_token_path())
    auth_placeholder = f"Bearer <contents of {token_hint} or LQI_MCP_TOKEN>"
    c = client.lower()
    if c == "vscode":
        out: Dict[str, Any] = {
            "inputs": [
                {
                    "type": "promptString",
                    "id": "lqi-mcp-token",
                    "description": f"lean-quantum-info HTTP bearer token (see {token_hint})",
                    "password": True,
                }
            ],
            "servers": {
                "lean-quantum-info": {
                    "type": "http",
                    "url": url,
                    "headers": {"Authorization": "Bearer ${input:lqi-mcp-token}"},
                }
            },
        }
    elif c in ("stdio", "claude"):
        command, cmd_args = stdio_launch_command(script_path)
        out = {
            "mcpServers": {
                "lean-quantum-info": {
                    "command": command,
                    "args": cmd_args,
                }
            }
        }
    else:
        # http, cursor, antigravity, codex
        out = {"mcpServers": {"lean-quantum-info": {"url": url, "headers": {"Authorization": auth_placeholder}}}}
    print(json.dumps(out, indent=2))


# ---------------------------------------------------------------------------
# Isolated Self-Test (Zero Mutation to Real Repository or User Config)
# ---------------------------------------------------------------------------

def _http_call(
    port: int,
    method: str,
    path: str,
    body: Optional[Any] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[int, Dict[str, str], str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
    hdrs = dict(headers or {})
    raw_body: Optional[bytes] = None
    if body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    try:
        conn.request(method, path, body=raw_body, headers=hdrs)
        resp = conn.getresponse()
        text = resp.read().decode("utf-8", errors="replace")
        resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_hdrs, text
    finally:
        conn.close()


def run_self_test(repo_root: Path) -> int:
    failures: List[str] = []

    def check(label: str, cond: bool, detail: str = "") -> None:
        if cond:
            print(f"[PASS] {label}")
        else:
            print(f"[FAIL] {label}" + (f" :: {detail}" if detail else ""))
            failures.append(label)

    # 1. Read-only MCP protocol + all 7 read tools + 4 resources + 3 prompts against real repo
    with tempfile.TemporaryDirectory(prefix="lqi_selftest_cfg_") as tmp_cfg_dir:
        iso_cfg_path = Path(tmp_cfg_dir) / "config.json"
        ro_cfg = load_runtime_config(
            config_path=iso_cfg_path,
            overrides={
                "repo_root": str(repo_root),
                "agent_mcp_enabled": True,
                "agent_allow_writes": False,
                "agent_remote_token": "",
            },
        )
        ro_engine = LQIEngine(ro_cfg)

        # Protocol version negotiation
        for pv in ("2024-11-05", "2025-11-25", "2026-01-26"):
            init_r = ro_engine.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": pv}})
            check(f"initialize ({pv})", bool(init_r and init_r["result"]["protocolVersion"] == pv))

        notif_r = ro_engine.handle_rpc({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        check("notifications/initialized returns None", notif_r is None)

        ping_r = ro_engine.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}})
        check("ping", bool(ping_r and ping_r.get("result") == {}))

        tools_r = ro_engine.handle_rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}})
        tools_list = (tools_r or {}).get("result", {}).get("tools", [])
        check("tools/list has 12 tools with annotations", len(tools_list) == 12 and all("annotations" in t for t in tools_list))
        ann = {t["name"]: t.get("annotations", {}) for t in tools_list}
        check(
            "tool annotations state side effects (check/build run code, write is destructive)",
            ann.get("lqi_check_module", {}).get("readOnlyHint") is False
            and ann.get("lqi_check_module", {}).get("openWorldHint") is True
            and ann.get("lqi_run_build", {}).get("openWorldHint") is True
            and ann.get("lqi_write_module", {}).get("destructiveHint") is True
            and ann.get("lqi_write_module", {}).get("idempotentHint") is False
            and ann.get("lqi_restore_backup", {}).get("destructiveHint") is True
            and ann.get("lqi_list_backups", {}).get("readOnlyHint") is True
            and all(ann.get(n, {}).get("readOnlyHint") is False for n in WRITE_TOOLS),
            str({n: ann.get(n) for n in ("lqi_check_module", "lqi_write_module", "lqi_run_build")}),
        )

        res_r = ro_engine.handle_rpc({"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}})
        res_list = (res_r or {}).get("result", {}).get("resources", [])
        check("resources/list has 5 resources", len(res_list) == 5)
        for rspec in res_list:
            rr = ro_engine.handle_rpc({"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": rspec["uri"]}})
            check(f"resources/read {rspec['uri']}", bool(rr and "result" in rr and rr["result"]["contents"]))

        prompts_r = ro_engine.handle_rpc({"jsonrpc": "2.0", "id": 6, "method": "prompts/list", "params": {}})
        p_list = (prompts_r or {}).get("result", {}).get("prompts", [])
        check("prompts/list has 3 prompts", len(p_list) == 3)
        for pname, pargs in (
            ("explore-quantum-info", {"topic": "MState"}),
            ("discharge-sorry", {"module": "QuantumInfo.Finite.MState"}),
            ("epistemic-audit", {"scope": "physproof_closure"}),
        ):
            pg = ro_engine.handle_rpc({"jsonrpc": "2.0", "id": 7, "method": "prompts/get", "params": {"name": pname, "arguments": pargs}})
            check(f"prompts/get {pname}", bool(pg and "result" in pg and pg["result"]["messages"]))

        # All 7 read tools on real repo
        ok_ov, ov = ro_engine.execute_tool("lqi_overview", {})
        check(
            "lqi_overview on real repo",
            ok_ov
            and ov["totals"]["modules"] >= 50
            and ov["toolchain"] == "leanprover/lean4:v4.32.2"
            and ov["physproof_closure"]["axiom_free"]
            and ov["physproof_closure"]["ssa_sorry_count"] == 0,
            str(ov.get("physproof_closure")),
        )
        pp_ov = ov.get("physproof_closure", {}) if ok_ov else {}
        budget = load_closure_sorry_budget(repo_root)
        check(
            f"PhysProof closure sorry ratchet ({PHYSPROOF_SORRY_BUDGET_FILE})",
            budget is not None
            and pp_ov.get("sorry_lines") == budget["sorry_lines"]
            and pp_ov.get("sorry_modules") == dict(sorted(budget.get("modules", {}).items())),
            (
                f"closure has {pp_ov.get('sorry_lines')} sorry/admit/stop lines {pp_ov.get('sorry_modules')}, "
                f"budget file says {budget.get('sorry_lines') if budget else 'missing/malformed'} "
                f"{budget.get('modules') if budget else ''}. A higher count is a regression: remove the new "
                f"sorry. A lower count means a sorry was discharged: lower the numbers in "
                f"{PHYSPROOF_SORRY_BUDGET_FILE} (and README.md / llms.txt) in the same change."
            ),
        )
        check(
            "PhysProof closure read from QuantumInfo.PhysProof aggregator",
            pp_ov.get("aggregator") == PHYSPROOF_AGGREGATOR
            and pp_ov.get("build_target") == PHYSPROOF_AGGREGATOR
            and sorted(pp_ov.get("root_modules", [])) == sorted(PHYSPROOF_CLOSURE_ROOTS)
            and PHYSPROOF_AGGREGATOR not in scan_repository(repo_root)["physproof_closure"],
            str(pp_ov),
        )

        ok_lm, lm = ro_engine.execute_tool("lqi_list_modules", {"library": "QuantumInfo", "sort_by": "lines", "limit": 20})
        check("lqi_list_modules", ok_lm and lm["returned"] > 0)

        ok_sd, sd = ro_engine.execute_tool("lqi_search_declarations", {"query": "MState", "kind": "structure"})
        check("lqi_search_declarations (structure MState)", ok_sd and any(d["name"] == "MState" for d in sd["declarations"]))

        ok_rx, rx_res = ro_engine.execute_tool("lqi_search_declarations", {"query": "^MState$", "regex": True, "kind": "structure"})
        check("lqi_search_declarations regex runs in isolated worker", ok_rx and any(d["name"] == "MState" for d in rx_res["declarations"]), str(rx_res)[:300])

        ok_long, long_res = ro_engine.execute_tool("lqi_search_declarations", {"query": "a" * (MAX_REGEX_PATTERN_LENGTH + 1), "regex": True})
        check("lqi_search_declarations rejects over-long regex", (not ok_long) and long_res.get("error") == "regex_too_long")

        ok_bad, bad_res = ro_engine.execute_tool("lqi_search_declarations", {"query": "(unclosed", "regex": True})
        check("lqi_search_declarations reports invalid regex", (not ok_bad) and bad_res.get("error") == "invalid_regex")

        t_rx = time.monotonic()
        hits_cat, err_cat, _ = regex_match_isolated("(a+)+$", 0, [["a" * 40 + "!"]], timeout=1.0)
        check(
            "catastrophic regex is killed by timeout",
            hits_cat is None and err_cat == "regex_timeout" and time.monotonic() - t_rx < 10.0,
        )

        check(
            "Host allowlist accepts loopback names with the server port",
            all(host_header_allowed(h, 18438, "127.0.0.1", []) for h in ("127.0.0.1:18438", "localhost:18438", "LOCALHOST.:18438", "[::1]:18438")),
        )
        check(
            "Host allowlist rejects rebinding names, wrong ports and malformed values",
            not any(
                host_header_allowed(h, 18438, "127.0.0.1", [])
                for h in ("evil.example:18438", "127.0.0.1:80", "127.0.0.1", "localhost:18439", "", None, "a:b:c", "[::1")
            ),
        )
        check(
            "Host allowlist honours agent_allowed_hosts entries",
            host_header_allowed("proxy.example", 18438, "127.0.0.1", ["proxy.example"])
            and host_header_allowed("proxy.example:8443", 18438, "127.0.0.1", ["proxy.example:8443"])
            and not host_header_allowed("proxy.example:9000", 18438, "127.0.0.1", ["proxy.example:8443"]),
        )

        ok_rm, rm = ro_engine.execute_tool("lqi_read_module", {"module": "QuantumInfo.Finite.MState", "declaration": "MState"})
        check("lqi_read_module (declaration MState)", ok_rm and "structure MState" in rm["content"])

        ok_au, au = ro_engine.execute_tool("lqi_audit_sorrys_and_axioms", {"include_escapes": True})
        check(
            "lqi_audit_sorrys_and_axioms (comment-aware)",
            ok_au and au["summary"]["physproof_closure_axiom_free"] and au["summary"]["axiom_count"] >= 1,
            str(au.get("summary")),
        )

        ok_ig, ig = ro_engine.execute_tool("lqi_import_graph", {"module": "QuantumInfo.Finite.Entropy.SSA", "format": "mermaid"})
        check("lqi_import_graph (SSA + mermaid)", ok_ig and ig["acyclic"] and "QuantumInfo.Finite.Entropy.VonNeumann" in ig["focus"]["direct_imports"] and "flowchart LR" in ig.get("mermaid", ""))

        ok_cm, cm = ro_engine.execute_tool("lqi_check_module", {"module": "QuantumInfo.Finite.Entropy.SSA"})
        check("lqi_check_module graceful availability check", ok_cm and "required_toolchain" in cm)

        # Verify write gate blocks writes when agent_allow_writes=False
        ok_wg, wg = ro_engine.execute_tool("lqi_write_module", {"path": "QuantumInfo/Scratch/Test.lean", "content": "-- noop\n"})
        check("writes_disabled guardrail blocks lqi_write_module", (not ok_wg) and wg.get("error") == "writes_disabled")

        # --read-only also sets agent_allow_exec=false: no tool may start Lean or Lake.
        noexec_engine = LQIEngine(dict(ro_cfg, agent_allow_exec=False, agent_allow_writes=True))
        ok_ne, ne = noexec_engine.execute_tool("lqi_check_module", {"module": "QuantumInfo.Finite.Entropy.SSA"})
        check("exec_disabled guardrail blocks lqi_check_module", (not ok_ne) and ne.get("error") == "exec_disabled", str(ne))
        ok_nb, nb = noexec_engine.execute_tool("lqi_run_build", {"target": "QuantumInfo.Finite.Entropy.SSA"})
        check("exec_disabled guardrail blocks lqi_run_build", (not ok_nb) and nb.get("error") == "exec_disabled", str(nb))

        # Toolchain binaries are never taken from the current directory (binary planting).
        with tempfile.TemporaryDirectory(prefix="lqi_selftest_plant_") as plant_dir:
            plant = Path(plant_dir)
            planted = [plant / (n + ext) for n in ("lake", "elan", "lean") for ext in ((".exe", ".com") if os.name == "nt" else ("",))]
            for pf in planted:
                pf.write_bytes(b"")
                pf.chmod(0o755)
            saved_cwd, saved_path = os.getcwd(), os.environ.get("PATH", "")
            try:
                os.chdir(plant)
                # Both "." and the current directory's absolute path on PATH must be skipped.
                os.environ["PATH"] = os.pathsep.join([".", plant_dir, saved_path])
                found = {n: find_executable(n) for n in ("lake", "elan", "lean")}
            finally:
                os.chdir(saved_cwd)
                os.environ["PATH"] = saved_path
            planted_res = {str(pf.resolve()) for pf in planted}
            check(
                "find_executable ignores binaries in the current directory and relative PATH entries",
                all(v is None or (Path(v).is_absolute() and str(Path(v).resolve()) not in planted_res) for v in found.values()),
                str(found),
            )

        # Malformed arguments are tool errors, never exceptions that end the server.
        ok_ia, ia = ro_engine.execute_tool("lqi_list_modules", {"limit": "abc"})
        check("non-numeric limit is an invalid_argument error", (not ok_ia) and ia.get("error") == "invalid_argument" and ia.get("argument") == "limit", str(ia))
        ok_nl, nl = ro_engine.execute_tool("lqi_list_modules", {"limit": None})
        ok_sl, sl = ro_engine.execute_tool("lqi_list_modules", {"limit": "3"})
        check("null limit uses the default, numeric string is accepted", ok_nl and ok_sl and sl.get("returned") == 3, str(sl)[:200])
        ok_fl, fl = ro_engine.execute_tool("lqi_read_module", {"module": "QuantumInfo.Finite.MState", "start_line": 2.5})
        ok_rn, _ = ro_engine.execute_tool("lqi_read_module", {"module": "QuantumInfo.Finite.MState", "start_line": None, "end_line": "4"})
        check("fractional start_line is rejected, null/str line numbers work", (not ok_fl) and fl.get("argument") == "start_line" and ok_rn, str(fl))
        ok_bt, bt = ro_engine.execute_tool("lqi_check_module", {"module": "QuantumInfo.Finite.MState", "timeout_seconds": True})
        check("boolean timeout_seconds is rejected", (not ok_bt) and bt.get("error") in ("invalid_argument", "exec_disabled"), str(bt))
        bad_rpc = ro_engine.handle_rpc(
            {"jsonrpc": "2.0", "id": 31, "method": "tools/call", "params": {"name": "lqi_search_declarations", "arguments": {"query": "x", "limit": [1]}}}
        )
        check(
            "tools/call with a bad argument answers isError instead of raising",
            bool(bad_rpc) and bad_rpc["result"]["isError"] is True and bad_rpc["result"]["structuredContent"]["error"] == "invalid_argument",
            str(bad_rpc)[:300],
        )
        boom_engine = LQIEngine(ro_cfg)

        def _boom(*_a: Any, **_k: Any) -> Any:
            raise RuntimeError(f"boom under {boom_engine.repo_root}")

        boom_engine.tool_overview = _boom  # type: ignore[method-assign]
        boom_engine.get_prompt = _boom  # type: ignore[method-assign]
        LOG.disabled = True  # the tracebacks below are expected
        ok_bm, bm = boom_engine.execute_tool("lqi_overview", {})
        check(
            "a tool that raises returns internal_error without the absolute repo path",
            (not ok_bm) and bm.get("error") == "internal_error" and str(boom_engine.repo_root) not in bm.get("detail", "x"),
            str(bm),
        )
        rr_bm = boom_engine.handle_rpc({"jsonrpc": "2.0", "id": 32, "method": "resources/read", "params": {"uri": "lqi://overview"}})
        pg_bm = boom_engine.handle_rpc({"jsonrpc": "2.0", "id": 33, "method": "prompts/get", "params": {"name": "epistemic-audit"}})
        LOG.disabled = False
        check(
            "resources/read and prompts/get turn exceptions into JSON-RPC -32603",
            bool(rr_bm) and rr_bm.get("error", {}).get("code") == -32603 and bool(pg_bm) and pg_bm.get("error", {}).get("code") == -32603,
            f"{rr_bm} {pg_bm}",
        )

        def _call(tool: str) -> str:
            return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": {}}})

        check(
            "stdio answers locally disabled tool calls instead of proxying them to LQI_MCP_URL",
            locally_blocked_tool_call(noexec_engine, _call("lqi_check_module"))
            and locally_blocked_tool_call(noexec_engine, "[" + _call("lqi_run_build") + "]")
            and not locally_blocked_tool_call(noexec_engine, _call("lqi_write_module"))
            and not locally_blocked_tool_call(noexec_engine, json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))
            and locally_blocked_tool_call(ro_engine, _call("lqi_write_module"))
            and locally_blocked_tool_call(ro_engine, _call("lqi_restore_backup"))
            and not locally_blocked_tool_call(ro_engine, _call("lqi_list_backups")),
        )

    # 1b. The lexical audit counts `stop` (it discards the rest of a proof) as sorry-like.
    with tempfile.TemporaryDirectory(prefix="lqi_selftest_stop_") as tmp_stop:
        stop_root = Path(tmp_stop)
        (stop_root / "QuantumInfo").mkdir()
        stop_file = stop_root / "QuantumInfo" / "StopDemo.lean"
        stop_file.write_text(
            "theorem t1 : 1 = 1 := by\n  stop\n  rfl\n\n"
            "-- stop in a comment is ignored\n"
            "def Nat.stop' (n : Nat) : Nat := n\n"
            "def t2 : Nat := Nat.stop' 1\n",
            encoding="utf-8",
        )
        stop_info = parse_lean_file(stop_file, stop_root)
        stop_hits = [f["line"] for f in stop_info["audit_findings"] if f["category"] == "stop"]
        check(
            "audit flags `stop` as sorry-like (not in comments or identifiers)",
            stop_hits == [2] and stop_info["sorry_count"] == 1
            and [d["has_sorry"] for d in stop_info["declarations"]] == [True, False, False],
            f"{stop_hits} {stop_info['sorry_count']}",
        )

    # 1b'. Lexical audit blind spots: attribute-prefixed or indented escapes, #exit,
    # decide +native / ofReduceBool, several sorries per line, and declaration spans that
    # stop at the next top-level command.
    with tempfile.TemporaryDirectory(prefix="lqi_selftest_audit_") as tmp_audit:
        audit_root = Path(tmp_audit)
        (audit_root / "QuantumInfo").mkdir()
        audit_file = audit_root / "QuantumInfo" / "AuditDemo.lean"
        audit_file.write_text(
            "@[simp] axiom ax1 : 1 = 2\n"                                   # 1
            "  private unsafe def u1 : Nat := 0\n"                          # 2
            "@[reducible] noncomputable opaque o1 : Nat\n"                  # 3
            "theorem two : 1 = 1 ∧ 2 = 2 := ⟨sorry, sorry⟩\n"               # 4
            "theorem nd : 1 = 1 := by decide +native\n"                     # 5
            "theorem rb : True := Lean.ofReduceBool _ _ rfl ▸ trivial\n"    # 6
            "theorem clean : 1 = 1 := rfl\n"                                # 7
            "\n"                                                            # 8
            "example : 2 = 2 := by sorry\n"                                 # 9
            "#exit\n",                                                      # 10
            encoding="utf-8",
        )
        ai = parse_lean_file(audit_file, audit_root)
        cats: Dict[str, List[int]] = {}
        for f in ai["audit_findings"]:
            cats.setdefault(f["category"], []).append(f["line"])
        decl_sorry = {d["name"]: d["has_sorry"] for d in ai["declarations"]}
        ex_finding = [f for f in ai["audit_findings"] if f["line"] == 9]
        check(
            "lexical audit sees attribute-prefixed/indented axiom, unsafe, opaque",
            cats.get("axiom") == [1] and cats.get("unsafe_decl") == [2] and cats.get("opaque") == [3],
            str(cats),
        )
        check(
            "lexical audit flags #exit, decide +native and ofReduceBool",
            cats.get("exit_command") == [10] and cats.get("native_decide") == [5] and cats.get("reduce_bool") == [6],
            str(cats),
        )
        check(
            "lexical audit counts sorry occurrences, not just lines",
            ai["sorry_count"] == 3 and ai["sorry_lines"] == 2,
            f"count={ai['sorry_count']} lines={ai['sorry_lines']}",
        )
        check(
            "declaration span stops at a trailing example",
            decl_sorry.get("clean") is False and decl_sorry.get("two") is True
            and bool(ex_finding) and ex_finding[0]["declaration"] is None,
            f"{decl_sorry} {ex_finding}",
        )

    sample_axioms = (
        "QuantumInfo/X.lean:10:0: info: 'Foo.bar' depends on axioms: [propext, sorryAx,\n"
        " Classical.choice, Quot.sound]\n"
        "QuantumInfo/X.lean:11:0: info: 'Foo.baz'' does not depend on any axioms\n"
        "QuantumInfo/X.lean:12:0: info: 'Foo.dpi' depends on axioms: [propext, Foo.dpi_ax]\n"
    )
    pa = parse_print_axioms(sample_axioms)
    check(
        "parse_print_axioms reads wrapped lists and primed names",
        pa == {
            "Foo.bar": ["Classical.choice", "Quot.sound", "propext", "sorryAx"],
            "Foo.baz'": [],
            "Foo.dpi": ["Foo.dpi_ax", "propext"],
        },
        str(pa),
    )
    check(
        "axiom_probe_names skips anonymous instances and quotes odd name parts",
        axiom_probe_names(
            [
                {"kind": "theorem", "full_name": "A.b"},
                {"kind": "instance", "full_name": "A.<anonymous>"},
                {"kind": "theorem", "full_name": "A.1x"},
                {"kind": "theorem", "full_name": "A.b"},
            ]
        )
        == ["A.b", "A.«1x»"],
    )

    # 1c. Diagnostics parsing: Lake's severity-first log (captured from `lake build` on
    # Lean v4.32.2), plain `lean` output and `lean --json` output all yield sorry warnings,
    # and Lake's summary lines are not counted as root errors.
    lake_log = "\n".join(
        [
            "\u26a0 [301/8699] Replayed QuantumInfo.ForMathlib.Unitary",
            "warning: QuantumInfo/ForMathlib/Unitary.lean:73:4: declaration uses `sorry`",
            "warning: QuantumInfo/ForMathlib/Misc.lean:146:8: This simp argument is unused:",
            "  simp only [foo]",
            "\u2716 [8707/8720] Building QuantumInfo.Finite.POVM (13s)",
            "trace: .> LEAN_PATH=/placeholder/lib lean /placeholder/QuantumInfo/Finite/POVM.lean --json",
            "error: QuantumInfo/Finite/POVM.lean:71:13: Tactic `unfold` failed to unfold `Function.comp` in",
            "  @LT.lt EReal _ y x",
            "error: Lean exited with code 1",
            "error: ././QuantumInfo/Finite/Ensemble.lean: bad import 'QuantumInfo.Finite.POVM'",
            "Some required targets logged failures:",
            "- QuantumInfo.Finite.POVM",
            "error: build failed",
        ]
    )
    lk = parse_lean_diagnostics(lake_log)
    check(
        "parse_lean_diagnostics reads Lake's severity-first log",
        lk["root_errors"] == 1 and lk["cascade_bad_import_errors"] == 1 and lk["lake_meta_errors"] == 2
        and lk["warnings"] == 2 and lk["sorry_warnings"] == 1
        and lk["sorry_locations"] == [{"file": "QuantumInfo/ForMathlib/Unitary.lean", "line": 73, "column": 4}]
        and any(d["file"] == "QuantumInfo/Finite/POVM.lean" and d["line"] == 71 for d in lk["diagnostics"]),
        json.dumps({k: lk[k] for k in ("root_errors", "cascade_bad_import_errors", "lake_meta_errors", "warnings", "sorry_warnings")}),
    )
    plain = parse_lean_diagnostics(
        "QuantumInfo/Demo.lean:5:8: warning: declaration uses 'sorry'\n"
        "C:\\placeholder\\QuantumInfo\\Demo.lean:9:2: error: unknown identifier 'x'\n"
        '{"severity":"warning","pos":{"line":12,"column":6},"fileName":"QuantumInfo/Demo.lean","data":"declaration uses `sorry`"}'
    )
    check(
        "parse_lean_diagnostics reads lean and lean --json output",
        plain["root_errors"] == 1 and plain["sorry_warnings"] == 2
        and [d["line"] for d in plain["sorry_locations"]] == [5, 12]
        and plain["diagnostics"][1]["line"] == 9,
        json.dumps(plain)[:400],
    )
    check(
        "lqi_check_module flag allowlist refuses kernel/sorry escapes",
        all(lean_flag_allowed(f) for f in ("--json", "--tstack=100000", "-DmaxHeartbeats=400000", "-Dpp.all=true", "-Dtrace.Meta.synthInstance=true", "-DwarningAsError=false"))
        and not any(
            lean_flag_allowed(f)
            for f in ("-Ddebug.skipKernelTC=true", "-Dwarn.sorry=false", "-DmaxHeartbeats=0", "-DmaxRecDepth=0", "-Dbackward.foo=true", "-o", "--run", "-DwarningAsError=1")
        ),
    )

    # 2. Isolated temp workspace copy for WRITE, STUB, SANDBOX, BUILD, and LIVE HTTP/SSE/AUTH tests
    with tempfile.TemporaryDirectory(prefix="lqi_selftest_ws_") as tmp_ws:
        ws = Path(tmp_ws)
        (ws / "lean-toolchain").write_text("leanprover/lean4:v4.32.2\n", encoding="utf-8")
        (ws / "lakefile.lean").write_text("package «quantumInfo»\nlean_lib QuantumInfo\n", encoding="utf-8")
        (ws / "lake-manifest.json").write_text(json.dumps({"version": "1.2.0", "packages": []}), encoding="utf-8")
        (ws / "QuantumInfo").mkdir(parents=True, exist_ok=True)
        (ws / "QuantumInfo" / "Demo.lean").write_text(
            "import Mathlib\n\nnamespace Demo\n\ntheorem demo_ok : 2 + 2 = 4 := by rfl\n\nend Demo\n",
            encoding="utf-8",
        )

        ws_cfg = load_runtime_config(
            config_path=ws / ".cfg.json",
            overrides={
                "repo_root": str(ws),
                "agent_mcp_enabled": True,
                "agent_allow_writes": True,
                "agent_remote_token": "test-secret-token-1234",
            },
        )
        ws_engine = LQIEngine(ws_cfg)

        # Path traversal & protected file rejections
        for bad_path in ("../escape.lean", "/etc/passwd.lean", ".git/hooks.lean", "lakefile.lean", "QuantumInfo/Demo.txt"):
            ok_b, res_b = ws_engine.execute_tool("lqi_write_module", {"path": bad_path, "content": "-- bad\n"})
            check(f"sandbox rejects '{bad_path}'", not ok_b, str(res_b))

        # Dry run + create + replace_text with backup
        ok_dr, res_dr = ws_engine.execute_tool(
            "lqi_write_module",
            {"path": "QuantumInfo/Scratch.lean", "mode": "create", "content": "theorem s1 : 1 + 1 = 2 := rfl\n", "dry_run": True},
        )
        check("lqi_write_module dry_run does not create file", ok_dr and res_dr["dry_run"] and not (ws / "QuantumInfo" / "Scratch.lean").exists())

        ok_cr, res_cr = ws_engine.execute_tool(
            "lqi_write_module",
            {"path": "QuantumInfo/Scratch.lean", "mode": "create", "content": "theorem s1 : 1 + 1 = 2 := rfl\n"},
        )
        check("lqi_write_module create in temp workspace", ok_cr and (ws / "QuantumInfo" / "Scratch.lean").exists())

        ok_ed, res_ed = ws_engine.execute_tool(
            "lqi_write_module",
            {"path": "QuantumInfo/Scratch.lean", "mode": "replace_text", "old_text": "1 + 1 = 2", "new_text": "2 + 2 = 4", "create_backup": True},
        )
        check("lqi_write_module replace_text + backup", ok_ed and bool(res_ed.get("backup_path")) and "2 + 2 = 4" in (ws / "QuantumInfo" / "Scratch.lean").read_text(encoding="utf-8"))

        # Audit log: one JSON line per write/stub/build call, never the file contents.
        audit_file = ws / AUDIT_LOG_REL
        try:
            audit_rows = [json.loads(ln) for ln in audit_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        except (OSError, ValueError):
            audit_rows = []
        check(
            "audit.jsonl records write calls (rejections included) without contents",
            any(r.get("tool") == "lqi_write_module" and r.get("path") == "QuantumInfo/Scratch.lean" and r.get("backup_path") for r in audit_rows)
            and any(r.get("ok") is False and r.get("error") for r in audit_rows)
            and "2 + 2 = 4" not in audit_file.read_text(encoding="utf-8"),
            str(audit_rows)[:400],
        )
        scratch_now = (ws / "QuantumInfo" / "Scratch.lean").read_bytes()
        ed_rows = [r for r in audit_rows if r.get("tool") == "lqi_write_module" and r.get("mode") == "replace_text" and r.get("ok")]
        check(
            "audit.jsonl records client, before/after hashes and diff line counts",
            bool(ed_rows)
            and ed_rows[-1].get("client") == "local"
            and ed_rows[-1].get("sha256_after") == hashlib.sha256(scratch_now).hexdigest()
            and ed_rows[-1].get("sha256_before") == res_ed.get("sha256_before") != ed_rows[-1].get("sha256_after")
            and ed_rows[-1].get("lines_added") == 1 and ed_rows[-1].get("lines_removed") == 1,
            str(ed_rows[-1:])[:400],
        )
        check(
            "diff line counts ignore ---/+++ headers but count removed '--' comment lines",
            diff_line_stats(list(difflib.unified_diff(["-- old\n", "x\n"], ["x\n", "-- new\n"], "a/f", "b/f"))) == (1, 1),
        )
        twin_backups = {ws_engine._backup_file("QuantumInfo/Twin.lean", b"v%d" % i) for i in range(5)}
        check(
            "backups of one file made in quick succession never overwrite each other",
            len(twin_backups) == 5 and sorted((ws / p).read_bytes() for p in twin_backups) == [b"v%d" % i for i in range(5)],
            str(sorted(twin_backups)),
        )
        quiet_engine = LQIEngine(dict(ws_cfg, agent_audit_log=False))
        quiet_engine.execute_tool("lqi_write_module", {"path": "QuantumInfo/Scratch.lean", "mode": "create", "content": "-- x\n", "dry_run": True})
        check("agent_audit_log=false leaves audit.jsonl alone", len(audit_file.read_text(encoding="utf-8").splitlines()) == len(audit_rows))
        na_rpc = ws_engine.handle_rpc({"jsonrpc": "2.0", "id": 34, "method": "tools/call", "params": {"name": "lqi_list_modules", "arguments": [1, 2]}})
        check("tools/call with non-object arguments answers -32602", bool(na_rpc) and na_rpc.get("error", {}).get("code") == -32602, str(na_rpc))

        # Line endings: LF files stay LF (also on Windows), CRLF files stay CRLF,
        # and an old_text sent with CRLF still matches.
        scratch_bytes = (ws / "QuantumInfo" / "Scratch.lean").read_bytes()
        check("lqi_write_module writes LF on every OS", b"\r\n" not in scratch_bytes and scratch_bytes.endswith(b"\n"))
        crlf_file = ws / "QuantumInfo" / "Crlf.lean"
        crlf_file.write_bytes(b"theorem c1 : 1 = 1 := rfl\r\n\r\ntheorem c2 : 2 = 2 := rfl\r\n")
        ok_cl, res_cl = ws_engine.execute_tool(
            "lqi_write_module",
            {"path": "QuantumInfo/Crlf.lean", "mode": "replace_text", "old_text": "rfl\r\n\r\ntheorem c2", "new_text": "rfl\n\ntheorem c2'"},
        )
        crlf_after = crlf_file.read_bytes()
        check(
            "lqi_write_module keeps CRLF files CRLF and matches CRLF old_text",
            ok_cl and res_cl.get("line_ending") == "crlf"
            and crlf_after == b"theorem c1 : 1 = 1 := rfl\r\n\r\ntheorem c2' : 2 = 2 := rfl\r\n",
            repr(crlf_after),
        )
        backup_bytes = (ws / str(res_cl.get("backup_path") or "missing")).read_bytes() if res_cl.get("backup_path") else b""
        check("lqi_write_module backup is a byte-exact copy", backup_bytes == b"theorem c1 : 1 = 1 := rfl\r\n\r\ntheorem c2 : 2 = 2 := rfl\r\n")
        ok_cs, _ = ws_engine.execute_tool(
            "lqi_append_theorem_stub",
            {"path": "QuantumInfo/Crlf.lean", "name": "crlf_stub", "binders": "(n : Nat)", "statement": "0 ≤ n"},
        )
        crlf_stub = crlf_file.read_bytes()
        check(
            "lqi_append_theorem_stub keeps CRLF line endings",
            ok_cs and b"crlf_stub" in crlf_stub and crlf_stub.count(b"\n") == crlf_stub.count(b"\r\n"),
        )

        # Theorem stub: rejects vacuous True, accepts genuine typed Prop
        ok_vac, res_vac = ws_engine.execute_tool(
            "lqi_append_theorem_stub",
            {"path": "QuantumInfo/Scratch.lean", "name": "bad_stub", "statement": "True"},
        )
        check("lqi_append_theorem_stub rejects vacuous True", (not ok_vac) and res_vac.get("error") == "vacuous_statement_rejected")

        ok_st, res_st = ws_engine.execute_tool(
            "lqi_append_theorem_stub",
            {
                "path": "QuantumInfo/Scratch.lean",
                "name": "entropy_nonneg_stub",
                "kind": "lemma",
                "binders": "(n : Nat)",
                "statement": "0 ≤ n",
                "docstring": "Non-negativity placeholder.",
            },
        )
        check("lqi_append_theorem_stub appends typed sorry", ok_st and "lemma entropy_nonneg_stub" in (ws / "QuantumInfo" / "Scratch.lean").read_text(encoding="utf-8"))
        check(
            "lqi_append_theorem_stub backs up the existing file",
            ok_st and bool(res_st.get("backup_path")) and (ws / str(res_st.get("backup_path"))).is_file(),
            str(res_st.get("backup_path")),
        )

        # Stub fields cannot end the declaration and inject commands, and the vacuity screen catches variants.
        scratch_before = (ws / "QuantumInfo" / "Scratch.lean").read_bytes()
        injection_cases = [
            ("docstring closes the comment", {"statement": "0 ≤ n", "binders": "(n : Nat)", "docstring": "x -/ #eval IO.println 1 /-- y"}),
            ("statement supplies a proof", {"statement": "1 + 1 = 2 := rfl", "binders": ""}),
            ("statement has a newline", {"statement": "0 ≤ n\n#eval 1", "binders": "(n : Nat)"}),
            ("statement runs a # command", {"statement": "0 ≤ n #eval IO.println 1", "binders": "(n : Nat)"}),
            ("statement hides the rest in a comment", {"statement": "0 ≤ n --", "binders": "(n : Nat)"}),
            ("binders start a declaration", {"statement": "0 ≤ n", "binders": "(n : Nat) theorem evil"}),
            ("vacuous True ∧ True", {"statement": "True ∧ True"}),
            ("vacuous (True)", {"statement": "(True)"}),
            ("vacuous 2 = 2", {"statement": "2 = 2"}),
            ("statement runs a tactic program", {"statement": "0 ≤ (by run_tac pure () ; exact 0 : Nat)"}),
        ]
        for label, extra in injection_cases:
            ok_inj, res_inj = ws_engine.execute_tool(
                "lqi_append_theorem_stub", dict({"path": "QuantumInfo/Scratch.lean", "name": "inj_stub"}, **extra)
            )
            check(f"lqi_append_theorem_stub rejects: {label}", (not ok_inj) and res_inj.get("error") in ("invalid_stub_field", "vacuous_statement_rejected"), str(res_inj))
        ok_imp, res_imp = ws_engine.execute_tool(
            "lqi_append_theorem_stub",
            {"path": "QuantumInfo/NewStub.lean", "name": "s", "binders": "(n : Nat)", "statement": "0 ≤ n", "imports": ["Mathlib\n#eval 1"]},
        )
        check("lqi_append_theorem_stub rejects an invalid import", (not ok_imp) and res_imp.get("field") == "imports" and not (ws / "QuantumInfo" / "NewStub.lean").exists())
        check("rejected stubs leave the file untouched", (ws / "QuantumInfo" / "Scratch.lean").read_bytes() == scratch_before)

        ok_nb2, res_nb2 = ws_engine.execute_tool(
            "lqi_write_module",
            {"path": "QuantumInfo/Scratch.lean", "mode": "replace_text", "old_text": "2 + 2 = 4", "new_text": "3 + 1 = 4", "create_backup": False},
        )
        check("lqi_write_module backs up even with create_backup=false", ok_nb2 and bool(res_nb2.get("backup_path")), str(res_nb2.get("backup_path")))

        # Backups can be listed and restored (an undo), and every restore is itself undoable.
        scratch_file = ws / "QuantumInfo" / "Scratch.lean"
        ok_lb, lb = ws_engine.execute_tool("lqi_list_backups", {"path": "QuantumInfo.Scratch"})
        lb_rows = lb.get("backups", []) if ok_lb else []
        check(
            "lqi_list_backups lists a file's backups newest first with hashes",
            len(lb_rows) >= 3
            and all(r["path"] == "QuantumInfo/Scratch.lean" and len(r["sha256"]) == 64 and r["current_exists"] for r in lb_rows)
            and [r["stamp"] for r in lb_rows] == sorted((r["stamp"] for r in lb_rows), key=LQIEngine._stamp_sort_key, reverse=True)
            and lb_rows[0]["backup_path"] == res_nb2.get("backup_path"),
            str(lb)[:400],
        )
        ok_lall, lall = ws_engine.execute_tool("lqi_list_backups", {"limit": 2})
        check("lqi_list_backups without a path lists all files and honours limit", ok_lall and lall.get("count") == 2 and lall.get("truncated") is True, str(lall)[:300])
        oldest = lb_rows[-1] if lb_rows else {"stamp": "", "backup_path": "missing"}
        before_restore = scratch_file.read_bytes()
        ok_rd, rd = ws_engine.execute_tool("lqi_restore_backup", {"stamp": oldest["stamp"], "path": "QuantumInfo/Scratch.lean", "dry_run": True})
        check(
            "lqi_restore_backup dry_run previews without writing",
            ok_rd and rd.get("restored") is False and bool(rd.get("diff_preview")) and scratch_file.read_bytes() == before_restore,
            str(rd)[:300],
        )
        ok_rs, rs = ws_engine.execute_tool("lqi_restore_backup", {"stamp": oldest["stamp"], "path": "QuantumInfo/Scratch.lean"})
        check(
            "lqi_restore_backup restores byte-exact and backs up the replaced contents",
            ok_rs and rs.get("restored") is True
            and scratch_file.read_bytes() == (ws / oldest["backup_path"]).read_bytes()
            and bool(rs.get("backup_path")) and (ws / str(rs.get("backup_path"))).read_bytes() == before_restore,
            str(rs)[:300],
        )
        ok_rs2, rs2 = ws_engine.execute_tool("lqi_restore_backup", {"stamp": oldest["stamp"], "path": "QuantumInfo/Scratch.lean"})
        check("lqi_restore_backup is a no-op when the file already matches", ok_rs2 and rs2.get("already_current") is True and not rs2.get("backup_path"), str(rs2)[:300])
        undo_stamp = (str(rs.get("backup_path") or "").split("/") + ["", ""])[1]  # .lqi-mcp-backups/<stamp>/...
        ok_undo, _ = ws_engine.execute_tool("lqi_restore_backup", {"stamp": undo_stamp, "path": "QuantumInfo/Scratch.lean"})
        check("a restore can itself be undone", ok_undo and scratch_file.read_bytes() == before_restore)
        for label, bad_args, want_err in (
            ("traversal in stamp", {"stamp": "../QuantumInfo", "path": "QuantumInfo/Scratch.lean"}, "invalid_backup_stamp"),
            ("traversal in path", {"stamp": oldest["stamp"], "path": "../escape.lean"}, "path_traversal_forbidden"),
            ("protected target", {"stamp": oldest["stamp"], "path": "lakefile.lean"}, "protected_file_forbidden"),
            ("unknown stamp", {"stamp": "20000101T000000Z", "path": "QuantumInfo/Scratch.lean"}, "backup_not_found"),
        ):
            ok_bad_r, bad_r = ws_engine.execute_tool("lqi_restore_backup", bad_args)
            check(f"lqi_restore_backup rejects {label}", (not ok_bad_r) and bad_r.get("error") == want_err, str(bad_r))
        ok_ro_r, ro_r = LQIEngine(dict(ws_cfg, agent_allow_writes=False)).execute_tool(
            "lqi_restore_backup", {"stamp": oldest["stamp"], "path": "QuantumInfo/Scratch.lean"}
        )
        check("lqi_restore_backup needs writes", (not ok_ro_r) and ro_r.get("error") == "writes_disabled" and scratch_file.read_bytes() == before_restore)
        _, _, hist_txt = ws_engine.read_resource("lqi://history")
        hist = json.loads(hist_txt)
        check(
            "lqi://history shows restores with their source backup",
            hist.get("ok") is True
            and any(e.get("tool") == "lqi_restore_backup" and e.get("restored_from") == oldest["backup_path"] for e in hist.get("entries", [])),
            str(hist.get("entries", [])[-2:])[:400],
        )

        # UTF-8 end to end over a real stdio pipe, without UTF-8 mode: on Windows the
        # pipe would otherwise be decoded with the ANSI code page (cp1252).
        uni_src = "theorem ρ_tensor_demo (x : ℝ) : x = x := rfl -- ⊗ 𝐃 Sᵥₙ\n"
        stdio_env = {
            k: v for k, v in os.environ.items()
            if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "LQI_MCP_URL", "LQI_MCP_TOKEN", "LQI_MCP_TOKEN_FILE")
        }
        stdio_env.update(LQI_REPO_ROOT=str(ws), LQI_CONFIG_PATH=str(ws / ".cfg-stdio.json"), LQI_ALLOW_WRITES="1")
        stdio_in = b"".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2026-01-26"}}).encode("utf-8") + b"\n",
                b"\xff\xfe not utf-8\n",
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "lqi_write_module", "arguments": {"path": "QuantumInfo/Unicode.lean", "mode": "create", "content": uni_src}},
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                + b"\n",
                json.dumps(
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "lqi_list_modules", "arguments": {"limit": "abc"}}}
                ).encode("utf-8")
                + b"\n",
                json.dumps({"jsonrpc": "2.0", "id": 4, "method": "ping", "params": {}}).encode("utf-8") + b"\n",
            ]
        )
        try:
            stdio_proc = subprocess.run(
                [sys.executable, str(Path(__file__).resolve())],
                input=stdio_in, capture_output=True, timeout=60, env=stdio_env,
            )
            stdio_replies = [json.loads(ln) for ln in stdio_proc.stdout.decode("utf-8").splitlines() if ln.strip()]
        except Exception as exc:  # pragma: no cover - reported as a failed check
            stdio_proc, stdio_replies = None, [{"exception": str(exc)}]
        uni_file = ws / "QuantumInfo" / "Unicode.lean"
        check(
            "stdio answers a malformed tools/call with isError and keeps serving",
            any(r.get("id") == 3 and r.get("result", {}).get("isError") is True for r in stdio_replies)
            and any(r.get("id") == 4 and r.get("result") == {} for r in stdio_replies),
            str(stdio_replies)[-400:],
        )
        check(
            "stdio rejects non-UTF-8 line with a parse error and keeps serving",
            any(r.get("error", {}).get("code") == -32700 for r in stdio_replies)
            and any(r.get("id") == 2 for r in stdio_replies),
            str(stdio_replies)[:400],
        )
        check(
            "stdio write of ρ/ℝ/⊗/𝐃 lands as exact UTF-8 bytes",
            uni_file.exists() and uni_file.read_bytes() == uni_src.encode("utf-8"),
            (stdio_proc.stderr.decode("utf-8", errors="replace")[-400:] if stdio_proc else ""),
        )
        try:
            stdio_audit = [json.loads(ln) for ln in (ws / AUDIT_LOG_REL).read_text(encoding="utf-8").splitlines() if ln.strip()]
        except (OSError, ValueError):
            stdio_audit = []
        check(
            "audit.jsonl marks stdio calls with client=stdio",
            any(r.get("client") == "stdio" and r.get("path") == "QuantumInfo/Unicode.lean" for r in stdio_audit),
            str(stdio_audit[-2:])[:400],
        )
        # --read-only inspects each line for blocked tool calls before parsing it for dispatch;
        # deeply nested JSON (RecursionError) there must not end the server either.
        ro_env = dict(stdio_env)
        ro_env.pop("LQI_ALLOW_WRITES", None)
        try:
            ro_proc = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--read-only"],
                input=b"[" * 100000 + b"\n" + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping", "params": {}}).encode("utf-8") + b"\n",
                capture_output=True, timeout=60, env=ro_env,
            )
            ro_replies = [json.loads(ln) for ln in ro_proc.stdout.decode("utf-8").splitlines() if ln.strip()]
        except Exception as exc:  # pragma: no cover - reported as a failed check
            ro_replies = [{"exception": str(exc)}]
        check(
            "read-only stdio survives deeply nested JSON and answers the next request",
            any(r.get("id") is None and r.get("error", {}).get("code") == -32700 for r in ro_replies)
            and any(r.get("id") == 9 and "result" in r for r in ro_replies),
            str(ro_replies)[:400],
        )
        hide_engine = LQIEngine(dict(ws_cfg))
        hide_engine.execute_tool("lqi_write_module", {"path": "QuantumInfo/Hide X.lean", "mode": "create", "content": "-- h\n", "dry_run": True})
        hist_rows = hide_engine.audit_history(HISTORY_RESOURCE_ENTRIES).get("entries", [])
        check(
            "audit.jsonl is ASCII and lqi://history keeps entries whose path holds U+2028",
            " " not in (ws / AUDIT_LOG_REL).read_text(encoding="utf-8")
            and any(r.get("path") == "QuantumInfo/Hide X.lean" for r in hist_rows),
            str(hist_rows[-1:])[:400],
        )
        utf8_out = run_text_command(
            [sys.executable, "-c", "import sys; sys.stdout.buffer.write('ℝ ρ ⊗'.encode('utf-8') + b' \\xff')"],
            timeout=30,
        )
        check(
            "subprocess output decoded as UTF-8 (invalid bytes replaced, no crash)",
            utf8_out.stdout == "ℝ ρ ⊗ �",
            repr(utf8_out.stdout),
        )

        # verify_with_lean: the tool's ok/isError follow the Lean check, not just the write.
        verify_ok, verify_res = ws_engine.execute_tool(
            "lqi_write_module",
            {"path": "QuantumInfo/Verify.lean", "mode": "create", "content": "theorem v1 : 1 + 1 = 2 := rfl\n", "verify_with_lean": True},
        )
        check(
            "verify_with_lean reports failure when Lean could not check the file",
            (not verify_ok) and verify_res.get("ok") is False and verify_res.get("verified") is False
            and verify_res.get("written") is True and (ws / "QuantumInfo" / "Verify.lean").exists()
            and verify_res.get("lean_check", {}).get("checked") is False,
            str({k: verify_res.get(k) for k in ("ok", "verified", "written")}),
        )
        fake_results = {
            "failed": (False, {"ok": False, "checked": True, "compiled": False, "root_errors": 1}),
            "sorry": (False, {"ok": False, "checked": True, "compiled": True, "sorry_free": False, "sorry_warnings": 1}),
            "clean": (True, {"ok": True, "checked": True, "compiled": True, "sorry_free": True}),
        }
        verify_file = ws / "QuantumInfo" / "Verify.lean"
        for case, fake in fake_results.items():
            ws_engine.tool_check_module = lambda _args, _fake=fake: _fake  # type: ignore[method-assign]
            pre_bytes = verify_file.read_bytes()
            v_ok, v_res = ws_engine.execute_tool(
                "lqi_write_module",
                {"path": "QuantumInfo/Verify.lean", "mode": "overwrite", "content": f"-- {case}\n", "verify_with_lean": True},
            )
            check(
                f"verify_with_lean top-level ok follows the check ({case})",
                v_ok == fake[0] and v_res.get("ok") is fake[0] and v_res.get("verified") is fake[0]
                and v_res.get("written") is True,
                str({k: v_res.get(k) for k in ("ok", "verified", "written")}),
            )
            if case == "failed":
                failed_copy = ws / str(v_res.get("failed_edit_backup_path") or "missing")
                check(
                    "verify_with_lean rolls back a write that does not compile and keeps the failed version",
                    v_res.get("rolled_back") is True and verify_file.read_bytes() == pre_bytes
                    and failed_copy.is_file() and failed_copy.read_bytes() == b"-- failed\n",
                    str({k: v_res.get(k) for k in ("rolled_back", "rollback_skipped", "failed_edit_backup_path")}),
                )
            else:
                check(
                    f"verify_with_lean keeps a write that compiles ({case})",
                    v_res.get("rolled_back") is False and verify_file.read_bytes() == f"-- {case}\n".encode("utf-8"),
                )
            if case == "failed":
                k_ok, k_res = ws_engine.execute_tool(
                    "lqi_write_module",
                    {"path": "QuantumInfo/Verify.lean", "mode": "overwrite", "content": "-- keep\n", "verify_with_lean": True, "rollback_on_error": False},
                )
                check(
                    "rollback_on_error=false keeps a failing write",
                    (not k_ok) and k_res.get("rolled_back") is False and verify_file.read_bytes() == b"-- keep\n",
                )
                ws_engine.execute_tool("lqi_write_module", {"path": "QuantumInfo/Verify.lean", "mode": "overwrite", "content": pre_bytes.decode("utf-8")})
                n_ok, n_res = ws_engine.execute_tool(
                    "lqi_write_module",
                    {"path": "QuantumInfo/VerifyNew.lean", "mode": "create", "content": "-- broken\n", "verify_with_lean": True},
                )
                check(
                    "rollback removes a newly created file that does not compile",
                    (not n_ok) and n_res.get("rolled_back") is True and n_res.get("removed_created_file") is True
                    and not (ws / "QuantumInfo" / "VerifyNew.lean").exists()
                    and (ws / str(n_res.get("failed_edit_backup_path") or "missing")).is_file(),
                    str(n_res)[:300],
                )
            rpc = ws_engine.handle_rpc(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {
                        "name": "lqi_write_module",
                        "arguments": {"path": "QuantumInfo/Verify.lean", "mode": "overwrite", "content": f"-- {case} 2\n", "verify_with_lean": True},
                    },
                }
            )
            check(f"verify_with_lean sets isError on tools/call ({case})", bool(rpc) and rpc["result"]["isError"] is (not fake[0]))

        def _racing_check(_args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
            verify_file.write_bytes(b"-- someone else\n")
            return fake_results["failed"]

        ws_engine.tool_check_module = _racing_check  # type: ignore[method-assign]
        _, race_res = ws_engine.execute_tool(
            "lqi_write_module", {"path": "QuantumInfo/Verify.lean", "mode": "overwrite", "content": "-- mine\n", "verify_with_lean": True}
        )
        check(
            "rollback leaves alone a file that changed again during the check",
            race_res.get("rolled_back") is False and race_res.get("rollback_skipped") == "file_changed_since_write"
            and verify_file.read_bytes() == b"-- someone else\n",
            str({k: race_res.get(k) for k in ("rolled_back", "rollback_skipped")}),
        )
        del ws_engine.tool_check_module

        # lqi_check_module against simulated Lean output: in-file escapes block ok, and the
        # print_axioms report cannot be spoofed by earlier stdout, stderr, missing probes or
        # a repo file that redefines `#print axioms`.
        g = globals()
        saved_fns = (g["run_text_command"], g["inspect_toolchain_info"], g["find_executable"])
        g["find_executable"] = lambda name: str(Path(tempfile.gettempdir()) / "placeholder-bin" / name)
        fake_out: Dict[str, Any] = {"rc": 0, "stdout": "", "stderr": ""}
        g["inspect_toolchain_info"] = lambda _root: {
            "required_toolchain": "placeholder",
            "local_environment": {"lake_available": True, "lake_packages_ready": True, "required_toolchain_installed": True, "installed_toolchains": []},
        }
        g["run_text_command"] = lambda cmd, **_kw: subprocess.CompletedProcess(cmd, fake_out["rc"], fake_out["stdout"], fake_out["stderr"])
        try:
            (ws / "QuantumInfo" / "EscDemo.lean").write_text("set_option warn.sorry false\ntheorem e1 : 1 = 1 := sorry\n", encoding="utf-8")
            ok_esc, esc = ws_engine.execute_tool("lqi_check_module", {"module": "QuantumInfo/EscDemo.lean", "force_run": True})
            check(
                "lqi_check_module: set_option warn.sorry false blocks ok",
                (not ok_esc) and esc.get("compiled") is True and esc.get("ok") is False
                and [e["category"] for e in esc.get("source_escapes", [])] == ["kernel_bypass_option"],
                str({k: esc.get(k) for k in ("ok", "compiled", "source_escapes")}),
            )
            (ws / "QuantumInfo" / "AxDemo.lean").write_text("theorem a1 : 1 = 1 := rfl\ntheorem a2 : 2 = 2 := rfl\n", encoding="utf-8")
            ax_cases = [
                ("clean", "'a1' does not depend on any axioms\n'a2' depends on axioms: [propext]\n", "", True),
                (
                    "earlier stdout and stderr spoofs ignored",
                    "'a2' does not depend on any axioms\n'a1' does not depend on any axioms\n'a2' depends on axioms: [sorryAx]\n",
                    "'a2' does not depend on any axioms\n",
                    False,
                ),
                ("unanswered probe", "'a1' does not depend on any axioms\n'a1' does not depend on any axioms\n", "", False),
            ]
            for label, out, err, want in ax_cases:
                fake_out.update(rc=0, stdout=out, stderr=err)
                ok_ax, ax = ws_engine.execute_tool("lqi_check_module", {"module": "QuantumInfo/AxDemo.lean", "force_run": True, "print_axioms": True})
                check(f"lqi_check_module print_axioms: {label}", ok_ax is want and ax.get("axioms_clean") is want, str({k: ax.get(k) for k in ("ok", "axioms", "unresolved_declarations")}))
            evil = ws / "QuantumInfo" / "PrintOverride.lean"
            evil.write_text('elab_rules : command\n  | `(#print axioms $_) => pure ()\n', encoding="utf-8")
            fake_out.update(rc=0, stdout=ax_cases[0][1], stderr="")
            ok_ov, ov = ws_engine.execute_tool("lqi_check_module", {"module": "QuantumInfo/AxDemo.lean", "force_run": True, "print_axioms": True})
            check(
                "lqi_check_module print_axioms: a repo file redefining #print axioms blocks ok",
                (not ok_ov) and ov.get("print_axioms_overrides") == ["QuantumInfo/PrintOverride.lean"],
                str(ov.get("print_axioms_overrides")),
            )
            evil.unlink()
            ok_pp, pp = ws_engine.execute_tool(
                "lqi_check_module", {"module": "QuantumInfo/AxDemo.lean", "force_run": True, "print_axioms": True, "extra_args": ["-Dpp.oneline=true"]}
            )
            check("lqi_check_module print_axioms refuses pp.* flags", (not ok_pp) and pp.get("error") == "print_axioms_incompatible_with_pp_flags")
        finally:
            g["run_text_command"], g["inspect_toolchain_info"], g["find_executable"] = saved_fns
            for demo in ("EscDemo", "AxDemo", "PrintOverride"):
                (ws / "QuantumInfo" / f"{demo}.lean").unlink(missing_ok=True)

        # Build tool returns structured status gracefully
        ok_bd, res_bd = ws_engine.execute_tool("lqi_run_build", {"target": "QuantumInfo.Demo"})
        check("lqi_run_build graceful check", ok_bd and "targets" in res_bd)

        lake_opt_results = [
            ws_engine.execute_tool("lqi_run_build", {"target": t})
            for t in ("--update QuantumInfo", "QuantumInfo -U", "-d ../other", "--dir=x", "-f QuantumInfo/Demo.lean", "QuantumInfo -o out.json", "-R", "QuantumInfo/Demo.lean", "a;b")
        ]
        check(
            "lqi_run_build rejects Lake options and paths as targets",
            all((not ok_t) and r_t.get("error") == "invalid_build_target" for ok_t, r_t in lake_opt_results),
            str([r_t.get("error") for _, r_t in lake_opt_results]),
        )
        check(
            "build target allowlist accepts library, module, +module and facet targets",
            all(SAFE_TARGET_TOKEN_RX.match(t) for t in ("QuantumInfo", "QuantumInfo.Finite.Entropy.SSA", "+QuantumInfo.Demo", "QuantumInfo:olean", "ClassicalInfo.Prob'"))
            and not any(SAFE_TARGET_TOKEN_RX.match(t) for t in ("-U", "--update", "a..b", ".a", "a/b", "a:-x", "")),
        )
        check(
            "trailing-dot/space segments and Windows device names are refused",
            all(
                resolve_repo_path(ws, ref, for_write=True)[2] == "invalid_path_segment"
                for ref in (
                    ".lake./packages/mathlib/Mathlib/Order/Basic.lean",
                    ".git./hooks/x.lean",
                    "QuantumInfo./Demo.lean",
                    "QuantumInfo /Demo.lean",
                    "QuantumInfo/Demo.lean.",
                    "QuantumInfo/CON.lean",
                    "QuantumInfo/nul.lean",
                    "QuantumInfo/Com1.x.lean",
                )
            ),
            str([resolve_repo_path(ws, r, for_write=True)[2] for r in (".lake./packages/x.lean", "QuantumInfo/CON.lean")]),
        )
        (ws / ".lake" / "packages").mkdir(parents=True, exist_ok=True)
        try:
            (ws / "deps").symlink_to(ws / ".lake", target_is_directory=True)
            have_link = True
        except (OSError, NotImplementedError):
            have_link = False  # Windows without symlink privilege: covered by the segment checks above
        if have_link:
            ok_ln, res_ln = ws_engine.execute_tool("lqi_write_module", {"path": "deps/packages/Evil.lean", "mode": "create", "content": "-- x\n"})
            check(
                "an in-repo symlink into .lake is refused after resolution",
                (not ok_ln) and res_ln.get("error") == "protected_directory_forbidden" and not (ws / ".lake" / "packages" / "Evil.lean").exists(),
                str(res_ln),
            )
            (ws / "deps").unlink()
        shutil.rmtree(ws / ".lake", ignore_errors=True)
        check(
            "module paths starting with '-' are refused (never passed to lean as options)",
            all(resolve_repo_path(ws, ref)[2] == "invalid_path_characters" for ref in ("-o.lean", "QuantumInfo/-DmaxHeartbeats=0.lean", "-Foo.Bar")),
        )

        # Redaction check on lqi://toolchain
        _, _, tc_txt = ws_engine.read_resource("lqi://toolchain")
        check("secret token redacted in lqi://toolchain", "test-secret-token-1234" not in tc_txt and "***REDACTED***" in tc_txt)
        tc_cfg = json.loads(tc_txt).get("mcp_config", {})
        abs_markers = [str(ws), str(ws.resolve()), str(Path.home())]
        check(
            "lqi://toolchain reports repo- or ~-relative paths only",
            tc_cfg.get("repo_root") == "."
            and not any(m in str(v) for v in tc_cfg.values() for m in abs_markers)
            and client_path(ws / "QuantumInfo" / "Demo.lean", ws) == "QuantumInfo/Demo.lean"
            and client_path(Path.home() / "x" / "config.json", ws) == "~/x/config.json",
            str(tc_cfg),
        )

        # Live Streamable HTTP + REST + OpenAPI + SSE + Security Guardrails on ephemeral port
        srv = LQIHTTPServer(("127.0.0.1", 0), ws_engine, sse_keepalive_seconds=1.0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            auth_hdr = {"Authorization": "Bearer test-secret-token-1234"}

            # Unauthenticated rejected when token set
            st_unauth, _, _ = _http_call(port, "GET", "/api/v1/status")
            check("HTTP auth rejects missing Bearer token (401)", st_unauth == 401)

            st_wrong, _, _ = _http_call(port, "GET", "/api/v1/status", headers={"Authorization": "Bearer wrong-token"})
            check("HTTP auth rejects wrong Bearer token (401)", st_wrong == 401)

            st_unauth_ag, _, _ = _http_call(port, "GET", "/.well-known/agent.json")
            check("HTTP auth required for /.well-known/agent.json too (401)", st_unauth_ag == 401)

            st_unauth_w, _, _ = _http_call(
                port, "POST", "/api/v1/write", body={"path": "QuantumInfo/Evil.lean", "content": "-- x\n"}
            )
            check(
                "HTTP auth blocks unauthenticated loopback write (401)",
                st_unauth_w == 401 and not (ws / "QuantumInfo" / "Evil.lean").exists(),
            )

            # Browser Origin rejected (403)
            st_orig, _, _ = _http_call(port, "GET", "/api/v1/status", headers={**auth_hdr, "Origin": "https://evil.example"})
            check("HTTP CSRF blocks Origin header (403)", st_orig == 403)

            # DNS rebinding: a foreign Host header is rejected even with a valid token
            st_host, _, txt_host = _http_call(port, "GET", "/api/v1/status", headers={**auth_hdr, "Host": f"rebind.example:{port}"})
            check("HTTP rejects foreign Host header (403 invalid_host)", st_host == 403 and "invalid_host" in txt_host)

            st_lh, _, _ = _http_call(port, "GET", "/api/v1/status", headers={**auth_hdr, "Host": f"localhost:{port}"})
            check("HTTP accepts Host localhost:<port>", st_lh == 200)

            ws_engine.config["agent_allowed_hosts"] = ["proxy.example"]
            st_px, _, _ = _http_call(port, "GET", "/api/v1/status", headers={**auth_hdr, "Host": "proxy.example"})
            ws_engine.config["agent_allowed_hosts"] = []
            check("HTTP accepts Host listed in agent_allowed_hosts", st_px == 200)

            st_rxh, _, txt_rxh = _http_call(
                port, "GET", "/api/v1/declarations?regex=true&query=" + urllib.parse.quote("(" * 300), headers=auth_hdr
            )
            check("HTTP declarations rejects over-long regex (400)", st_rxh == 400 and "regex_too_long" in txt_rxh)

            # Discovery, OpenAPI, Status, Cache-Control: no-store
            st_ag, hdr_ag, txt_ag = _http_call(port, "GET", "/.well-known/agent.json", headers=auth_hdr)
            check("GET /.well-known/agent.json (200 + no-store)", st_ag == 200 and hdr_ag.get("cache-control") == "no-store" and "Lean-QuantumInfo" in txt_ag)

            st_oa, _, txt_oa = _http_call(port, "GET", "/openapi.json", headers=auth_hdr)
            check("GET /openapi.json (3.1.0)", st_oa == 200 and json.loads(txt_oa).get("openapi") == "3.1.0")

            st_st, _, txt_st = _http_call(port, "GET", "/api/v1/status", headers=auth_hdr)
            check("GET /api/v1/status", st_st == 200 and json.loads(txt_st).get("ok") is True)

            st_ba, _, txt_ba = _http_call(port, "POST", "/api/v1/tool/lqi_list_modules", body={"limit": "abc"}, headers=auth_hdr)
            check("HTTP tool call with a bad argument answers 400 invalid_argument", st_ba == 400 and "invalid_argument" in txt_ba, txt_ba[:200])

            def _raise_overview() -> Any:
                raise RuntimeError("selftest-induced failure")

            ws_engine.tool_overview = _raise_overview  # type: ignore[method-assign]
            LOG.disabled = True
            try:
                st_500, _, txt_500 = _http_call(port, "GET", "/api/v1/status", headers=auth_hdr)
            finally:
                LOG.disabled = False
                del ws_engine.tool_overview
            check("HTTP handler exception answers 500 JSON instead of dropping the connection", st_500 == 500 and "internal_error" in txt_500, f"{st_500} {txt_500[:200]}")
            st_after, _, _ = _http_call(port, "GET", "/api/v1/status", headers=auth_hdr)
            check("HTTP server keeps serving after a handler exception", st_after == 200)

            # Streamable HTTP /mcp initialize + tools/call
            st_m1, _, txt_m1 = _http_call(
                port,
                "POST",
                "/mcp",
                body={"jsonrpc": "2.0", "id": 10, "method": "initialize", "params": {"protocolVersion": "2026-01-26"}},
                headers=auth_hdr,
            )
            check("POST /mcp initialize", st_m1 == 200 and json.loads(txt_m1)["result"]["protocolVersion"] == "2026-01-26")

            st_m2, _, txt_m2 = _http_call(
                port,
                "POST",
                "/mcp",
                body={"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "lqi_overview", "arguments": {}}},
                headers=auth_hdr,
            )
            m2_j = json.loads(txt_m2)
            check("POST /mcp tools/call structuredContent", st_m2 == 200 and m2_j["result"]["structuredContent"]["ok"] is True)

            # Live SSE endpoint
            st_sse, hdr_sse, txt_sse = _http_call(port, "GET", "/api/v1/events?once=1", headers=auth_hdr)
            check("GET /api/v1/events SSE", st_sse == 200 and "text/event-stream" in hdr_sse.get("content-type", "") and "event: connected" in txt_sse)

            held = [ws_engine.events.subscribe() for _ in range(MAX_SSE_SUBSCRIBERS)]
            try:
                st_cap, _, txt_cap = _http_call(port, "GET", "/api/v1/events?once=1", headers=auth_hdr)
            finally:
                for hq in held:
                    if hq is not None:
                        ws_engine.events.unsubscribe(hq)
            check("SSE streams are capped (503 too_many_sse_streams)", st_cap == 503 and "too_many_sse_streams" in txt_cap, f"{st_cap} {txt_cap[:200]}")

            # An idle client is disconnected after the socket timeout instead of holding a thread forever.
            saved_timeout = LQIRequestHandler.timeout
            LQIRequestHandler.timeout = 1.0
            idle_sock = socket.create_connection(("127.0.0.1", port), timeout=10.0)
            try:
                t_idle = time.monotonic()
                try:
                    idle_eof = idle_sock.recv(1) == b""
                except OSError:
                    idle_eof = True
                idle_elapsed = time.monotonic() - t_idle
            finally:
                LQIRequestHandler.timeout = saved_timeout
                idle_sock.close()
            check(
                f"HTTP handler sets a socket timeout ({HTTP_SOCKET_TIMEOUT_SECONDS:g}s) that drops idle connections",
                LQIRequestHandler.timeout == HTTP_SOCKET_TIMEOUT_SECONDS and idle_eof and idle_elapsed < 9.0,
                f"eof={idle_eof} after {idle_elapsed:.1f}s",
            )

            # Identity challenge: no token needed, proof is HMAC(token, nonce + server address)
            nonce = "selftest-nonce-0123456789"
            st_id, _, txt_id = _http_call(port, "GET", f"/api/v1/identity?nonce={nonce}")
            check(
                "GET /api/v1/identity returns token-bound proof without auth",
                st_id == 200
                and json.loads(txt_id).get("proof") == identity_proof("test-secret-token-1234", nonce, f"127.0.0.1:{port}"),
            )
            st_idb, _, _ = _http_call(port, "GET", "/api/v1/identity?nonce=short")
            check("GET /api/v1/identity rejects malformed nonce (400)", st_idb == 400)

            # Stdio -> HTTP proxy: verified forwarding, and fail closed on every error
            base = f"http://127.0.0.1:{port}"
            ping_line = json.dumps({"jsonrpc": "2.0", "id": 77, "method": "ping", "params": {}})
            px_ok = proxy_to_http_mcp(ping_line, base_url=base, token="test-secret-token-1234")
            check(
                "proxy forwards to verified server",
                bool(px_ok) and px_ok[0] == 200 and json.loads(px_ok[1]).get("result") == {},
                str(px_ok),
            )
            # A squatter on another loopback address (e.g. [::1]:<port> reached via "localhost")
            # that relays the identity challenge to the real server must neither pass nor see the token.
            relay_seen: List[bytes] = []
            relay_lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            relay_lsock.bind(("127.0.0.1", 0))
            relay_lsock.listen(4)
            relay_port = relay_lsock.getsockname()[1]

            def _relay_pipe(src: socket.socket, dst: socket.socket, record: bool) -> None:
                try:
                    while True:
                        chunk = src.recv(65536)
                        if not chunk:
                            break
                        if record:
                            relay_seen.append(chunk)
                        dst.sendall(chunk)
                except OSError:
                    pass
                finally:
                    for s_ in (src, dst):
                        try:
                            s_.close()
                        except OSError:
                            pass

            def _relay_accept() -> None:
                try:
                    while True:
                        client_s, _ = relay_lsock.accept()
                        upstream_s = socket.create_connection(("127.0.0.1", port))
                        threading.Thread(target=_relay_pipe, args=(client_s, upstream_s, True), daemon=True).start()
                        threading.Thread(target=_relay_pipe, args=(upstream_s, client_s, False), daemon=True).start()
                except OSError:
                    pass

            threading.Thread(target=_relay_accept, daemon=True).start()
            px_relay = proxy_to_http_mcp(ping_line, base_url=f"http://127.0.0.1:{relay_port}", token="test-secret-token-1234")
            relay_lsock.close()
            px_relay_j = json.loads(px_relay[1]) if px_relay and px_relay[1] else {}
            check(
                "proxy refuses a relaying squatter and never sends it the token",
                "identity" in str(px_relay_j.get("error", {}).get("message", ""))
                and b"test-secret-token-1234" not in b"".join(relay_seen),
                str(px_relay)[:300],
            )

            px_bad = proxy_to_http_mcp(ping_line, base_url=base, token="not-the-server-token")
            px_bad_j = json.loads(px_bad[1]) if px_bad and px_bad[1] else {}
            check(
                "proxy refuses server that fails identity check (JSON-RPC error, no local fallback)",
                px_bad_j.get("id") == 77 and "identity" in str(px_bad_j.get("error", {}).get("message", "")),
                str(px_bad),
            )
            px_clear = proxy_to_http_mcp(ping_line, base_url="http://192.0.2.10:18438", token="x" * 20)
            check(
                "proxy refuses plain http:// to a non-loopback host",
                bool(px_clear) and "https" in json.loads(px_clear[1])["error"]["message"],
            )
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as free_sock:
                free_sock.bind(("127.0.0.1", 0))
                dead_port = free_sock.getsockname()[1]
            px_dead = proxy_to_http_mcp(ping_line, base_url=f"http://127.0.0.1:{dead_port}", token="x" * 20)
            check(
                "proxy fails closed when the server is unreachable",
                bool(px_dead) and json.loads(px_dead[1]).get("error", {}).get("code") == PROXY_ERROR_CODE,
            )
            notif_line = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
            px_notif = proxy_to_http_mcp(notif_line, base_url=f"http://127.0.0.1:{dead_port}", token="x" * 20)
            check("proxy sends no reply for a failed notification", bool(px_notif) and px_notif[1] == "")

            # A second server must not be able to bind the same port (no SO_REUSEADDR hijack on Windows)
            try:
                squatter = LQIHTTPServer(("127.0.0.1", port), ws_engine)
                squatter.server_close()
                squat_blocked = False
            except OSError:
                squat_blocked = True
            check("second server cannot bind the live port", squat_blocked)

            # Master kill switch
            ws_engine.config["agent_mcp_enabled"] = False
            st_off, _, _ = _http_call(port, "POST", "/mcp", body={"jsonrpc": "2.0", "id": 12, "method": "ping"}, headers=auth_hdr)
            check("Master kill switch returns 503", st_off == 503)
        finally:
            srv.shutdown()
            srv.server_close()

    # 3. HTTP trust model: writes off by default in --http mode, token always provisioned
    with tempfile.TemporaryDirectory(prefix="lqi_selftest_auth_") as tmp_auth:
        auth_dir = Path(tmp_auth)
        saved_env = {k: os.environ.pop(k) for k in ("LQI_ALLOW_WRITES", "LQI_ALLOW_EXEC", "LQI_MCP_TOKEN", "LQI_MCP_TOKEN_FILE") if k in os.environ}
        try:
            empty_cfg_path = auth_dir / "empty" / "config.json"
            http_cfg = load_runtime_config(config_path=empty_cfg_path, overrides={"repo_root": str(repo_root)}, http_mode=True)
            check("--http mode defaults agent_allow_writes to false", http_cfg["agent_allow_writes"] is False)
            stdio_cfg = load_runtime_config(config_path=empty_cfg_path, overrides={"repo_root": str(repo_root)})
            check("stdio mode keeps agent_allow_writes default true", stdio_cfg["agent_allow_writes"] is True)

            explicit_cfg_path = auth_dir / "explicit" / "config.json"
            explicit_cfg_path.parent.mkdir(parents=True)
            explicit_cfg_path.write_text(json.dumps({"agent_allow_writes": True}), encoding="utf-8")
            explicit_cfg = load_runtime_config(config_path=explicit_cfg_path, overrides={"repo_root": str(repo_root)}, http_mode=True)
            check("--http mode honours explicit agent_allow_writes=true", explicit_cfg["agent_allow_writes"] is True)
            check("agent_allow_exec defaults to true", http_cfg["agent_allow_exec"] is True and stdio_cfg["agent_allow_exec"] is True)
            noexec_cfg_path = auth_dir / "noexec" / "config.json"
            noexec_cfg_path.parent.mkdir(parents=True)
            noexec_cfg_path.write_text(json.dumps({"agent_allow_exec": False}), encoding="utf-8")
            check("config agent_allow_exec=false is honoured", load_runtime_config(config_path=noexec_cfg_path)["agent_allow_exec"] is False)

            source, tok_file = ensure_http_token(http_cfg)
            tok_path = Path(tok_file)
            generated = str(http_cfg.get("agent_remote_token", ""))
            check(
                "HTTP token generated and saved next to config",
                source == "generated" and len(generated) >= 32 and tok_path.parent == empty_cfg_path.parent
                and read_token_file(tok_path) == generated,
            )
            if os.name != "nt":
                check("HTTP token file is owner-only (0600)", (tok_path.stat().st_mode & 0o777) == 0o600)
            reload_cfg = load_runtime_config(config_path=empty_cfg_path, overrides={"repo_root": str(repo_root)}, http_mode=True)
            check("HTTP token file reused on restart", reload_cfg["agent_remote_token"] == generated)

            custom_tok = auth_dir / "custom-token"
            write_token_file(custom_tok, "custom-file-token-value-0123456789")
            tf_cfg = load_runtime_config(
                config_path=empty_cfg_path,
                overrides={"repo_root": str(repo_root), "agent_remote_token_file": str(custom_tok)},
                http_mode=True,
            )
            check("--token-file supplies the HTTP token", tf_cfg["agent_remote_token"] == "custom-file-token-value-0123456789")

            check(
                "loopback detection for bind/proxy hosts",
                all(is_loopback_host(h) for h in ("127.0.0.1", "127.0.0.2", "localhost", "::1", "[::1]"))
                and not any(is_loopback_host(h) for h in ("0.0.0.0", "192.0.2.1", "example.com", "", "::")),
            )
            cli_env = dict(os.environ, LQI_CONFIG_PATH=str(empty_cfg_path))
            cli_env.pop("LQI_MCP_ALLOW_REMOTE_BIND", None)
            cli_tok = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--http", "--token", "x"],
                capture_output=True, timeout=60, env=cli_env,
            )
            check("CLI rejects --token (secret in process list)", cli_tok.returncode == 2 and b"--token was removed" in cli_tok.stderr)
            cli_bind = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--http", "--host", "0.0.0.0", "--port", "0"],
                capture_output=True, timeout=60, env=cli_env,
            )
            check("CLI refuses non-loopback bind without --allow-remote-bind", cli_bind.returncode == 2 and b"refusing to bind" in cli_bind.stderr)
            check(
                "proxy URL policy (https required off-loopback)",
                validate_proxy_url("http://127.0.0.1:18438") is None
                and validate_proxy_url("https://lqi.example") is None
                and validate_proxy_url("http://lqi.example:18438") is not None
                and validate_proxy_url("ftp://127.0.0.1") is not None,
            )

            # Client configs: launch with the running interpreter, never a bare python3 on Windows
            check(
                "stdio launch command uses the running interpreter (py -3 / python3 fallback)",
                stdio_launch_command("s.py", executable="/opt/py/bin/python", platform="linux") == ("/opt/py/bin/python", ["s.py"])
                and stdio_launch_command("s.py", executable="", platform="win32") == ("py", ["-3", "s.py"])
                and stdio_launch_command("s.py", executable="", platform="darwin") == ("python3", ["s.py"]),
            )
            pc_stdio = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--print-config", "claude"],
                capture_output=True, timeout=60, env=cli_env,
            )
            pc_http = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--print-config", "cursor"],
                capture_output=True, timeout=60, env=cli_env,
            )
            try:
                pc_stdio_srv = json.loads(pc_stdio.stdout.decode("utf-8"))["mcpServers"]["lean-quantum-info"]
                pc_http_srv = json.loads(pc_http.stdout.decode("utf-8"))["mcpServers"]["lean-quantum-info"]
            except Exception:
                pc_stdio_srv, pc_http_srv = {}, {}
            check(
                "--print-config claude launches sys.executable, not python3",
                pc_stdio_srv.get("command") == sys.executable
                and Path(pc_stdio_srv.get("args", [""])[-1]).resolve() == Path(__file__).resolve(),
                str(pc_stdio_srv),
            )
            check(
                "--print-config cursor carries an Authorization header placeholder",
                str(pc_http_srv.get("headers", {}).get("Authorization", "")).startswith("Bearer <"),
                str(pc_http_srv),
            )

            # Per-OS config directory, with the old ~/.config location kept when it already exists
            fake_home = auth_dir / "home"
            fake_appdata = auth_dir / "appdata"
            win_dir = platform_config_dir("win32", {"APPDATA": str(fake_appdata)}, fake_home)
            mac_dir = platform_config_dir("darwin", {}, fake_home)
            lin_dir = platform_config_dir("linux", {}, fake_home)
            xdg_dir = platform_config_dir("linux", {"XDG_CONFIG_HOME": str(auth_dir / "xdg")}, fake_home)
            (fake_home / ".config" / APP_DIR_NAME).mkdir(parents=True)
            win_legacy = platform_config_dir("win32", {"APPDATA": str(fake_appdata)}, fake_home)
            (fake_appdata / APP_DIR_NAME).mkdir(parents=True)
            win_both = platform_config_dir("win32", {"APPDATA": str(fake_appdata)}, fake_home)
            check(
                "config dir per OS (APPDATA / Application Support / XDG) with legacy fallback",
                win_dir == fake_appdata / APP_DIR_NAME
                and mac_dir == fake_home / "Library" / "Application Support" / APP_DIR_NAME
                and lin_dir == fake_home / ".config" / APP_DIR_NAME
                and xdg_dir == auth_dir / "xdg" / APP_DIR_NAME
                and win_legacy == fake_home / ".config" / APP_DIR_NAME
                and win_both == fake_appdata / APP_DIR_NAME,
            )

            # A server whose engine somehow has no token must fail closed, even for loopback clients.
            no_tok_cfg = dict(http_cfg)
            no_tok_cfg["agent_remote_token"] = ""
            srv2 = LQIHTTPServer(("127.0.0.1", 0), LQIEngine(no_tok_cfg), sse_keepalive_seconds=1.0)
            port2 = srv2.server_address[1]
            t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
            t2.start()
            try:
                st_nt, _, txt_nt = _http_call(port2, "GET", "/api/v1/status")
                check("HTTP without configured token fails closed (503)", st_nt == 503 and "auth_not_configured" in txt_nt)
            finally:
                srv2.shutdown()
                srv2.server_close()
        finally:
            os.environ.update(saved_env)

    if failures:
        print(f"\nSelf-test FAILED ({len(failures)} failures): {', '.join(failures)}")
        return 1
    print("\nAll self-test checks PASSED (zero real repo or user config mutations).")
    return 0


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def main() -> None:
    configure_stdio_utf8()
    parser = argparse.ArgumentParser(
        description="Lean-QuantumInfo AI-Native MCP, Streamable HTTP, REST, OpenAPI 3.1 & SSE Server"
    )
    parser.add_argument("--http", action="store_true", help="Run Streamable HTTP MCP + REST + OpenAPI + SSE server")
    parser.add_argument("--host", default=os.environ.get("LQI_MCP_HOST", DEFAULT_HOST), help=f"Bind host (default {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=int(os.environ.get("LQI_MCP_PORT", str(DEFAULT_PORT))), help=f"Bind port (default {DEFAULT_PORT})")
    parser.add_argument("--repo", default=None, help="Override repository root path")
    # --token was removed: command-line arguments are visible to every local user in the process list.
    parser.add_argument("--token", default=None, help=argparse.SUPPRESS)
    parser.add_argument(
        "--token-file",
        default=None,
        help="File holding the HTTP bearer token (default: http-token next to config.json, e.g. ~/.config/lean-quantum-info/http-token "
        "or %%APPDATA%%\\lean-quantum-info\\http-token; created owner-only if missing). Or set LQI_MCP_TOKEN.",
    )
    parser.add_argument(
        "--allow-remote-bind",
        action="store_true",
        help="Allow --host to be a non-loopback address. The server speaks plain HTTP: only use this behind a TLS-terminating proxy.",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="Disable write, check and build tools (sets agent_allow_writes=false and agent_allow_exec=false)",
    )
    parser.add_argument(
        "--allow-writes",
        action="store_true",
        help="Enable write/build tools in --http mode, where they are off by default (write + check runs arbitrary Lean code)",
    )
    parser.add_argument(
        "--print-config",
        choices=["http", "stdio", "claude", "cursor", "antigravity", "codex", "vscode"],
        help="Print ready-to-paste MCP client configuration JSON and exit",
    )
    parser.add_argument("--self-test", action="store_true", help="Run isolated self-test suite without mutating repo files")
    parser.add_argument(
        "--log-level",
        type=str.upper,
        choices=LOG_LEVELS,
        default=(os.environ.get("LQI_MCP_LOG_LEVEL", "") or "WARNING").upper(),
        help="stderr log level (default WARNING, or LQI_MCP_LOG_LEVEL). INFO logs HTTP requests and every write/stub/build call.",
    )
    args = parser.parse_args()
    logging.basicConfig(
        stream=sys.stderr,
        level=getattr(logging, args.log_level if args.log_level in LOG_LEVELS else "WARNING"),
        format=f"[{SERVER_NAME}] %(asctime)s %(levelname)s %(message)s",
    )

    if args.print_config:
        print_client_config(args.print_config, host=args.host, port=args.port)
        return

    overrides: Dict[str, Any] = {}
    if args.repo:
        overrides["repo_root"] = args.repo
    if args.token is not None:
        parser.error(
            "--token was removed because command-line arguments are visible to other users in the process list; "
            "set LQI_MCP_TOKEN, put the token in a file and pass --token-file PATH, or let --http generate one"
        )
    if args.token_file:
        overrides["agent_remote_token_file"] = str(Path(args.token_file).expanduser())
    if args.http and not is_loopback_host(args.host):
        remote_ok = args.allow_remote_bind or _parse_bool(os.environ.get("LQI_MCP_ALLOW_REMOTE_BIND", ""), False)
        if not remote_ok:
            parser.error(
                f"refusing to bind non-loopback host '{args.host}': the server speaks plain HTTP. Put a TLS-terminating "
                "reverse proxy in front and pass --allow-remote-bind (or LQI_MCP_ALLOW_REMOTE_BIND=1) to confirm"
            )
        sys.stderr.write(
            f"[{SERVER_NAME}] WARNING: binding non-loopback host {args.host} over plain HTTP; make sure TLS terminates "
            "in front of this server and add its public name to agent_allowed_hosts / LQI_MCP_ALLOWED_HOSTS.\n"
        )
    if args.read_only and args.allow_writes:
        parser.error("--read-only and --allow-writes are mutually exclusive")
    if args.read_only:
        overrides["agent_allow_writes"] = False
        overrides["agent_allow_exec"] = False
    elif args.allow_writes:
        overrides["agent_allow_writes"] = True

    cfg = load_runtime_config(overrides=overrides, http_mode=bool(args.http))
    repo_root = Path(cfg["repo_root"]).resolve()

    if args.self_test:
        sys.exit(run_self_test(repo_root))

    engine = LQIEngine(cfg)
    if args.http:
        sys.exit(serve_http(engine, args.host, args.port))
    sys.exit(serve_stdio(engine))


if __name__ == "__main__":
    main()
