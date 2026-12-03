# Contributing to `lean-quantum-info`

Thank you for contributing to this Lean 4 quantum information formalization fork and its AI-native MCP tooling!

## Fork Scope & Upstream Attribution

This repository (`mischa-thisness/lean-quantum-info`) is an MIT-licensed compatibility fork of [**Timeroot/Lean-QuantumInfo**](https://github.com/Timeroot/Lean-QuantumInfo) (Copyright (c) 2024 Alex Meiburg and contributors), maintained to keep the **PhysProof** 5-module import closure building cleanly on **Lean `v4.32.2` / Mathlib `v4.32.2`** while providing first-class MCP/REST/SSE tooling for human and AI formalization workflows.

- Preserve the upstream MIT copyright notice in `LICENSE` and file headers intact.
- General mathematical improvements to `QuantumInfo`, `ClassicalInfo`, or `StatMech` are also great candidates to contribute upstream to `Timeroot/Lean-QuantumInfo`.

---

## Engineering & Formalization Standards

### 1. Keep the PhysProof Import Closure Green
Before opening a pull request that edits `.lean` files, verify that the default target (which includes PhysProof's import closure, defined in `QuantumInfo/PhysProof.lean`) builds cleanly on `leanprover/lean4:v4.32.2`:

```bash
lake exe cache get
lake build                      # default target, must stay green
lake build QuantumInfo.PhysProof  # just the PhysProof closure
lake build QuantumInfoTest        # axiom guards, API smoke tests, closure sorry list
```

`QuantumInfoTest` is part of the default target. If a proof you land removes a `sorry` from the closure, delete the declarations that disappear from the expectation in `QuantumInfoTest/ClosureSorries.lean`. Never edit a guard in `QuantumInfoTest` to accept a new axiom, a `sorry`, or a new closure declaration that depends on one; fix the regression or record it in a tracked issue.

Modules that do not compile yet live in `QuantumInfo/Experimental.lean`, outside the default target. When you repair one, move its import back into `QuantumInfo.lean` and remove it from `Experimental.lean`.

### 2. Typed-Sorry-Over-Weakening & Epistemic Hygiene
- **Never weaken a theorem statement** or replace a goal with a vacuous proposition (`True`, `1 = 1`) just to pass compilation.
- If a sub-lemma cannot yet be discharged, leave an honest typed `sorry` with a concise `-- TODO` explaining what remains.
- **A false statement is corrected, not preserved.** If a sorried statement has a counterexample, do not turn it into an `axiom` (that makes the library inconsistent). Fix the statement in its own commit, record the counterexample in the docstring or commit message, and update the dependents.
- **Zero silent kernel escapes:** Do not introduce `admit`, `sorryAx`, `native_decide`, `unsafe` declarations, `@[implemented_by]`, `@[extern]`, custom `axiom`s inside PhysProof's closure, or `set_option debug.skipKernelTC`.
- Review [LEAN-MIGRATION.md](LEAN-MIGRATION.md) for reusable Lean 4.31/4.32 tactic patterns (`simpa ... using!`, explicit `case ... =>` after `convert`, `Strictness` `Option Q(PartialOrder _)` pattern).

### 3. MCP & Python Tooling Contributions
- `mcp/lean_quantum_info_mcp.py` must remain **100% Python 3.11+ stdlib** (zero third-party pip packages).
- Preserve all security guardrails (loopback default, `Origin:` CSRF block, constant-time Bearer token auth, strict repo-root `.lean` path sandbox, secret redaction).
- Always run the syntax check and isolated self-test before submitting (on Windows use `python` or `py -3` instead of `python3`; CI runs both on Linux, Windows and macOS with Python 3.11 and 3.14, and runs `ruff check mcp/`):

```bash
python3 -m py_compile mcp/lean_quantum_info_mcp.py
python3 mcp/lean_quantum_info_mcp.py --self-test
```

CI's `lean` job builds `QuantumInfo.PhysProof`, the default targets (including the `QuantumInfoTest` axiom guards) and `ClassicalInfo` for every pull request that touches a `.lean` file or the toolchain pins; `StatMech` and `QuantumInfo.Experimental` are built for information only. Run `lake build` and `lake build ClassicalInfo` locally before you push a Lean change.

### 4. Privacy & Hygiene
- Never commit personal hostnames, private LAN/Tailscale IPs, device serials, email addresses, API tokens, or hardcoded user home directory paths.
- Line endings are LF everywhere (`.gitattributes` sets `* text=auto eol=lf`). A Windows clone made before that file existed may still have CRLF working files; git normalises them on commit, so this is harmless. To refresh them to LF, commit or stash your work first and then run `git rm --cached -r -q . && git reset --hard`.
- Keep optional local runtime configuration outside the repo in `config.json` in the per-OS config directory (see [mcp/README.md](mcp/README.md#configuration-guardrails--self-test)).
