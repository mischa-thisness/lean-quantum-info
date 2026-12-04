# Lean-QuantumInfo (PhysProof Fork) — Agent & Developer Context

Read [README.md](README.md), [DOC.md](DOC.md), and [LEAN-MIGRATION.md](LEAN-MIGRATION.md) before modifying proofs or build files.

## Quick Orientation
- **Public Fork (MIT):** `https://github.com/mischa-thisness/lean-quantum-info`
- **Upstream Origin:** [Timeroot/Lean-QuantumInfo](https://github.com/Timeroot/Lean-QuantumInfo) (Copyright (c) 2024 Alex Meiburg — preserve MIT copyright in `LICENSE`)
- **Pinned Toolchain & Mathlib:** `leanprover/lean4:v4.32.2` (`lean-toolchain`), `mathlib4` pinned to `v4.32.2` (`lake-manifest.json`, rev `905b95818eb32af7874a58b427f50c1711a5e96c`).
- **Libraries (`lakefile.lean`):**
  - `QuantumInfo` (`71` modules, `27,854` lines — `ForMathlib/*`, `Finite/*`, `InfiniteDim/*`, `Regularized.lean`)
  - `ClassicalInfo` (`7` modules, `1,133` lines — `Prob`, `Distribution`, `Entropy`, `Channel`, `Capacity`)
  - `StatMech` (`4` modules, `450` lines — `Hamiltonian`, `IdealGas`, `ThermoQuantities`)
- **AI-Native MCP / REST / SSE Server:** `mcp/lean_quantum_info_mcp.py` (Python 3.11+ stdlib, zero pip deps). Supports stdio MCP (default), Streamable HTTP (`--http --port 18438`), OpenAPI 3.1 (`/openapi.json`), Agent Manifest (`/.well-known/agent.json`), Live SSE (`/api/v1/events`), `--print-config`, and isolated `--self-test`.

## Critical Invariants for Autonomous Agents
1. **PhysProof Import Closure:** PhysProof depends on the modules imported by `QuantumInfo/PhysProof.lean` (build target `QuantumInfo.PhysProof`): `QuantumInfo.Finite.MState`, `QuantumInfo.Finite.CPTPMap.Bundled`, `QuantumInfo.Finite.CPTPMap.CPTP`, `QuantumInfo.Finite.Entropy.VonNeumann`, and `QuantumInfo.Finite.Entropy.SSA`. Plain `lake build` must also stay green; modules that do not compile yet are imported only from `QuantumInfo/Experimental.lean`. Keep this closure building on Lean `v4.32.2` with 0 errors and 0 custom axioms. It is **not** sorry-free: 6 lines with `sorry` in 4 closure modules (tracked in `physproof-closure-sorrys.json`, which may only go down) make 22 declarations depend on `sorryAx` (listed in `QuantumInfoTest/ClosureSorries.lean`); `lqi_audit_sorrys_and_axioms(physproof_closure_only=true)` reports the current lines (`SSA.lean`'s 12 public SSA results depend only on `propext`, `Classical.choice`, `Quot.sound`; `QuantumInfoTest/Axioms.lean` pins this and `lake build QuantumInfoTest` must stay green. Never edit those guards, or the sorry list in `QuantumInfoTest/ClosureSorries.lean`, to accept a regression).
2. **Typed-Sorry-Over-Weakening:** Never weaken theorem hypotheses/conclusions or introduce vacuous placeholders (`True`, `1 = 1`) to make a file compile. Use an honest typed `sorry` with a clear `-- TODO` comment when a sub-lemma remains open. The one exception is a statement that is **false** (you have a concrete counterexample): never try to prove it and never restate it as an `axiom` (that would make the library inconsistent). Correct the statement in its own commit, put the counterexample in the docstring or commit message, and update `QuantumInfoTest/ClosureSorries.lean` and `physproof-closure-sorrys.json` if the change affects them.
3. **Zero Silent Escapes:** Never introduce `admit`, `sorryAx`, `native_decide`, `unsafe` declarations, `@[implemented_by]`, `@[extern]`, or `set_option debug.skipKernelTC`. Scan with `lqi_audit_sorrys_and_axioms` (a lexical pre-check that reads source text only) and confirm with Lean: `lqi_check_module(module=..., print_axioms=true)` or `#print axioms <name>`.
4. **Do Not Churn Toolchain Pins Lightly:** `lean-toolchain`, `lakefile.lean`, and `lake-manifest.json` are intentionally pinned to `v4.32.2` for reproducible downstream PhysProof builds (`lqi_write_module` protects them by design).
5. **Lean 4.31 / 4.32 Tactic Pitfalls (see `LEAN-MIGRATION.md`):**
   - `simpa ... using h` fails at reducible transparency -> use `simpa ... using! h`.
   - `convert` may emit extra congruence goals -> use `convert X <;> first | rfl | <tac>` or explicit `case ... =>` blocks rather than fragile positional tactics.
   - `PositivityExt` `Strictness` carries `Option Q(PartialOrder _)` -> `match pα? with | none => pure .none | some _pα => do ...` at the top of `eval`.
   - Split root errors from `bad import` cascade errors before diagnosing a build failure.
6. **Zero PII / Zero Secrets:** Keep all optional MCP runtime config strictly outside the repo in the per-OS config directory (`~/.config/lean-quantum-info/config.json` on Linux, `%APPDATA%\lean-quantum-info\config.json` on Windows, `~/Library/Application Support/lean-quantum-info/config.json` on macOS) (or env vars `LQI_MCP_TOKEN`, `LQI_ALLOW_WRITES`, `LQI_MCP_ENABLED`). Never commit tokens, hostnames, IPs, or absolute home paths.
