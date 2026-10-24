# Lean 4.36.0-rc1 migration — partial checkpoint

This checkpoint ports the public fork from Lean 4.32.2 to Lean and Mathlib
4.36.0-rc1. It is a **partial source migration**, not a completed consumer build,
full library build, or strict verified-kernel certificate.

## Provenance

- PhysProof original dependency pin: `c5b75059d51f59d1e4ff6107ee1e6a35f0b17773`.
- Reviewed inherited fork base: `38b8b753fe860adff08b7a22e5fdcd1230594c49`.
  The twenty signed intervening commits contain the prior 4.31/4.32 migration;
  their statements and admission changes were reviewed before reuse.
- Mathlib: `625d8914199bc567cca9b91f90e8e5afafa5ae51` (`v4.36.0-rc1`).
- Lean: `4.36.0-rc1`, compiler commit `c9afcddf514a6772bd4d649f7cfc04eff0b9f15e`.

## Changes and preserved scope

Constructor and coercion changes use explicit `Matrix.of`, `NNReal.mk`, and
matrix/finite-sum equalities. Renamed Mathlib APIs and compactness/basis proof
scripts were updated. The Schatten trace Young proof now uses an explicit
spectral double sum and unitary row/column sums. The spectral-ensemble mixture
proof now applies the spectral theorem through matrix extensionality.

All mathematical statements and pre-existing admissions are preserved.
`Commute.log_left` and `Commute.log_right` for Hermitian matrices are renamed
`Commute.log_left'` and `Commute.log_right'` because Mathlib now declares the old
names for its normed-algebra logarithm. Their propositions and automation
attributes are unchanged; scanned dependency and PhysProof sources have no
direct callers of the old names.

Comment/string-stripped lexical counts over tracked Lean source, including
lakefile, are 62 `sorry`, 1 `axiom`, and 0 `native_decide`, unchanged from the
inherited 4.32 base. The original PhysProof pin had 64 `sorry`: two were proved
in inherited history. These are source-token counts, not a kernel audit.

## Validation at this checkpoint

All builds used PhysProof's absolute `scripts/lake-build.sh` wrapper from this
dependency directory with `LEAN_NUM_THREADS=4`, `LAKE_NO_EMIT=1`, and
`LAKE_QUIET=1`. Nine requested targets were:

- `QuantumInfo.Finite.CPTPMap.Bundled`
- `QuantumInfo.Finite.CPTPMap.CPTP`
- `QuantumInfo.Finite.CPTPMap.Unbundled`
- `QuantumInfo.Finite.Entanglement`
- `QuantumInfo.Finite.Entropy.SSA`
- `QuantumInfo.Finite.Entropy.VonNeumann`
- `QuantumInfo.Finite.MState`
- `QuantumInfo.Finite.POVM`
- `QuantumInfo.Finite.Qubit.Basic`

Build 36 exits 1: `QuantumInfo.Finite.CPTPMap.MatrixMap.map_choi_inv` at line61
still has a bundled-coercion simplification goal. The lower matrix/Hermitian
modules, Schatten, MState, and Ensemble compiled successfully in this sequence;
several higher consumer targets have not yet elaborated because of this blocker.
No full registered-library build has been attempted at this checkpoint.
`Relative.lean` has only preliminary limit/PiLp API renames and is not validated.

Exact logs, inherited signed history/diff, and independent read-only review are
preserved in the PhysProof worker receipt directory
`META/lean436-quantuminfo-2026-10-23/` (build01 through build36).

## Parallel continuation

After this checkpoint, an isolated helper may own only
`QuantumInfo/Finite/Entropy/Relative.lean`, preserving its statements and existing
admissions. The main dependency worker continues all other modules. A subsequent
receipt must distinguish nine-consumer success from full-library success and
strict kernel checking.

## Progress after the initial checkpoint

The following source work is validated by wrapper build47 (exit0,
`StatMech` plus eight direct PhysProof imports): `CPTPMap.Bundled`,
`CPTPMap.CPTP`, `CPTPMap.Unbundled`, `Entropy.SSA`, `Entropy.VonNeumann`,
`MState`, `POVM`, and `Qubit.Basic`. This includes all three StatMech source
modules. Channel purification uses explicit pointwise congruence; measurement
and spectral entropy use explicit matrix/eigenvalue equalities; controlled
unitary simplification is restricted to the required entry identities.
Thermodynamic derivative-order and Euclidean measure-equivalence APIs were
updated without changing their statements.

The independently signed LimSupInf helper commit
`b73b6cd301c8ebf64c89427898cd215d83d3a9ee` was reviewed and merged preserving
history. Its two edits remove obsolete explicit arguments to NNReal `zero_le`.
The module passed both its helper build and this worker's build45.

First all-library build43 (`QuantumInfo ClassicalInfo StatMech`) failed in
LimSupInf, ThermoQuantities, Qubit.Basic, and Relative; the first three are now
repaired. Subsequent full StatMech validation exposed and repaired IdealGas.
The ninth direct PhysProof import, `Entanglement`, imports the aggregate
`QuantumInfo.Finite.Entropy`, which includes `Relative`. The isolated Relative
helper is still working. Modules depending on Relative, including
resource-theory/Stein's lemma modules, still require their full elaboration pass.
A complete nine-consumer/full-library success is not yet established.
