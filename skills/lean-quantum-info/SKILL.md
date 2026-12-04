---
name: lean-quantum-info
description: Explore, search, audit, safely edit, scaffold theorem stubs, and type-check the Lean-QuantumInfo Lean 4 formalization library (PhysProof v4.32.2 fork) via zero-dependency MCP (stdio or Streamable HTTP :18438/mcp), REST/OpenAPI, and SSE.
---

# Lean-QuantumInfo — Portable AI Agent Skill

Use this skill whenever the user wants to explore finite-dimensional quantum information definitions in Lean 4 (`HermitianMat`, `MState`, `CPTPMap`, `VonNeumann`, `SSA`, `SteinsLemma`, `ClassicalInfo`, `StatMech`), search declarations, audit `sorry`s/axioms, inspect module import graphs, scaffold typed theorem stubs, or type-check and build modules with Lake.

## Preferred Control Ladder

1. **MCP First (Fastest & Richest):**
   - **Stdio (zero daemon, zero pip deps):** `python3 mcp/lean_quantum_info_mcp.py`
   - **Streamable HTTP:** Start `python3 mcp/lean_quantum_info_mcp.py --http --port 18438` and connect to `http://127.0.0.1:18438/mcp` with `Authorization: Bearer <token>` (token from `LQI_MCP_TOKEN` or the `http-token` file in the per-OS config directory, e.g. `~/.config/lean-quantum-info/` or `%APPDATA%\lean-quantum-info\`). Write/build tools are off over HTTP unless the server was started with `--allow-writes`.
   - Start unfamiliar sessions with `lqi_overview` (or resource `lqi://overview`) to verify toolchain, library totals, and local Lake readiness.
2. **Local REST API / OpenAPI / SSE (Non-MCP Agents):**
   - Every request needs the same bearer token. Discover capabilities at `GET http://127.0.0.1:18438/.well-known/agent.json` and schema at `GET http://127.0.0.1:18438/openapi.json`.
   - Query `GET /api/v1/status`, `/api/v1/modules`, `/api/v1/declarations`, `/api/v1/module`, `/api/v1/audit`, `/api/v1/graph`, or subscribe to `GET /api/v1/events`.
   - Invoke any tool via `POST http://127.0.0.1:18438/api/v1/tool/<tool_name>`.
3. **Direct Lake CLI Fallback (when toolchain `v4.32.2` + `.lake` cache are installed):**
   - Build PhysProof's closure (the modules listed in `QuantumInfo/PhysProof.lean`):
     `lake build QuantumInfo.PhysProof`
   - Build the default target (everything except `QuantumInfo/Experimental.lean`): `lake build`

## High-Signal Tool Selection

- **Orient in 1 call:** `lqi_overview`
- **Find definitions/theorems fast:** `lqi_search_declarations(query="...", kind="theorem"|"def"|"structure", namespace="...")`
- **Read exact declaration body without loading 1,400-line files:** `lqi_read_module(module="QuantumInfo.Finite.MState", declaration="MState")`
- **Sorry/axiom scan (lexical pre-check):** `lqi_audit_sorrys_and_axioms(include_escapes=true, physproof_closure_only=false)`; confirm with Lean via `lqi_check_module(module="...", print_axioms=true)`, which reports what each declaration really depends on
- **Dependency analysis & diagrams:** `lqi_import_graph(module="QuantumInfo.Finite.Entropy.SSA", format="mermaid")`
- **Preview before editing:** `lqi_write_module(path="...", mode="replace_text", old_text="...", new_text="...", dry_run=true)`
- **Scaffold honest open theorems:** `lqi_append_theorem_stub(path="...", name="...", binders="...", statement="...")`
- **Type-check or build:** `lqi_check_module(module="...")` / `lqi_run_build(target="physproof_closure")`
- **Verified edit with automatic undo:** `lqi_write_module(..., verify_with_lean=true)` puts the old file back if Lean reports errors (`rolled_back: true`; `rollback_on_error=false` keeps a partial fix)
- **Undo an earlier edit:** `lqi_list_backups(path="...")` then `lqi_restore_backup(stamp="...", path="...", dry_run=true)`; recent writes and builds are in the `lqi://history` resource

## Safety & Epistemic Guardrails

- **Typed-Sorry-Over-Weakening:** Never weaken a theorem's statement or substitute vacuous `True` / `1 = 1` goals to silence Lean errors. `lqi_append_theorem_stub` screens out obvious vacuous statements (`True`, `True ∧ True`, `a = a`), but the screen is a heuristic: you are still responsible for a meaningful statement.
- **False Statements Are Reported, Not Preserved:** If a sorried statement has a concrete counterexample, do not try to prove it and never restate it as an `axiom`; report the counterexample so the statement is corrected in a separate, flagged change.
- **Preview Before Mutating:** Use `dry_run: true` on `lqi_write_module` before overwriting existing proofs (the server always saves a backup of an existing file in `.lqi-mcp-backups/`; `lqi_list_backups` and `lqi_restore_backup` use it to undo an edit).
- **Respect Sandbox Boundaries:** Never attempt to bypass the repo-root `.lean` sandbox or modify `lean-toolchain`, `lakefile.lean`, or `lake-manifest.json` unless explicitly requested by the maintainer.
- **Respect Local Lake Cache Checks:** Do not pass `force_run: true` to `lqi_check_module` or `lqi_run_build` when `.lake/packages` is missing unless the user wants Lake to download Mathlib over the network.
