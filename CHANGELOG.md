# Changelog

All notable changes to **Lean-QuantumInfo (PhysProof Compatibility Fork)** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Documentation
- **Archival `TRUST-SCHEMA-v1` Baseline Contract (`CNL-20261215-64E6` Wave 1 — `TRUST.md`):**
  - Added root `TRUST.md` with an explicit **`ARCHIVAL_BASELINE`** banner pinning the frozen `lean4:v4.32.2` (`91`-file) snapshot at commit `98e165e0348c67854470d2e568d4b39310da3a5f` and documenting its clean separation from active `PhysProof/QuantumInfo/` (`v4.36.0`, `15` zero-`sorry` `CC0-1.0` files).

### Deprecated
- **Standalone Fork Archived & Retired (2026-12-12):** Retired `mischa-thisness/lean-quantum-info` as a read-only archive. `PhysProof` no longer consumes this standalone `v4.32.2` compatibility fork (its closure is already integrated on `v4.36.0` and moving to a clean-room `PhysProof.QuantumInfo` replacement); upstream remains `Timeroot/Lean-QuantumInfo`.

### Security
- **Phase 0 Static Lean 4 Escape-Hatch & Copyleft Hygiene Gate (`CNL-20261209-2612` — `scripts/check_lean_hygiene.py`, `.github/workflows/ci.yml`):** Added a zero-dependency nesting-aware Lean 4 lexer and copyleft (`AGPL`/`GPL`/`LGPL`) supply-chain scanner (`--self-test` verified) wired into the `hygiene` CI job on existing Lean `v4.32.2`, closing the narrow stray-axiom regex blind spot without requiring a Mathlib bump.

### Changed
- **Accessible README Technical Explainers (`README.md`):** Added unobtrusive italic conceptual explainers immediately after the header summary and throughout *Highlights*, *Status of the headline results*, *AI Agent & MCP Integration*, *Fork Provenance & PhysProof Compatibility*, *Quick Start*, *Configuration & Security Model*, and *Generalized Quantum Stein's Lemma* — preserving all verified counts, links, and toolchain details.
- **OLED × Google Neon Visual Rebrand & Technical Copy Polish (`README.md`, `docs/assets/`, `llms.txt`, `SECURITY.md`, `mcp/README.md`, `skills/`):** Regenerated hero banner, GitHub social preview, luminous vector icon, architecture blueprint, and showcase frames in true `#000000` OLED Neon styling, and refined repo descriptions, badges, and docs to focus on concrete engineering specifications and technical differentiators.

## [v4.32.2-physproof.3] — 2026-12-05

### Changed
- **Epistemically Aligned Sovereign Studio Visuals (`docs/assets/hero-banner.png`, `social-preview.png`, `architecture.png`, `README.md`):** Re-composited the hero banner, GitHub social preview, and architecture schematic to replace stale `"0 .lean Diffs"`, `"Zero .lean divergence"`, and `"Vendored"` labels with accurate `PhysProof Fork`, `PhysProof Closure (45 Mods)`, `6 closure sorrys ratcheted in CI`, `12 tools`, and `Lean CI + Axiom Guards` telemetry, removing the obsolete image-errata disclaimers from `README.md`.
- **Synced `CHANGELOG.md`:** Documented the full `v4.32.2-physproof.2` audit stack (`PRs #1–#6`) and added top-level `[Changelog](CHANGELOG.md)` navigation in `README.md`.

## [v4.32.2-physproof.2] — 2026-12-04

### Added
- **PhysProof Build Aggregator & Regression Suite (`QuantumInfo/PhysProof.lean`, `QuantumInfoTest/`, `physproof-closure-sorrys.json`):** Added the `QuantumInfo.PhysProof` aggregator so plain `lake build` compiles cleanly, separated uncompiled experimental modules into `QuantumInfo/Experimental.lean`, and added `QuantumInfoTest` (`Axioms.lean`, `API.lean`, `ClosureSorries.lean`) to guard the 12 public SSA results against non-standard axioms and ratchet the 6 closure `sorry` lines downward.
- **Lean & Cross-OS MCP CI (`.github/workflows/ci.yml`):** Added SHA-pinned Lean `v4.32.2` build + `#guard_msgs in #print axioms` CI jobs covering `QuantumInfo.PhysProof`, `QuantumInfo`, `QuantumInfoTest`, and `ClassicalInfo`, plus Linux/macOS/Windows MCP tests on Python 3.11 and 3.14 and Dependabot.
- **MCP Backup, Rollback & Audit History (`mcp/lean_quantum_info_mcp.py`):** Expanded the zero-dependency MCP server to 12 tools / 5 resources (`lqi_list_backups`, `lqi_restore_backup`, `rollback_on_error`, `lqi://history`, stderr logging, and Lean-backed `#print axioms` checks via `lqi_check_module(print_axioms=true)`).

### Fixed & Changed
- **Axiom Isolation & Restated Sorried Lemmas (`36497af`):** Isolated `sandwichedRenyiEntropy_DPI_ax` in `QuantumInfo/Axioms.lean` (never imported by PhysProof's closure), restored Majorization and Stein's Lemma proofs, repaired `Relative`, `DPI`, and 8 additional modules back into the default build, built `piProd` on Mathlib's `PiTensorProduct` basis, and restated/deleted false sorried lemmas (`traceNorm_eq_max_tr_U`, `lieb_thirring_le_one`, `achievesRate_0`, `MatrixMap.exists_kraus`).
- **MCP Auth, Sandbox & Input Hardening (`36497af`):** Enforced mandatory Bearer token auth in HTTP mode (`LQI_MCP_TOKEN` or generated `http-token`), disabled HTTP writes unless `--allow-writes`, validated `Host` headers, hardened path/symlink sandboxing and target allowlisting in `lqi_run_build`, added regex worker isolation, fixed Windows UTF-8 / LF preservation, and added truthful `ok` reporting when `sorry` warnings appear.
- **Documentation & Sovereign Studio Visuals (`274f840`, `66b136c`, `1aa6f16`):** Added Sovereign Studio hero art, hardware icons, schematics, evergreen hero banner, honest headline status table, and Keep-a-Changelog `CHANGELOG.md`.

## [v4.32.2-physproof.1] — 2026-11-29

### Added
- **AI-Native MCP, REST, OpenAPI 3.1 & SSE Theorem Server (`0252f5b`, `6d71053`, `43badf0`):**
  - Added loopback-only MCP (stdio + Streamable HTTP), REST API v1, OpenAPI 3.1, and SSE theorem/audit server (`mcp/`), portable AI agent skill, `llms.txt`, `AGENTS.md`, `SECURITY.md`, `CONTRIBUTING.md`, GitHub Actions CI, and verified multi-agent provenance documentation with zero changes to verified `.lean` proof files.

## [Lean v4.32.2 Compatibility Migration] — 2026-08-03

### Changed
- **Lean `v4.30` -> `v4.31.0` -> `v4.32.2` Closure Migration (`6c7d5d0` — `76fbe2a`):** Migrated PhysProof's full `Lean-QuantumInfo` import closure (`Schatten.lean`, `MState.lean`, `Unitary`/`Unbundled`/`Bundled`/`CPTP`, `Dual.lean`, `VonNeumann.lean`, and `SSA.lean`) cleanly onto Lean `v4.31.0` (`47777b5`) and destination toolchain `v4.32.2` (`76fbe2a`), documented in [LEAN-4.31-MIGRATION.md](LEAN-4.31-MIGRATION.md).
