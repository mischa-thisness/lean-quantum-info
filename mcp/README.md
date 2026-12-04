# MCP & AI Agent Integration (`lean-quantum-info` v1.0.0)

`lean-quantum-info` ships with a **zero-dependency, Python 3.11+ stdlib AI-native MCP server** (`mcp/lean_quantum_info_mcp.py`) exposing full READ, epistemic audit, safe sandboxed WRITE, theorem-stub generation, and Lean 4 / Lake verification control over the library:

- **Stdio MCP (Default · Zero Dependencies):** `python3 mcp/lean_quantum_info_mcp.py` (macOS / Windows / Linux, zero pip installs; optional transparent proxy when `LQI_MCP_URL` is set)
- **Streamable HTTP MCP (`--http --port 18438`):** `POST http://127.0.0.1:18438/mcp` (MCP JSON-RPC 2.0, protocol versions `2024-11-05` through `2026-01-26`)
- **Local REST API v1 + OpenAPI 3.1:** `GET http://127.0.0.1:18438/openapi.json` & `/api/v1/*`
- **Live Server-Sent Events (SSE):** `GET http://127.0.0.1:18438/api/v1/events`
- **Agent Discovery Manifest:** `GET http://127.0.0.1:18438/.well-known/agent.json`

---

## 1-Step Client Setup

### Option A — Streamable HTTP MCP (Multi-Agent / Shared Local Server)

Start the local loopback daemon:
```bash
python3 mcp/lean_quantum_info_mcp.py --http --port 18438
```

