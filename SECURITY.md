# Security Policy

## Scope

This repository contains:
1. **Lean 4 formalization libraries** (`QuantumInfo`, `ClassicalInfo`, `StatMech`) on `leanprover/lean4:v4.32.2`. CI's `lean` job builds, and so kernel-checks, `QuantumInfo` (the default target, which includes the PhysProof closure), the `QuantumInfoTest` axiom guards and `ClassicalInfo`. `StatMech` and the modules in `QuantumInfo/Experimental.lean` do not compile yet and are not verified; theorems that depend on `sorry` are listed in `QuantumInfoTest/ClosureSorries.lean` (for the closure).
2. **A local AI-native MCP / Streamable HTTP / REST / SSE server** (`mcp/lean_quantum_info_mcp.py`) implemented strictly with Python 3.11+ standard library modules (zero external packages).

---

## Security Architecture of `mcp/lean_quantum_info_mcp.py`

The MCP and HTTP server enforces defense-in-depth by default:

- **Write + check = arbitrary code execution:** Lean runs `#eval` and `IO` actions while it elaborates a file. Anyone who can call `lqi_write_module` (or `lqi_append_theorem_stub`) and then `lqi_check_module` or `lqi_run_build` can run any program as the user who started the server. Treat write access to this server like shell access.
- **Loopback Default:** `--http` binds to `127.0.0.1` (`port 18438`). A non-loopback `--host` / `LQI_MCP_HOST` is refused unless `--allow-remote-bind` (`LQI_MCP_ALLOW_REMOTE_BIND=1`) is given; the server has no TLS of its own, so only do this behind a TLS-terminating reverse proxy. On Windows the listening socket uses `SO_EXCLUSIVEADDRUSE` (not `SO_REUSEADDR`), so another process cannot bind the same port and impersonate the server.
- **Token Hygiene:** The token is read from `LQI_MCP_TOKEN`, a token file or the config file, never from the command line (the former `--token` flag is rejected because the process list exposes arguments to other users).
- **Fail-Closed Stdio Proxy:** When `LQI_MCP_URL` is set, the stdio entry point refuses plain `http://` to non-loopback hosts, does not follow redirects or use environment HTTP proxies for loopback, and first checks the server's identity with a challenge (`GET /api/v1/identity?nonce=...` must return `HMAC-SHA256(token, nonce + server socket address)`) before it sends the bearer token. For a plain-`http://` loopback URL the proof must name the exact address the proxy connected to, and the token is sent on that same connection, so a process squatting another loopback address (for example `[::1]:<port>` when `localhost` is used) cannot relay the challenge to the real server. Every proxy failure is returned as a JSON-RPC error; requests are never silently executed by the local engine instead.
- **Mandatory Constant-Time Bearer Authentication:** Every HTTP request, including requests from `127.0.0.1`, must carry `Authorization: Bearer <token>`, verified via `hmac.compare_digest`. The client address is not trusted, because other local users, containers, WSL guests and localhost reverse proxies (SSH port forwarding, `tailscale serve`, tunnels, editor port forwarding) all arrive from loopback. If no token is configured (`LQI_MCP_TOKEN`, `agent_remote_token`, or a token file), the server generates one with `secrets.token_urlsafe(32)` on first start and saves it as `http-token` in the per-OS config directory (`~/.config/lean-quantum-info/`, `%APPDATA%\lean-quantum-info\` on Windows, `~/Library/Application Support/lean-quantum-info/` on macOS) with owner-only permissions (`LQI_MCP_TOKEN_FILE` / `agent_remote_token_file` change the location). A server with no token answers `503 auth_not_configured`.
- **Writes Off by Default over HTTP:** In `--http` mode `agent_allow_writes` defaults to `false`; enable it with `--allow-writes`, `LQI_ALLOW_WRITES=1` or `"agent_allow_writes": true` only when every holder of the token is trusted. Stdio mode keeps writes on by default, since only the launching client can talk to it.
- **Browser CSRF & DNS-Rebinding Protection:** Any request containing an `Origin:` header is immediately rejected with `403 browser_origin_forbidden`. Because browsers omit `Origin` on same-origin GETs, the `Host` header is also validated: only `127.0.0.1`, `localhost` and `[::1]` with the server's own port are accepted (`403 invalid_host` otherwise); a reverse proxy's public name must be listed in `agent_allowed_hosts` / `LQI_MCP_ALLOWED_HOSTS`. Web pages cannot learn the bearer token, so cross-site requests fail authentication as well. All responses include `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- **Bounded Regex Search:** `lqi_search_declarations` with `regex: true` accepts patterns of at most 256 characters and matches them in a separate Python process that is killed after 5 seconds, so a catastrophic-backtracking pattern cannot freeze the server.
- **Strict Repository Path Sandbox:** All file reads and writes resolve canonical paths and reject `..` traversal, absolute paths, drive prefixes, symlink escapes outside the repository root, `.git/`, `.lake/`, `.lqi-mcp-backups/`, non-`.lean` files, and protected build/pin files (`lakefile.lean`, `lakefile.toml`, `lake-manifest.json`, `lean-toolchain`, `.gitignore`, `LICENSE`).
- **Master Kill Switch & Read-Only Mode:** Set `"agent_mcp_enabled": false` (`LQI_MCP_ENABLED=0`) to disable all MCP/REST calls (`503`), or pass `--read-only` / `"agent_allow_writes": false` (`LQI_ALLOW_WRITES=0`) to disable file mutations (`lqi_write_module`, `lqi_append_theorem_stub`) and `lqi_run_build`. Read-only mode does **not** disable `lqi_check_module`: it still runs `lake env lean` on existing `.lean` files in the repository, which executes any `#eval` or `IO` code those files already contain. Disable the server entirely if the checkout itself is untrusted.
- **No Shell Injection:** Lean and Lake invocations (`lqi_check_module`, `lqi_run_build`) use argument-list `subprocess.run(..., shell=False)`, so no shell ever parses an argument. `lqi_check_module` accepts only a short list of Lean flags (`-D<option>=<bool|number>`, `--json`, `--tstack=<n>`). `lqi_run_build` targets are checked against a character allowlist only, which is not a Lake option parser, so treat build access as equivalent to running Lake yourself.
- **Secret Redaction:** `lqi://toolchain` and `GET /api/v1/toolchain` redact token/secret fields automatically.

---

## Lean Kernel & Epistemic Soundness

Proof integrity relies on the Lean 4 kernel, but only for what is actually built: a module that compiles is kernel-checked *modulo its `sorry`s*. "Builds" does not mean "sorry-free". The PhysProof closure compiles with 6 lines containing `sorry` in 4 modules (counts in `physproof-closure-sorrys.json`, affected declarations in `QuantumInfoTest/ClosureSorries.lean`), `QuantumInfo/Finite/ResourceTheory/SteinsLemma.lean` and `StatMech` do not compile, and the custom axiom `sandwichedRenyiEntropy_DPI_ax` is assumed, not proved. It is declared only in `QuantumInfo/Axioms.lean`, so a module can use it only by importing that file; the build fails if the PhysProof closure imports it, and CI rejects an `axiom` declared anywhere else. The README's [status table](README.md#status-of-the-headline-results) says which headline results are proved, rest on that axiom, contain `sorry` or do not compile. Use `#print axioms <name>` (or the guards in `QuantumInfoTest/Axioms.lean`) to see what a given theorem rests on. Automated epistemic auditing (`lqi_audit_sorrys_and_axioms`) scans all modules for `sorry`, `admit`, `stop`, custom `axiom`s, `sorryAx`, `native_decide`, `unsafe` declarations, `@[implemented_by]`, `@[extern]`, `opaque`, and kernel-bypass options (`debug.skipKernelTC`, `warn.sorry false`). This scan is lexical (it reads source text, not elaborated terms), so it is a quick indicator rather than a proof of absence; `#print axioms` is the authoritative check.

---

## Reporting a Vulnerability

If you discover a security vulnerability in `mcp/lean_quantum_info_mcp.py` (such as a path sandbox bypass, command injection, auth bypass, or CSRF flaw) or an epistemic soundness escape in the Lean proofs:

1. **Do not** disclose exploit details publicly in an issue before a fix is ready.
2. Report privately via **GitHub Security Advisories** ("Report a vulnerability" under the **Security** tab of `mischa-thisness/lean-quantum-info`).
3. Include reproduction steps, affected file/line, and expected vs. observed behavior.

For vulnerabilities or upstream mathematical issues originating in `Timeroot/Lean-QuantumInfo`, please also coordinate with the upstream repository maintainers.
