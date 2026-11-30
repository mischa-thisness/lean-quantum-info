# Security Policy

## Scope

This repository contains:
1. **Lean 4 formalization libraries** (`QuantumInfo`, `ClassicalInfo`, `StatMech`) verified by the Lean 4 kernel (`leanprover/lean4:v4.32.2`).
2. **A local AI-native MCP / Streamable HTTP / REST / SSE server** (`mcp/lean_quantum_info_mcp.py`) implemented strictly with Python 3.9+ standard library modules (zero external packages).

---

## Security Architecture of `mcp/lean_quantum_info_mcp.py`

The MCP and HTTP server enforces defense-in-depth by default:

- **Loopback-Only Default:** `--http` binds to `127.0.0.1` (`port 18438`) and rejects non-loopback client addresses (`403 loopback_only`) unless an explicit `LQI_MCP_TOKEN` / `agent_remote_token` Bearer secret is configured.
- **Constant-Time Bearer Authentication:** When a token is configured, every HTTP request must carry a matching `Authorization: Bearer <token>` verified via `hmac.compare_digest`.
- **Browser CSRF & DNS-Rebinding Protection:** Any request containing an `Origin:` header is immediately rejected with `403 browser_origin_forbidden`. All responses include `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- **Strict Repository Path Sandbox:** All file reads and writes resolve canonical paths and reject `..` traversal, absolute paths, drive prefixes, symlink escapes outside the repository root, `.git/`, `.lake/`, `.lqi-mcp-backups/`, non-`.lean` files, and protected build/pin files (`lakefile.lean`, `lakefile.toml`, `lake-manifest.json`, `lean-toolchain`, `.gitignore`, `LICENSE`).
- **Master Kill Switch & Read-Only Mode:** Set `"agent_mcp_enabled": false` (`LQI_MCP_ENABLED=0`) to disable all MCP/REST calls (`503`), or pass `--read-only` / `"agent_allow_writes": false` (`LQI_ALLOW_WRITES=0`) to disable all file mutations and build invocations.
- **No Shell Injection:** Lean and Lake invocations (`lqi_check_module`, `lqi_run_build`) use argument-list `subprocess.run(..., shell=False)` with strict allowlist validation on targets and flags.
- **Secret Redaction:** `lqi://toolchain` and `GET /api/v1/toolchain` redact token/secret fields automatically.

---

## Lean Kernel & Epistemic Soundness

Proof integrity relies on the Lean 4 kernel. Automated epistemic auditing (`lqi_audit_sorrys_and_axioms`) scans all modules for `sorry`, `admit`, custom `axiom`s, `sorryAx`, `native_decide`, `unsafe` declarations, `@[implemented_by]`, `@[extern]`, `opaque`, and kernel-bypass options (`debug.skipKernelTC`, `warn.sorry false`).

---

## Reporting a Vulnerability

If you discover a security vulnerability in `mcp/lean_quantum_info_mcp.py` (such as a path sandbox bypass, command injection, auth bypass, or CSRF flaw) or an epistemic soundness escape in the Lean proofs:

1. **Do not** disclose exploit details publicly in an issue before a fix is ready.
2. Report privately via **GitHub Security Advisories** ("Report a vulnerability" under the **Security** tab of `mischa-thisness/lean-quantum-info`).
3. Include reproduction steps, affected file/line, and expected vs. observed behavior.

For vulnerabilities or upstream mathematical issues originating in `Timeroot/Lean-QuantumInfo`, please also coordinate with the upstream repository maintainers.