HTTP mode always requires a bearer token, also for clients on `127.0.0.1`. If neither `LQI_MCP_TOKEN` nor a token file is configured, the server generates a random token on first start, saves it as `http-token` (owner-only) in the per-OS config directory (`~/.config/lean-quantum-info/` on Linux, `%APPDATA%\lean-quantum-info\` on Windows, `~/Library/Application Support/lean-quantum-info/` on macOS) and reuses it on later starts. Write and build tools are **off by default** in HTTP mode: pass `--allow-writes` (or set `LQI_ALLOW_WRITES=1`) only if every client that can reach the port is trusted, because writing a `.lean` file and then checking or building it runs arbitrary code as your user.

Connect from **Antigravity, Cursor, Claude Code, Codex, Windsurf, or OpenAI Agents SDK** (replace `<token>` with the token file's contents):
```json
{
  "mcpServers": {
    "lean-quantum-info": {
      "url": "http://127.0.0.1:18438/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

**VS Code (`.vscode/mcp.json`)** prompts for the token once:
```json
{
  "inputs": [
    { "type": "promptString", "id": "lqi-mcp-token", "description": "lean-quantum-info HTTP bearer token", "password": true }
  ],
  "servers": {
    "lean-quantum-info": {
      "type": "http",
      "url": "http://127.0.0.1:18438/mcp",
      "headers": { "Authorization": "Bearer ${input:lqi-mcp-token}" }
    }
  }
}
```

The stdio entry point can also forward to a running HTTP server: set `LQI_MCP_URL=http://127.0.0.1:18438` and it sends `LQI_MCP_TOKEN`, or else the token from the token file. Before sending the token it asks the server to prove it holds the same token (`GET /api/v1/identity`), so a process squatting the port cannot harvest it. `LQI_MCP_URL` must use `https://` unless it points at a loopback address. Any proxy failure (unreachable server, failed identity check, HTTP error, timeout of `LQI_MCP_PROXY_TIMEOUT`, default 1860 s) is returned to the client as a JSON-RPC error; the request is never re-run on the local engine.

Supply the token through `LQI_MCP_TOKEN`, a token file (`--token-file PATH` / `LQI_MCP_TOKEN_FILE`) or the config file. The old `--token` flag is rejected because command-line arguments are visible to other users in the process list.

#### Remote access

`--host` (or `LQI_MCP_HOST`) set to a non-loopback address is refused unless you also pass `--allow-remote-bind` (or `LQI_MCP_ALLOW_REMOTE_BIND=1`). The server only speaks plain HTTP, so terminate TLS in a reverse proxy in front of it, keep the bearer token, and add the public host name to `agent_allowed_hosts` / `LQI_MCP_ALLOWED_HOSTS`. A localhost reverse proxy (`tailscale serve`, `ssh -L/-R`, a tunnel) needs no remote bind, only the allowed-hosts entry.

### Option B — Stdio MCP (Recommended · Claude Desktop / Zero-Daemon On-Demand)

Works out-of-the-box with zero background daemon and zero pip dependencies:
```json
{
  "mcpServers": {
    "lean-quantum-info": {
      "command": "python3",
      "args": ["/absolute/path/to/lean-quantum-info/mcp/lean_quantum_info_mcp.py"]
    }
  }
}
```

Use the absolute path of your Python interpreter or `python3` on macOS/Linux; on Windows use `python` or `py` with `"args": ["-3", ...]` (`python3` usually does not exist there). `--print-config stdio` fills in the interpreter that runs it.

**CLI Config Generator:**
```bash
python3 mcp/lean_quantum_info_mcp.py --print-config http
python3 mcp/lean_quantum_info_mcp.py --print-config stdio
python3 mcp/lean_quantum_info_mcp.py --print-config claude
python3 mcp/lean_quantum_info_mcp.py --print-config cursor
python3 mcp/lean_quantum_info_mcp.py --print-config antigravity
python3 mcp/lean_quantum_info_mcp.py --print-config codex
python3 mcp/lean_quantum_info_mcp.py --print-config vscode
```

---

## MCP Capabilities

### 12 Tools (with MCP Annotations & `structuredContent`)

| Tool | Read-Only | What It Does |
|---|---|---|
| `lqi_overview` | Yes | Repo toolchain (`v4.32.2`), Mathlib pin, module/line/declaration/sorry/axiom totals across `QuantumInfo`/`ClassicalInfo`/`StatMech`, PhysProof 5-module closure summary, and local Lake readiness |
| `lqi_list_modules` | Yes | List Lean modules filtered by `library`, `prefix`, or `only_with_sorrys`, sorted by `module`, `lines`, `declarations`, or `sorrys` |
| `lqi_search_declarations` | Yes | Search `theorem`, `lemma`, `def`, `irreducible_def`, `structure`, `class`, `instance`, `abbrev`, `axiom`, `inductive`, and `opaque` declarations by substring or regex with namespace, signature, docstring, and sorry flag |
| `lqi_read_module` | Yes | Read a module by dot name (e.g. `QuantumInfo.Finite.MState`) or relative `.lean` path, sliced by line range or extracted by exact `declaration` name |
| `lqi_audit_sorrys_and_axioms` | Yes | Comment-aware **lexical** scan of `sorry`, `admit`, `stop`, `axiom`, `sorryAx`, `native_decide` / `decide +native`, `ofReduceBool` / `trustCompiler`, `unsafe` declarations, `implemented_by`, `extern`, `opaque`, `#exit`, and kernel-bypass options (attribute-prefixed and indented declarations included; `sorry_count` counts occurrences, `sorry_lines` lines). It reads source text only, so it cannot see `sorry` reached through other declarations or tell whether a file compiles: use `lqi_check_module(print_axioms=true)` for Lean's own answer |
| `lqi_import_graph` | Yes | Compute direct & transitive local imports, reverse dependents, cycle detection, and optional Mermaid `flowchart LR` rendering |
| `lqi_check_module` | No (runs Lean) | Run `lake env lean <file>` when Lake and toolchain cache are available, returning structured `file:line:col` diagnostics (or clean toolchain readiness status). `ok` is true only if the file compiled and no declaration uses `sorry`; `print_axioms: true` also runs `#print axioms` on every named declaration (in a temporary copy) and reports `sorry_dependent_declarations` and `nonstandard_axioms`, including dependencies through other modules; `extra_args` come from a fixed allowlist (no `debug.*` / `warn.*`) and set `trust_degraded` |
| `lqi_write_module` | No | Safely create, overwrite, or surgically edit (`replace_text` / `replace_range`) a `.lean` module inside the repo sandbox with `dry_run` diff preview, automatic `.lqi-mcp-backups/` backup, and optional post-write Lean check (`verify_with_lean`; the result's `ok` / `isError` then follow the check). With `verify_with_lean`, `rollback_on_error` (default `true`) puts the previous contents back, or removes a newly created file, when Lean checked the file and it did not compile; the failed version is kept as `failed_edit_backup_path`. A `sorry` warning or a check that could not run never rolls back; pass `rollback_on_error: false` to keep a partial fix to a file that already fails |
| `lqi_append_theorem_stub` | No | Append a properly typed `theorem` or `lemma` stub ending in `sorry`, backing up the file first. Rejects duplicate names, statements or binders that span lines or contain `:=`, comments, `#` commands or command keywords, and (by a heuristic screen, not a proof) obvious vacuous statements such as `True`, `True ∧ True` or `a = a` |
| `lqi_list_backups` | Yes | List the byte-exact copies saved in `.lqi-mcp-backups/` before each write, stub, rollback or restore (newest first; optional `path` filter, `limit`), with stamp, size, SHA-256 and whether the file currently matches |
| `lqi_restore_backup` | No | Undo an edit: put a file back to a backup (`stamp` + `path` from `lqi_list_backups`), byte for byte, with `dry_run` diff preview. The current contents are backed up first, so a restore can be undone too |
| `lqi_run_build` | No | Trigger `lake build <target>` (including shortcut `target: "physproof_closure"`, which builds the `QuantumInfo.PhysProof` aggregator) with timeout, root-vs-cascade (`bad import`) error breakdown and `sorry_warnings` / `sorry_locations` parsed from Lake's log (`ok` follows the exit code; Lake summary lines are reported as `lake_meta_errors`) |

### 5 Live Resources (`resources/read`)
- `lqi://overview` — Live repository summary JSON
- `lqi://modules` — Complete module index with line/declaration/sorry/import counts
- `lqi://sorrys` — Full comment-aware lexical sorry/axiom scan JSON
- `lqi://history` — The last 200 entries of `.lqi-mcp-backups/audit.jsonl`: which client wrote, restored, stubbed or built what and when, with file hashes and outcome (never file contents)
- `lqi://toolchain` — `lean-toolchain`, `lakefile.lean` libraries, `lake-manifest.json` Mathlib pin, local `elan`/`lake` readiness, and secret-redacted MCP runtime config

### 3 Built-In Prompts (`prompts/get`)
- `explore-quantum-info` (`topic?`) — Map definitions, theorems, and import dependencies for any quantum information concept
- `discharge-sorry` (`module`, `declaration?`) — Step-by-step sorry-discharge loop respecting Lean 4.31/4.32 pitfalls without weakening theorem statements
- `epistemic-audit` (`scope?`) — PhysProof-grade epistemic soundness audit across the full repo or `physproof_closure`

---

## Local REST API v1, OpenAPI 3.1 & SSE

When running `--http --port 18438` (every request needs `Authorization: Bearer <token>`):

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/mcp` | Streamable HTTP MCP JSON-RPC 2.0 endpoint |
| `GET` | `/.well-known/agent.json` | Machine-readable agent discovery manifest |
| `GET` | `/openapi.json` | OpenAPI 3.1.0 schema |
| `GET` | `/api/v1/status` | Unified repository + server status |
| `GET` | `/api/v1/identity` | Token-bound identity challenge (`nonce` query param; no bearer token needed, returns only the server's socket address and `HMAC-SHA256(token, nonce + address)`) |
| `GET` | `/api/v1/overview` | `lqi_overview` |
| `GET` | `/api/v1/modules` | `lqi_list_modules` (query params: `library`, `prefix`, `only_with_sorrys`, `sort_by`, `limit`) |
| `GET` | `/api/v1/declarations` | `lqi_search_declarations` (query params: `query`, `kind`, `namespace`, `module`, `regex`, `limit`) |
| `GET` | `/api/v1/module` | `lqi_read_module` (query params: `module`, `start_line`, `end_line`, `declaration`) |
| `GET` | `/api/v1/audit` | `lqi_audit_sorrys_and_axioms` (query params: `module`, `include_escapes`, `physproof_closure_only`) |
| `GET` | `/api/v1/graph` | `lqi_import_graph` (query params: `module`, `include_external`, `format=json\|mermaid`) |
| `GET` | `/api/v1/toolchain` | `lqi://toolchain` |
| `GET` | `/api/v1/history` | `lqi://history` |
| `GET` | `/api/v1/events` | Real-time `text/event-stream` SSE feed (`connected`, `tool_call`, `module_written`, `module_rolled_back`, `module_restored`, `theorem_stub_appended`, `check_finished`, `build_finished`) |
| `POST` | `/api/v1/check` | `lqi_check_module` |
| `POST` | `/api/v1/write` | `lqi_write_module` |
| `POST` | `/api/v1/stub` | `lqi_append_theorem_stub` |
| `POST` | `/api/v1/build` | `lqi_run_build` |
| `POST` | `/api/v1/tool/<tool_name>` | Invoke any MCP tool directly over REST |

```bash
# Read the token the server generated (or use your own LQI_MCP_TOKEN); on Windows it is in %APPDATA%\lean-quantum-info\http-token
AUTH="Authorization: Bearer $(cat ~/.config/lean-quantum-info/http-token)"

# Inspect overview & toolchain status
curl -s -H "$AUTH" http://127.0.0.1:18438/api/v1/status

# Search for Strong Subadditivity theorems
curl -s -H "$AUTH" "http://127.0.0.1:18438/api/v1/declarations?query=SSA&kind=theorem"

# Run the lexical sorry/axiom scan of PhysProof's import closure
curl -s -H "$AUTH" "http://127.0.0.1:18438/api/v1/audit?physproof_closure_only=true"

# Preview a dry-run theorem stub without writing to disk (needs --allow-writes)
curl -s -X POST http://127.0.0.1:18438/api/v1/stub \
  -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"path":"QuantumInfo/Scratch/Demo.lean","name":"demo_bound","binders":"(n : Nat)","statement":"0 ≤ n","dry_run":true}'

# Subscribe to live SSE events
curl -N -H "$AUTH" http://127.0.0.1:18438/api/v1/events
```

---

## Configuration, Guardrails & Self-Test

Optional runtime config lives outside the repo in `config.json` in the per-OS config directory (`~/.config/lean-quantum-info/` on Linux, `%APPDATA%\lean-quantum-info\` on Windows, `~/Library/Application Support/lean-quantum-info/` on macOS). If `~/.config/lean-quantum-info/` already exists and the per-OS directory does not, the old location keeps being used. `LQI_CONFIG_PATH` overrides the file path. See [config.example.json](config.example.json); environment variables override individual settings:

| Setting | Env Override | Default | Purpose |
|---|---|---|---|
| `repo_root` | `LQI_REPO_ROOT` | Auto-detected | Repository root enforced by path sandbox |
| `agent_mcp_enabled` | `LQI_MCP_ENABLED` | `true` | Master kill switch (`false` returns `503` on HTTP / error on stdio) |
| `agent_allow_writes` | `LQI_ALLOW_WRITES` | `true` (stdio), `false` (`--http`) | Gate for `lqi_write_module`, `lqi_append_theorem_stub`, `lqi_run_build` (`--read-only` forces it off, `--allow-writes` forces it on) |
| `agent_allow_exec` | `LQI_ALLOW_EXEC` | `true` | Gate for every tool that starts Lean or Lake: `lqi_check_module`, `lqi_run_build` (which also needs writes) and `verify_with_lean`. Lean elaborates the lakefile and the target file, which can run code. `--read-only` forces it off |
| `agent_remote_token` | `LQI_MCP_TOKEN` | `""` | HTTP bearer secret. If empty, the token file is used; it is generated on the first `--http` start if missing |
| `agent_remote_token_file` | `LQI_MCP_TOKEN_FILE` | `http-token` next to `config.json` | File holding the HTTP bearer token (first non-empty line), written owner-only when generated |
| `agent_allowed_hosts` | `LQI_MCP_ALLOWED_HOSTS` (comma-separated) | `[]` | Extra `Host` header values to accept, e.g. a reverse proxy's name (`name` for any port, `name:port` for one). `127.0.0.1`, `localhost` and `[::1]` with the server's port are always accepted |
| `agent_audit_log` | `LQI_MCP_AUDIT_LOG` | `true` | Append one JSON line per `lqi_write_module` / `lqi_append_theorem_stub` / `lqi_restore_backup` / `lqi_run_build` call (time, client — `stdio`, `http <peer address>` or `local` —, tool, path or targets, outcome, SHA-256 of the whole file before and after, lines added/removed, backup path, restore source or rollback; never file contents) to `.lqi-mcp-backups/audit.jsonl`, which git ignores. Only written while writes are enabled |
| `lake_timeout_seconds` | — | `120` | Default timeout for `lake env lean` checks |

Logging goes to stderr (safe in stdio mode, where stdout carries the protocol). `--log-level` (or `LQI_MCP_LOG_LEVEL`) takes `DEBUG`, `INFO`, `WARNING` (default) or `ERROR`; `INFO` adds HTTP request lines and each audited call. Exceptions inside a tool are logged with their traceback and returned to the client as `isError` with `error: "internal_error"`; arguments of the wrong type (for example `"limit": "abc"`) return `error: "invalid_argument"` and do not stop the server.

Security guarantees:
- **Loopback bind by default** (`127.0.0.1:18438`); a non-loopback bind needs `--allow-remote-bind` and a TLS-terminating proxy in front. On Windows the port is bound with `SO_EXCLUSIVEADDRUSE` so another process cannot share it.
- **Fail-closed stdio proxy:** `LQI_MCP_URL` requires `https://` off-loopback, verifies the server with a token-bound challenge before sending the token, never follows redirects, and reports errors instead of silently running requests locally.
- **Mandatory bearer token:** every HTTP request, loopback included, must carry `Authorization: Bearer <token>`, compared in constant time. Other local users, containers and localhost reverse proxies (SSH forwarding, `tailscale serve`, tunnels) all arrive from `127.0.0.1`, so the client address is not trusted.
- **Writes off by default in HTTP mode:** writing a `.lean` file and then checking or building it executes arbitrary code (`#eval` runs during elaboration), so write access is opt-in.
- **Upgrading:** a server started without a token now generates one; update client configs with the `Authorization` header (`--print-config` shows where), and add `--allow-writes` if you relied on HTTP writes.
- **Browser CSRF & DNS-rebinding defense:** Any HTTP request carrying an `Origin:` header is rejected with `403 browser_origin_forbidden`, and a `Host` header that does not name this server is rejected with `403 invalid_host`; all responses send `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- **Strict Repository Path Sandbox:** Write tools reject `..` traversal, absolute paths, symlink escapes, non-`.lean` files, segments ending in `.` or a space, Windows device names, `.git/`, `.lake/` (also when reached through an in-repo symlink), and protected build files (`lakefile.lean`, `lake-manifest.json`, `lean-toolchain`).
- **Bounded connections:** each HTTP connection has a 30-second socket timeout, so an idle keep-alive or a client that stops sending releases its thread (a long `lake build` is not cut off: the timeout covers socket reads and writes, not tool run time). At most 16 SSE streams are open at once; more get `503 too_many_sse_streams`.
- **Bounded regex search:** `regex: true` patterns are limited to 256 characters and run in a child process with a 5-second timeout.
- **Automatic Secret Redaction:** `lqi://toolchain` and `/api/v1/toolchain` automatically redact configured tokens and show local paths repo-relative (`repo_root` is `.`) or `~`-relative, so the OS user name is not returned.
- **UTF-8 everywhere:** stdin, stdout and Lean/Lake/elan output are always handled as UTF-8, whatever the OS code page (on Windows Python otherwise uses cp1252 for pipes). A stdio line that is not valid UTF-8 gets a JSON-RPC parse error instead of stopping the server; undecodable bytes in Lean output are shown as U+FFFD. `PYTHONUTF8=1` is no longer needed.
- **Line endings preserved:** write tools edit on `\n`-normalised text and write the file back byte-exact with its own line ending (new files get LF), on every OS; `old_text` sent with CRLF still matches. Backups are byte-exact copies.

Verify everything end-to-end (isolated temp workspace, zero mutations to real `.lean` files or user config; on Windows use `python` or `py -3`):
```bash
python3 mcp/lean_quantum_info_mcp.py --self-test
```
