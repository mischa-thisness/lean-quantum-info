<!-- sovereign-studio:hero:start -->
<p align="center">
  <img src="docs/assets/hero-banner.png" alt="Lean QuantumInfo — FORMAL QUANTUM INFORMATION" width="100%" />
</p>
<!-- sovereign-studio:hero:end -->

<p align="center"><sub>The banner's "0 .lean Diffs" text is out of date: this fork changes many <code>.lean</code> files relative to upstream (see <a href="#ai-authorship--provenance">AI Authorship &amp; Provenance</a>). The pinned Lean version is whatever <a href="lean-toolchain"><code>lean-toolchain</code></a> says.</sub></p>

# Quantum Information in Lean (`lean-quantum-info`)

[![Release](https://img.shields.io/github/v/release/mischa-thisness/lean-quantum-info?style=flat-square)](https://github.com/mischa-thisness/lean-quantum-info/releases)
[![CI: Lean build, axiom guards, MCP tests](https://github.com/mischa-thisness/lean-quantum-info/actions/workflows/ci.yml/badge.svg)](https://github.com/mischa-thisness/lean-quantum-info/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Platforms](https://img.shields.io/badge/Platforms-macOS%20%7C%20Windows%2011%20%7C%20Linux-222222?style=flat-square)](#quick-start)
[![MCP](https://img.shields.io/badge/MCP-Streamable%20HTTP%20%26%20Stdio-6E56CF?style=flat-square)](#ai-agent--mcp-integration)
[![Local First](https://img.shields.io/badge/Cloud-Zero%20Cloud%20Local--First-16A34A?style=flat-square)](#configuration--security-model)
[![Lean 4](https://img.shields.io/badge/Lean-v4.32.2-3B82F6?style=flat-square)](lean-toolchain)
[![Mathlib](https://img.shields.io/badge/Mathlib-v4.32.2-2563EB?style=flat-square)](lake-manifest.json)

Finite-dimensional quantum information theory, classical information theory, and statistical mechanics formalized in **Lean 4** — maintained as the **PhysProof Lean `v4.32.2` compatibility fork** of [**Timeroot/Lean-QuantumInfo**](https://github.com/Timeroot/Lean-QuantumInfo) with a **zero-dependency AI-native MCP, Streamable HTTP, REST, OpenAPI 3.1, and SSE server**.

[Highlights](#highlights) · [AI Agent & MCP](#ai-agent--mcp-integration) · [Fork Provenance & Toolchain](#fork-provenance--physproof-compatibility) · [Quick Start](#quick-start) · [Repository Layout](#repository-layout) · [Security Model](#configuration--security-model) · [Upstream Overview](#quantum-information-in-lean-upstream-overview) · [Documentation](#documentation)

Licensed under the [MIT License](LICENSE) (preserving upstream Copyright (c) 2024 Alex Meiburg).

---

## Highlights

- **AI-Native / Full MCP Controllability (Zero Pip Dependencies):**
  - **Universal Stdio & Streamable HTTP MCP (`mcp/lean_quantum_info_mcp.py`):** Pure Python 3.11+ stdlib server supporting stdio MCP (default) and Streamable HTTP (`--http --port 18438` at `http://127.0.0.1:18438/mcp`) across MCP protocol versions `2024-11-05` through `2026-01-26`.
  - **12 Intent-Shaped Read & Write Tools + 5 Live Resources + 3 Built-In Prompts:** Full declaration search, exact declaration body extraction, a comment-aware lexical scan for `sorry`, `admit`, `stop`, `axiom`, `sorryAx`, `native_decide`, `unsafe`, `implemented_by`, `extern`, `opaque` and `#exit` (with Lean-backed `#print axioms` per declaration via `lqi_check_module(print_axioms=true)`), import-graph & Mermaid generation, sandboxed `.lean` module writing with `dry_run` unified diffs, automatic backups, rollback of edits that fail verification and an undo tool, typed theorem-stub scaffolding (with a heuristic screen for vacuous statements), and Lake type-checking/builds.
  - **Local REST API v1 + OpenAPI 3.1 + Live SSE Events:** `/api/v1/*`, `/openapi.json`, `/.well-known/agent.json`, and `/api/v1/events`, plus repo-root [llms.txt](llms.txt), [AGENTS.md](AGENTS.md), and portable [skills/lean-quantum-info/SKILL.md](skills/lean-quantum-info/SKILL.md).
  - **Built-In Safety Guardrails:** Loopback-only default (`127.0.0.1`), browser `Origin:` CSRF blocking (`403`), `Cache-Control: no-store`, mandatory constant-time Bearer token in HTTP mode (`LQI_MCP_TOKEN` or an auto-generated owner-only token file), HTTP writes off unless `--allow-writes`, master kill switch (`agent_mcp_enabled`), read-only mode (`--read-only`, which also stops the server from running Lean or Lake), and strict repo-root `.lean` path sandboxing protecting `lakefile.lean`, `lake-manifest.json`, `lean-toolchain`, and `.git/`.
- **PhysProof `v4.32.2` Compatibility Fork:**
  - Upgraded from `v4.30.0-rc1` → `v4.31.0` → **`leanprover/lean4:v4.32.2`** + **Mathlib `v4.32.2`** with full migration documentation in [LEAN-MIGRATION.md](LEAN-MIGRATION.md).
  - All five modules imported by PhysProof — `QuantumInfo.Finite.MState`, `QuantumInfo.Finite.CPTPMap.Bundled`, `QuantumInfo.Finite.CPTPMap.CPTP`, `QuantumInfo.Finite.Entropy.VonNeumann`, and `QuantumInfo.Finite.Entropy.SSA` — compile on `v4.32.2` with 0 errors and 0 custom axioms in the 45-module transitive closure, but the closure is **not sorry-free**: `SSA.lean` has no `sorry`, while 6 lines elsewhere in the closure do — `CPTPMap.Dual` 2, `ForMathlib.HermitianMat.Rpow` 2, `ForMathlib.MatrixNorm.TraceNorm` 1, `ForMathlib.Unitary` 1 — tracked in [`physproof-closure-sorrys.json`](physproof-closure-sorrys.json), which the MCP self-test enforces so the count can only go down. The 22 closure declarations that depend on them (among them `MatrixMap.dual`, the trace-norm triangle inequality and `LinearMap.IsSymmetric.conj_unitary_eigenvalue_equiv`) are listed in [`QuantumInfoTest/ClosureSorries.lean`](QuantumInfoTest/ClosureSorries.lean); none of them reaches the SSA results; the twelve public SSA results depend only on `propext`, `Classical.choice`, `Quot.sound`, pinned by `QuantumInfoTest/Axioms.lean`).
- **Rich Formalized Quantum Information Library:**
  - **82 Lean 4 modules** (`29,437` lines, `2,110` declarations across `QuantumInfo`, `ClassicalInfo`, and `StatMech`): Hermitian matrices & Loewner order, continuous functional calculus (CFC), projectors, matrix log/exp/rpow, Schatten norms, Sion's minimax theorem, `Bra`/`Ket`, `MState`, `CPTPMap`, von Neumann & relative entropies, Strong Subadditivity (SSA), and a statement of the Generalized Quantum Stein's Lemma (not yet proved or built; see the status table below).

### Status of the headline results

"Proved" means the result builds on `v4.32.2` and `#print axioms` lists only `propext`, `Classical.choice` and `Quot.sound`. Run `#print axioms <name>` yourself before citing any other result.

| Result | Lean name | Status |
| --- | --- | --- |
| Strong subadditivity of von Neumann entropy (and the eleven other public SSA results) | `Sᵥₙ_strong_subadditivity`, ... in `QuantumInfo.Finite.Entropy.SSA` | **Proved.** In the PhysProof closure and the default build; pinned by `QuantumInfoTest/Axioms.lean`. |
| Data processing inequality for the sandwiched Rényi relative entropy (`1 ≤ α`) | `sandwichedRenyiEntropy_DPI` in `QuantumInfo.Finite.Entropy.DPI` | **Contains `sorry`.** The same statement is assumed as the custom axiom `sandwichedRenyiEntropy_DPI_ax`, declared only in [`QuantumInfo/Axioms.lean`](QuantumInfo/Axioms.lean). |
| Data processing inequality for the quantum relative entropy `𝐃` | not stated separately | **Not formalized** as a theorem of its own; it would follow from the sandwiched Rényi DPI (see [DOC.md](DOC.md)). |
| Hypothesis-testing bound used by Stein's lemma | `OptimalHypothesisRate.Ref81Lem5` in `QuantumInfo.Finite.ResourceTheory.HypothesisTesting` | **Proved modulo the named axiom** `sandwichedRenyiEntropy_DPI_ax`. In the default build. |
| Generalized Quantum Stein's Lemma | `GeneralizedQSteinsLemma`, `limit_hypotesting_eq_limit_rel_entropy` in `QuantumInfo.Finite.ResourceTheory.SteinsLemma` | **Does not compile on `v4.32.2`; not in the default build** (imported only from `QuantumInfo/Experimental.lean`). Its proof rests on `sandwichedRenyiEntropy_DPI_ax`, and nothing checks it until the file builds again. |

The PhysProof closure never imports `QuantumInfo.Axioms`: `QuantumInfoTest/ClosureSorries.lean` fails the build if it does, and CI rejects an `axiom` declared in any other file.

---

## AI Agent & MCP Integration

Any AI coding or theorem-proving agent (Antigravity, Claude Code, Claude Desktop, Cursor, Codex, VS Code, Windsurf, OpenAI Agents SDK) can inspect, audit, scaffold, edit, and type-check this library with zero pip installs.

### 1-Step MCP Connection

**Option A — Stdio MCP (Recommended · Zero Background Daemon · Zero Dependencies):**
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

**Option B — Streamable HTTP MCP + REST + SSE (`http://127.0.0.1:18438/mcp`):**
Start the loopback HTTP daemon:
```bash
python3 mcp/lean_quantum_info_mcp.py --http --port 18438
```
Every HTTP request needs a bearer token: the server reads `LQI_MCP_TOKEN`, or generates one on first start and saves it as `http-token` in the per-OS config directory (`~/.config/lean-quantum-info/` on Linux, `%APPDATA%\lean-quantum-info\` on Windows, `~/Library/Application Support/lean-quantum-info/` on macOS). Write/build tools are off in HTTP mode unless you pass `--allow-writes`. Connect your MCP client (replace `<token>` with the token):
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
For **VS Code** (`.vscode/mcp.json`), run `--print-config vscode`; it prompts for the token. See [mcp/README.md](mcp/README.md) for details.

**CLI Config Generators:**
```bash
python3 mcp/lean_quantum_info_mcp.py --print-config [http|stdio|claude|cursor|antigravity|codex|vscode]
```

### MCP Tools, Resources & Prompts

| Tool | Read-Only | Purpose |
|---|---|---|
| `lqi_overview` | Yes | Toolchain, Mathlib pin, module/line/declaration/sorry/axiom totals, PhysProof closure health, local Lake readiness |
| `lqi_list_modules` | Yes | List Lean modules across `QuantumInfo`/`ClassicalInfo`/`StatMech` with lines, declarations, sorrys, and imports |
| `lqi_search_declarations` | Yes | Search `theorem`, `lemma`, `def`, `structure`, `class`, `instance`, `abbrev`, `axiom`, `inductive`, `opaque` by substring or regex |
| `lqi_read_module` | Yes | Read a module by dot name or relative path, line slice, or exact `declaration` body + docstring |
| `lqi_audit_sorrys_and_axioms` | Yes | Comment-aware **lexical** scan of `sorry`, `admit`, `stop`, `axiom`, `sorryAx`, `native_decide` / `decide +native`, `ofReduceBool`, `unsafe` decls, `implemented_by`, `extern`, `opaque`, `#exit`, and kernel-bypass options. A fast pre-check: it cannot see `sorry` reached through other declarations; `lqi_check_module(print_axioms=true)` asks Lean |
| `lqi_import_graph` | Yes | Direct & transitive local imports, reverse dependents, cycle detection, and optional Mermaid graph |
| `lqi_check_module` | No (runs Lean) | Invoke `lake env lean <file>` with structured `file:line:col` diagnostics or clean toolchain availability report; `ok` requires a clean compile with no `declaration uses 'sorry'` warning. Lean elaborates the lakefile and the file, which can run code; off under `--read-only` |
| `lqi_write_module` | No | Sandboxed create/overwrite/`replace_text`/`replace_range` on `.lean` files with `dry_run` diff preview, backup, and optional Lean verification that undoes the write if the file no longer compiles (`rollback_on_error`) |
| `lqi_append_theorem_stub` | No | Append a typed `theorem`/`lemma` stub ending in `sorry`, backing up the file first. A heuristic screen rejects obvious vacuous statements (`True`, `True ∧ True`, `a = a`); it does not prove a statement is meaningful |
| `lqi_list_backups` | Yes | List saved backups (newest first) with stamp, SHA-256 and whether the file still matches |
| `lqi_restore_backup` | No | Undo an edit by restoring a backup byte for byte (`dry_run` supported); the replaced contents are backed up first |
| `lqi_run_build` | No | Run `lake build <target>` (including `target="physproof_closure"`) with timeout, root-vs-cascade error counts and `sorry_warnings` (parsed from Lake's `severity: file:line:col` log) |

- **5 Live Resources (`resources/read`):** `lqi://overview`, `lqi://modules`, `lqi://sorrys`, `lqi://history` *(recent agent writes, restores and builds from the audit log)*, `lqi://toolchain` *(secrets automatically redacted)*.
- **3 Built-In Prompts (`prompts/get`):** `explore-quantum-info`, `discharge-sorry`, `epistemic-audit`.

### What Your AI Agent Can Do (Example Prompts)

- **Search & read exact Lean 4 theorem statements (Read):** *"Find every theorem about Strong Subadditivity or Data Processing Inequality and show me the exact signature and proof body of `SSA`."* → calls `lqi_search_declarations` and `lqi_read_module(declaration=...)`.
- **Run a lexical sorry/axiom scan, then confirm with Lean (Read):** *"Audit the 45-module PhysProof transitive closure for any `sorry`, `admit`, custom `axiom`, `native_decide`, or `unsafe` declarations, and render its local import graph."* → calls `lqi_audit_sorrys_and_axioms(physproof_closure_only=true)` and `lqi_import_graph`, then `lqi_check_module(print_axioms=true)` on the modules that matter.
- **Preview & apply sandboxed proof edits (Write + Guardrail):** *"Generate a `dry_run` unified diff replacing a `sorry` in a target `.lean` file, apply it with an automatic backup, and type-check via `lake env lean`."* → calls `lqi_write_module(dry_run=true)` → `lqi_write_module(dry_run=false)` → `lqi_check_module` (strict repo sandbox blocks edits to `lean-toolchain`, `lakefile.lean`, `lake-manifest.json`, and `.git/`).
- **Scaffold non-vacuous theorem stubs (Write + Guardrail):** *"Append a typed lemma stub for relative entropy monotonicity without weakening the statement."* → calls `lqi_append_theorem_stub` (its heuristic screen rejects obvious vacuous stubs such as `True` or `1 = 1`).
- **Verify the 5-module PhysProof closure (Write/Build):** *"Run `lake build` on the PhysProof closure and report root vs cascade errors."* → calls `lqi_run_build(target="physproof_closure")`.

### Local REST API v1, OpenAPI 3.1 & Real-Time SSE

When running `python3 mcp/lean_quantum_info_mcp.py --http --port 18438`:
- **Discovery & Live Stream:** `GET /.well-known/agent.json`, `GET /openapi.json`, `GET /api/v1/status`, `GET /api/v1/modules`, `GET /api/v1/declarations`, `GET /api/v1/module`, `GET /api/v1/audit`, `GET /api/v1/graph`, `GET /api/v1/toolchain`, `GET /api/v1/events` (`text/event-stream` SSE).
- **Actions (`POST`):** `/api/v1/check`, `/api/v1/write`, `/api/v1/stub`, `/api/v1/build`, `/api/v1/tool/<tool_name>`.

```bash
# Inspect live repository overview & toolchain status
curl -s http://127.0.0.1:18438/api/v1/status

# Search declarations for Strong Subadditivity
curl -s "http://127.0.0.1:18438/api/v1/declarations?query=SSA&kind=theorem"

# Run the comment-aware lexical sorry/axiom scan
curl -s "http://127.0.0.1:18438/api/v1/audit?physproof_closure_only=true"

# Subscribe to real-time SSE events
curl -N http://127.0.0.1:18438/api/v1/events
```

See [mcp/README.md](mcp/README.md) for complete schemas, Bearer token auth, and self-test instructions (`python3 mcp/lean_quantum_info_mcp.py --self-test`).

---

## Fork Provenance & PhysProof Compatibility

This fork descends from [Timeroot/Lean-QuantumInfo](https://github.com/Timeroot/Lean-QuantumInfo) and updates the toolchain to **`leanprover/lean4:v4.32.2`** (with Mathlib `v4.32.2` pinned in [lake-manifest.json](lake-manifest.json)) so downstream **PhysProof** formalizations compile reproducibly.

- **Green on `v4.32.2` (PhysProof closure):** the modules PhysProof imports are listed once, in [`QuantumInfo/PhysProof.lean`](QuantumInfo/PhysProof.lean) (build target `QuantumInfo.PhysProof`):
  - `QuantumInfo.Finite.MState`
  - `QuantumInfo.Finite.CPTPMap.Bundled`
  - `QuantumInfo.Finite.CPTPMap.CPTP`
  - `QuantumInfo.Finite.Entropy.VonNeumann`
  - `QuantumInfo.Finite.Entropy.SSA`
- **Default build:** plain `lake build` builds the root `QuantumInfo` module, which imports the PhysProof aggregator and every module that compiles on `v4.32.2`, and the `QuantumInfoTest` regression library (see below).
- **Regression tests (`QuantumInfoTest`):** `lake build QuantumInfoTest` fails if any of the twelve public SSA results in `SSA.lean` depends on an axiom other than `propext`, `Classical.choice` and `Quot.sound` (`QuantumInfoTest/Axioms.lean`), if the API PhysProof uses changes shape (`QuantumInfoTest/API.lean`), or if the list of closure declarations that depend on a `sorry` changes (`QuantumInfoTest/ClosureSorries.lean`; delete names from its expectation as proofs land, never add them).
- **Not in the default build:** the fork's own toolchain bumps (from upstream's `v4.28.0` onward) broke several files (see [LEAN-MIGRATION.md](LEAN-MIGRATION.md)). Relative entropy, DPI, LimSupInf, POVM, Qubit, Ensemble, Pinching, Entanglement, FreeState and HypothesisTesting have been repaired and are back in the default build. `Finite/ResourceTheory/SteinsLemma.lean` still fails and is imported only from [`QuantumInfo/Experimental.lean`](QuantumInfo/Experimental.lean), which the root module does not import; `lake build QuantumInfo.Experimental` is expected to fail until it is repaired.

---

## Quick Start

### Build the PhysProof Closure (Lean `v4.32.2`)

Requires [elan](https://elan.lean-lang.org) (`lean` / `lake`):

```bash
git clone https://github.com/mischa-thisness/lean-quantum-info.git
cd lean-quantum-info

# Download precompiled Mathlib v4.32.2 oleans
lake exe cache get

# Build the PhysProof closure (the modules listed in QuantumInfo/PhysProof.lean)
lake build QuantumInfo.PhysProof

# Or build everything in the default target (includes the closure)
lake build

# Axiom guards, API smoke tests and the closure sorry list
lake build QuantumInfoTest
```

**What CI checks.** The `lean` job in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) installs the pinned toolchain, fetches the prebuilt Mathlib oleans (`lake exe cache get`) and builds `QuantumInfo.PhysProof`, the default targets (`QuantumInfo` and the `QuantumInfoTest` axiom guards and closure sorry list) and `ClassicalInfo`; any compile error or changed `#print axioms` output fails it. `StatMech` and `QuantumInfo.Experimental` do not compile yet: CI builds them for information only (allowed to fail) and reports their error counts in the job summary. The job runs when a `.lean` file, `lakefile.lean`, `lean-toolchain`, `lake-manifest.json` or the workflow changes; docs-only changes run only the hygiene checks. The `CI Result` job fails if any other job fails or is cancelled (a job skipped for an unrelated change passes); it is the one status to require in branch protection.

### Run & Self-Test the MCP Server (Zero Pip Dependencies)

Requires Python 3.11+ (does not require Lean installed for read/search/audit/graph/write tools). The commands below use `python3` (macOS/Linux); on Windows run them with `python` or `py -3`. CI runs the self-test, `--print-config` and HTTP smoke test on Linux, Windows and macOS with Python 3.11 and 3.14.

```bash
# Run isolated end-to-end verification (zero mutations to repo files)
python3 mcp/lean_quantum_info_mcp.py --self-test

# Start local Streamable HTTP MCP + REST + OpenAPI + SSE server
python3 mcp/lean_quantum_info_mcp.py --http --port 18438
```

---

<!-- sovereign-studio:arch:start -->
## Architecture & Signal Flow

<p align="center">
  <img src="docs/assets/architecture.png" alt="Lean QuantumInfo Architecture & Signal Flow" width="100%" />
</p>
<!-- sovereign-studio:arch:end -->

*This image's text is not kept in sync with the code; where they differ, the text of this README wins. The "CI Verified" and "Verified QuantumInfo Modules" labels mean only that the `lean` CI job described in [What CI checks](#build-the-physproof-closure-lean-v4322) compiles the PhysProof closure, the default targets and `ClassicalInfo` on the pinned toolchain; compiled modules still contain `sorry`s (see `physproof-closure-sorrys.json` and `QuantumInfoTest/ClosureSorries.lean`), and `StatMech` and `QuantumInfo.Experimental` are not verified. "Zero .lean divergence from upstream" and "Vendored" are false: the fork changes many `.lean` files (see [AI Authorship & Provenance](#ai-authorship--provenance)). Stein's lemma is not proved (`SteinsLemma.lean` does not compile yet and rests on the custom axiom `sandwichedRenyiEntropy_DPI_ax`), the data processing inequality is a `sorry` restated as that axiom, and fidelity's main properties are `sorry`s (see the status marks in [DOC.md](DOC.md)).*

---

## Repository Layout

```text
lean-quantum-info/
├── QuantumInfo.lean              # Top-level QuantumInfo root module
├── QuantumInfo/
│   ├── Finite/                   # Braket, MState, CPTPMap, Distance, Entropy (VonNeumann, SSA, DPI, Relative), POVM, Pinching, ResourceTheory (SteinsLemma)
│   ├── ForMathlib/               # HermitianMat (CFC, Inner, LogExp, Order, Proj, Rpow, Schatten, Sqrt, Trace), Majorization, SionMinimax, Matrix, Tactic/Commutes
│   ├── InfiniteDim/              # Minimal infinite-dimensional sketch
│   └── Regularized.lean          # SupRegularized / InfRegularized limits
├── ClassicalInfo.lean            # Top-level ClassicalInfo root module
├── ClassicalInfo/                # Prob, Distribution, Entropy, Channel, Capacity
├── StatMech.lean                 # Top-level StatMech root module
├── StatMech/                     # Hamiltonian, IdealGas, ThermoQuantities
├── mcp/
│   ├── lean_quantum_info_mcp.py  # Zero-dependency Python 3.11+ stdlib MCP + HTTP + REST + OpenAPI + SSE server
│   ├── config.example.json       # Optional runtime config.json schema
│   └── README.md                 # MCP client setup, tool/resource/prompt schemas & guardrails
├── skills/
│   └── lean-quantum-info/SKILL.md # Portable cross-agent skill definition
├── DOC.md                        # Comprehensive mathematical & Lean definition reference
├── LEAN-MIGRATION.md             # Lean v4.30 -> v4.31 -> v4.32.2 migration notes & fix patterns
├── LEAN-4.31-MIGRATION.md        # Pointer to LEAN-MIGRATION.md (old name)
├── TODO.md                       # Mapping against Mark Wilde's Quantum Information Theory
├── llms.txt                      # Machine-readable AI discovery index
├── AGENTS.md                     # Developer / coding-agent quick context
├── SECURITY.md                   # Security & epistemic soundness policy
├── CONTRIBUTING.md               # Contribution guidelines
├── lakefile.lean                 # Lake package & library targets
├── lake-manifest.json            # Pinned Mathlib v4.32.2 dependency manifest
├── lean-toolchain                # Pinned Lean v4.32.2 toolchain
└── LICENSE                       # MIT License (Alex Meiburg)
```

---

## Configuration & Security Model

- **Zero External Runtime Dependencies:** `mcp/lean_quantum_info_mcp.py` uses only the Python 3.11+ standard library. Optional configuration lives strictly outside the repo in `config.json` in the per-OS config directory (`~/.config/lean-quantum-info/` on Linux, `%APPDATA%\lean-quantum-info\` on Windows, `~/Library/Application Support/lean-quantum-info/` on macOS) or `LQI_CONFIG_PATH` (template in [mcp/config.example.json](mcp/config.example.json)) or environment variables (`LQI_MCP_ENABLED`, `LQI_ALLOW_WRITES`, `LQI_MCP_TOKEN`, `LQI_REPO_ROOT`, `LQI_MCP_PORT`).
- **Loopback-Only & CSRF-Hardened:** HTTP mode binds to `127.0.0.1` by default, rejects any browser `Origin:` header (`403`), emits `Cache-Control: no-store`, requires constant-time Bearer token auth on every request including loopback (`LQI_MCP_TOKEN` or the generated token file), keeps write tools off over HTTP unless `--allow-writes` is given (write + check runs arbitrary code), and enforces a strict repository path sandbox blocking `..` escapes, symlinks outside repo root, `.git/`, `.lake/`, and protected toolchain/manifest files.
- See [SECURITY.md](SECURITY.md) for full details.

---

## Quantum Information in Lean (Upstream Overview)

This repository aims to contain definitions and proofs of basic ideas in quantum information theory. Some major goals, in rough order of difficulty, would be:
 * Defining most notions of "distance", "entropy", "information", "capacity" that occur in the literature.
 * Showing that these reflect the classical notions where applicable
   * For instance, that if you embed a classical probability distribution as a quantum mixed state, then the _classical_ conditional entropy and the _quantum_ conditional entropy are the same number.
 * Strong sub-additivity of von Neumann entropy
 * Holevo's theorem
 * The [LSD theorem](https://en.wikipedia.org/wiki/Quantum_capacity#Hashing_bound_for_Pauli_channels) on quantum capacity
 * Non-additivity of quantum capacity

All of this will be done only in the theory of finite-dimensional Hilbert spaces. Reasons:
* Most quantum information theory is done in this setting anyway. Not to say that the infinite-dimensional work isn't important, just that this is what more researchers spend their time thinking about.
* Infinite-dimensional quantum theory can be [weirdly behaved](https://en.wikipedia.org/wiki/Connes_embedding_problem).
* Dealing with infinite-dimensional quantum theory is just hard. You need e.g. trace-class operators, CTC functions, and people often can't even agree on the definitions. (For instance, does a mixed state necessarily have a finite spectrum? I've seen it both ways.)

Most stuff is in the `QuantumInfo/Finite` folder. There was a _tiny_ bit of infinite-dimensional theory in the `QuantumInfo/InfiniteDim` folder, but it's mostly been cleared out.

The upstream docgen is available on [Alex Meiburg's website](https://ohaithe.re/Lean-QuantumInfo/QuantumInfo.html).

[comment]: # (Upstream note on building docs. It does not work in this fork as is: `lakefile.lean` does not require `doc-gen4`, so the `:docs` facets do not exist. Upstream used `rm -rf .lake/build/doc/QuantumInfo* .lake/build/doc/ClassicalInfo*; lake -R -Kenv=dev build ClassicalInfo:docs QuantumInfo:doc`, then `cd .lake/build/doc; python3 -m http.server`.)

Documentation of the main definitions can be found at [DOC.md](./DOC.md). A majority of the work outlines the major definitions and theorems from Mark Wilde's _Quantum Information Theory_. A correspondence to the definitions and theorems (in the form of a todo-list) is in [TODO.md](./TODO.md).

### Major Goal: Generalized Quantum Stein's Lemma

A major upstream goal of this repository is completing a proof of the [Generalized Quantum Stein's Lemma](https://arxiv.org/abs/2408.02722v1), following the proof in that link. The first milestone is formalizing all the arguments _in that paper_ (while relying on standard or "obvious" results), and the second milestone is filling in all those other results so that the whole theorem is sorry-free.

See the upstream project report at [arXiv:2510.08672](https://arxiv.org/abs/2510.08672).

### Library Stats (Current `v4.32.2` Fork)

Measured via `lqi_overview` across all tracked `.lean` modules (excluding `lakefile.lean`). These are lexical counts of source files: they include modules that do not compile (`QuantumInfo/Experimental.lean`'s `SteinsLemma`, `StatMech`) or that no library imports, and statements whose proof is a `sorry`, so they measure size, not proved results:
 * **82 Modules** (`QuantumInfo`: 71, `ClassicalInfo`: 7, `StatMech`: 4)
 * **29,437 Lines of Lean 4 Code**
 * **2,110 Declarations** (`1,298` theorems, `308` lemmas, `307` defs, `147` instances, `21` structures, `16` abbrevs, `11` classes, `1` opaque, `1` custom axiom `sandwichedRenyiEntropy_DPI_ax` outside PhysProof's closure)
 * **0 custom axioms** across PhysProof's 45-module transitive import closure (**0 `sorry`s** in `QuantumInfo.Finite.Entropy.SSA`, **6 `sorry` lines** in 4 other closure modules affecting 22 closure declarations, see `physproof-closure-sorrys.json` and `QuantumInfoTest/ClosureSorries.lean`)

*(Upstream snapshot as of Sept 29, 2025: 1,059 theorems/lemmas/instances, 248 definitions, 13,992 LOC — not including snippets upstreamed to Mathlib.)*

### Attribution

This repository is released under the MIT License, as found in the [LICENSE](./LICENSE) file. Please cite the upstream library as:

```bibtex
@misc{meiburg2024quantuminfo,
  author = {Meiburg, Alex},
  title = {Quantum Information in Lean},
  year = {2024},
  publisher = {GitHub},
  journal = {GitHub repository},
  howpublished = {\url{https://github.com/Timeroot/Lean-QuantumInfo}},
}
```
or cite [the report](https://arxiv.org/abs/2510.08672) for the Stein's Lemma work in particular. Thanks to all upstream contributors, especially Alex Meiburg, Leonardo Lessa, and Rodolfo Soldati.

---

## AI Authorship & Provenance

This repository reflects three clearly separated layers of provenance:

- **Upstream Library:** Originally authored by Alex Meiburg ([`Timeroot/Lean-QuantumInfo`](https://github.com/Timeroot/Lean-QuantumInfo)) and upstream contributors under the MIT License. This fork is **not** a verbatim copy: the toolchain bumps changed many `.lean` files, `lakefile.lean`, `lake-manifest.json` and `lean-toolchain` (the toolchain moved from upstream's `v4.28.0` to `v4.32.2`; see [`LEAN-MIGRATION.md`](LEAN-MIGRATION.md), and `git diff --stat d7652c8 HEAD -- '*.lean' lakefile.lean lake-manifest.json lean-toolchain` for the exact list against upstream commit `d7652c8`). The proofs the bumps had replaced with `sorry` in `ForMathlib/Majorization.lean` and `ResourceTheory/SteinsLemma.lean` have been restored, and CI rejects any `#print axioms` guard that accepts `sorryAx`. The Majorization proofs and the DPI axiom guard are checked by the default `lake build`; `SteinsLemma.lean` still has unrelated compile errors (it is only in `QuantumInfo/Experimental.lean`), so its restored proofs and its axiom guard are not yet checked by any build.
- **Lean `v4.31.0` → `v4.32.2` Compatibility Migration (August 2026):** Executed during the multi-agent [`PhysProof-early`](https://github.com/mischa-thisness/PhysProof-early) campaign (specifically during the **Claude Fable 5** and **Claude Opus 5 (1M context)** era of August 2026).
- **AI-Native MCP / REST / OpenAPI / SSE Server, Skill, CI & Documentation:** Generated and built by **Gemini 4 Neon (Extra High / XHigh reasoning effort)** in **Google Antigravity**, under the direction and review of Mischa.

---

## Documentation

- [mcp/README.md](mcp/README.md) — MCP stdio & Streamable HTTP setup, 12 tools, 5 resources, 3 prompts, REST/SSE API, and sandbox guardrails.
- [llms.txt](llms.txt) — Concise machine-readable index for LLMs and autonomous theorem-proving agents.
- [AGENTS.md](AGENTS.md) — Developer & coding-agent quick workspace context.
- [skills/lean-quantum-info/SKILL.md](skills/lean-quantum-info/SKILL.md) — Drop-in portable AI agent skill.
- [DOC.md](DOC.md) — Comprehensive mathematical and Lean 4 definition reference.
- [LEAN-MIGRATION.md](LEAN-MIGRATION.md) — Lean `v4.30` → `v4.31` → `v4.32.2` migration notes and fix patterns.
- [TODO.md](TODO.md) — Theorem checklist mapped against Mark Wilde's *Quantum Information Theory*.
- [mcp/config.example.json](mcp/config.example.json) — Optional runtime `config.json` template.
- [CHANGELOG.md](CHANGELOG.md) — Release history and notable changes.
- [SECURITY.md](SECURITY.md) — Security and epistemic soundness policy.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Contribution guidelines and verification checklist.
- [LICENSE](LICENSE) — MIT License.
