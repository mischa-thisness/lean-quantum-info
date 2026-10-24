# Lean 4.36.0-rc1 migration — consumer checkpoint

All nine direct PhysProof consumer targets pass wrapper build54 (exit0,
18,213 jobs). Pinching passes build52, and the full StatMech library passes
build47. Full QuantumInfo and ClassicalInfo validation is still in progress:
FreeState and HypothesisTesting are assigned to an isolated helper, followed
by downstream resource-theory and Stein's lemma elaboration.

## Provenance

- PhysProof original pin: `c5b75059d51f59d1e4ff6107ee1e6a35f0b17773`.
- Reviewed inherited fork base: `38b8b753fe860adff08b7a22e5fdcd1230594c49`.
  Twenty signed intervening commits contain prior 4.31/4.32 migration; their
  statements and admission changes were reviewed before reuse.
- Mathlib: `625d8914199bc567cca9b91f90e8e5afafa5ae51` (`v4.36.0-rc1`).
- Lean: `4.36.0-rc1`, compiler `c9afcddf514a6772bd4d649f7cfc04eff0b9f15e`.

## Preserved scope and compatibility changes

All mathematical statements and existing admissions are preserved. Constructor,
coercion, finite-sum, compactness, basis, differentiation and measure-equivalence
proofs use current Mathlib APIs and explicit equalities. No new admissions,
axioms, unsafe proof escapes, or global backward-elaboration flags were added.

Two public Hermitian-matrix theorem names change from `Commute.log_left` and
`Commute.log_right` to `Commute.log_left'` and `Commute.log_right'`: Mathlib now
uses the old names for its normed-algebra logarithm. The propositions and
attributes remain unchanged; scanned dependency/PhysProof sources have no
direct callers of the old names. Two Relative entropy monotonicity lemmas now
use `@[gcongr only]`; they retain gcongr registration while suppressing new
Mathlib's incompatible automatic grw registration.

Comment/string-stripped lexical counts over tracked Lean source, including
lakefile, remain 62 `sorry`, 1 `axiom`, and 0 `native_decide`, unchanged from
the inherited 4.32 base. The original PhysProof pin had 64 `sorry`: two were
proved in inherited history. These source-token counts are not a kernel audit.

## Validation

All builds use PhysProof's absolute `scripts/lake-build.sh` wrapper from this
dependency directory with `LEAN_NUM_THREADS=4`, `LAKE_NO_EMIT=1`, and
`LAKE_QUIET=1`. Build54 passes these nine explicit targets:

- `QuantumInfo.Finite.CPTPMap.Bundled`
- `QuantumInfo.Finite.CPTPMap.CPTP`
- `QuantumInfo.Finite.CPTPMap.Unbundled`
- `QuantumInfo.Finite.Entanglement`
- `QuantumInfo.Finite.Entropy.SSA`
- `QuantumInfo.Finite.Entropy.VonNeumann`
- `QuantumInfo.Finite.MState`
- `QuantumInfo.Finite.POVM`
- `QuantumInfo.Finite.Qubit.Basic`

These are incremental local elaboration/build results. They are neither an
independent clean rebuild nor strict verified-kernel certification; existing
admissions and the DPI axiom remain present. Full registered-library success
has not yet been established. All failed attempts remain in the PhysProof
worker receipt directory `META/lean436-quantuminfo-2026-10-23/`.

## Parallel work and source review

Signed helper commits were reviewed and merged preserving history:

- `b73b6cd301c8ebf64c89427898cd215d83d3a9ee`: LimSupInf, two obsolete
  `zero_le` arguments removed; its full module passed.
- `e573585dd61399f7c99920372e5b790a003fb600`: Relative entropy, 119 original
  declaration headers and two admissions preserved; full module passed.

An independent source reviewer found no blocking findings in the migration
through the consumer checkpoint, including all 19 Entanglement headers,
24 Pinching headers and 34 DPI headers. FreeState and HypothesisTesting are
frozen for the helper from exact base
`e8d7ddfc3e673b7d538f46b2b0af9f35fdf63900` until their signed handoff.
