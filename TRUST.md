# Trust Surface & Archival Boundary (`lean-quantum-info`)

> [!IMPORTANT]
> **STATUS: `ARCHIVAL_BASELINE` (Frozen & Retired `2026-12-12`).**
> `mischa-thisness/lean-quantum-info` is a frozen **`leanprover/lean4:v4.32.2`** compatibility fork of `Timeroot/Lean-QuantumInfo` pinned at immutable archival code commit **`98e165e0348c67854470d2e568d4b39310da3a5f`**. Active Layer-6 quantum information formalization lives exclusively in **`PhysProof/QuantumInfo/`** (`leanprover/lean4:v4.36.0`, `CC0-1.0`, zero `sorry`, zero `ClassicalInfo.*` imports from this fork).

> **Schema:** `TRUST-SCHEMA-v1` · **Repo:** `mischa-thisness/lean-quantum-info` · **Layer:** Archival Upstream Fork (`v4.32.2`) · **Status:** `ARCHIVAL_BASELINE` · **License:** `MIT`

---

## 1. Tier A — Archival Boundary Ratchets (Human-Ratified)

<!-- BEGIN TRUST-RATCHETS -->
| Ratchet Key | Op | Bound | Enforcing Gate |
| :--- | :---: | :---: | :--- |
| `archival_status` | `==` | `ARCHIVAL_BASELINE` | Frozen retirement policy (`CNL-20261215-64E6`) |
| `archival_commit_sha` | `==` | `98e165e0348c67854470d2e568d4b39310da3a5f` | `physproof-live/src/source_registry.ts` (`SOURCE_REPO_SPECS.quantuminfo`) & `public/lean_viewer.js` |
| `physproof_closure_custom_axioms` | `==` | `0` | `QuantumInfoTest/Axioms.lean` (`SSA` results depend only on `{propext, Classical.choice, Quot.sound}`) |
| `active_physproof_imports` | `==` | `0` | `PhysProof/lakefile.toml` (zero `vendor/lean-quantuminfo/` dependency) |
<!-- END TRUST-RATCHETS -->

---

## 2. Tier B — Machine-Stamped Archival Snapshot Pins

<!-- BEGIN TRUST-PINS -->
| Pin Key | Value | Primary Source |
| :--- | :--- | :--- |
| `archival_commit_sha` | `98e165e0348c67854470d2e568d4b39310da3a5f` | Frozen `v4.32.2` code snapshot |
| `toolchain` | `leanprover/lean4:v4.32.2` | `lean-toolchain` |
| `lean_files_total` | `91` | All tracked `.lean` files (incl. `lakefile.lean`) |
| `library_modules` | `82` | `QuantumInfo` (`71`), `ClassicalInfo` (`7`), `StatMech` (`4`) |
| `physproof_cleanroom_successor_files` | `15` | `PhysProof/QuantumInfo/**/*.lean` (`v4.36.0`, `CC0-1.0`, zero `sorry`) |
| `closure_sorrys_tracked` | `6` | `physproof-closure-sorrys.json` (none reaching `SSA.lean`) |
<!-- END TRUST-PINS -->

---

## 3. Archival Scope vs Active `PhysProof/QuantumInfo/`

| Dimension | Archival `lean-quantum-info` (This Repo) | Active `PhysProof/QuantumInfo/` (`PhysProof`) |
| :--- | :--- | :--- |
| **Status** | `ARCHIVAL_BASELINE` — read-only historical reference for `ClassicalInfo.*` & `v4.32.2` migration history | `ACTIVE` — canonical clean-room Layer-6 quantum information spine |
| **Lean / Mathlib Toolchain** | `leanprover/lean4:v4.32.2` + Mathlib `v4.32.2` | `leanprover/lean4:v4.36.0` + Mathlib `fc4f59e5` |
| **License** | `MIT` (upstream Copyright (c) 2024 Alex Meiburg) | `CC0-1.0` clean-room |
| **Source Proxy Resolution** | `physproof.thisness.us` routes `ClassicalInfo.*` and `repo=quantuminfo` directly to frozen archival commit `98e165e0348c67854470d2e568d4b39310da3a5f` (with `main` fallback for this archival `TRUST.md`) | `QuantumInfo.*` routes directly to `PhysProof/QuantumInfo/*.lean` (`main`) |
| **Known Archival Gaps** | `QuantumInfo/Finite/Entropy/DPI.lean` carries a tracked `sorry` (`sandwichedRenyiEntropy_DPI_ax` in `QuantumInfo/Axioms.lean`); `SteinsLemma.lean` (`QuantumInfo/Experimental.lean`) and `StatMech` do not compile on `v4.32.2` | `15/15` files compile with `0` `sorry`, `0` custom axioms, and `QuantumInfoParityGate.lean` checks |
