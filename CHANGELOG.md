# Changelog

All notable changes to **Lean-QuantumInfo (PhysProof Compatibility Fork)** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- **Documentation & Sovereign Studio Visuals (`274f840`, `66b136c`):** Added Sovereign Studio hero art, hardware icons, schematics, cross-OS screenshots, and an evergreen README hero banner.

## [v4.32.2-physproof.1] — 2026-11-29

### Added
- **AI-Native MCP, REST, OpenAPI 3.1 & SSE Theorem Server (`0252f5b`, `6d71053`, `43badf0`):**
  - Added loopback-only MCP (stdio + Streamable HTTP), REST API v1, OpenAPI 3.1, and SSE theorem/audit server (`mcp/`), portable AI agent skill, `llms.txt`, `AGENTS.md`, `SECURITY.md`, `CONTRIBUTING.md`, GitHub Actions CI, and verified multi-agent provenance documentation with zero changes to verified `.lean` proof files.

## [Lean v4.32.2 Compatibility Migration] — 2026-08-03

### Changed
- **Lean `v4.30` -> `v4.31.0` -> `v4.32.2` Closure Migration (`6c7d5d0` — `76fbe2a`):** Migrated PhysProof's full `Lean-QuantumInfo` import closure (`Schatten.lean`, `MState.lean`, `Unitary`/`Unbundled`/`Bundled`/`CPTP`, `Dual.lean`, `VonNeumann.lean`, and `SSA.lean`) cleanly onto Lean `v4.31.0` (`47777b5`) and destination toolchain `v4.32.2` (`76fbe2a`), documented in [LEAN-4.31-MIGRATION.md](LEAN-4.31-MIGRATION.md).
