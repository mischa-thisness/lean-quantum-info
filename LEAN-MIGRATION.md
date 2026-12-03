# Lean v4.30.0-rc1 → v4.31.0 → v4.32.2 migration notes

*(This file covers the whole v4.30.0-rc1 → v4.31.0 → v4.32.2 arc. It used to be
called `LEAN-4.31-MIGRATION.md`; that name is kept as a pointer to this file.)*

Status: **PhysProof's import closure is GREEN on v4.32.2** — the destination
toolchain, not just the v4.31.0 waypoint. All five modules PhysProof imports —
`Finite.MState`, `Finite.CPTPMap.Bundled`, `Finite.CPTPMap.CPTP`,
`Finite.Entropy.VonNeumann`, `Finite.Entropy.SSA` — build with 0 errors
(8699 jobs). "Green" means *compiles*, not *sorry-free*: the 45-module closure
still has 12 lines with `sorry` (13 `sorry` terms) in 7 modules, and 30 closure
declarations depend on them. The per-module counts are tracked in
[`physproof-closure-sorrys.json`](physproof-closure-sorrys.json) (enforced by the
MCP self-test) and the affected declarations in
[`QuantumInfoTest/ClosureSorries.lean`](QuantumInfoTest/ClosureSorries.lean).
`SSA.lean` itself has no `sorry`: its twelve public results depend on
`propext`, `Classical.choice`, `Quot.sound` and nothing else, pinned by
`#guard_msgs` in [`QuantumInfoTest/Axioms.lean`](QuantumInfoTest/Axioms.lean).

The v4.31.0 state is preserved as rev `f970ef4` if it is ever needed; `main` has
moved on to v4.32.2. See **The v4.32.2 hop** below — its break profile shares
almost nothing with 4.31's.

The five files outside PhysProof's closure that were broken during this
migration (56 errors) have since been repaired; only
`ResourceTheory/SteinsLemma.lean` still fails and is kept out of the default
build (see *Remaining out-of-closure breakage* below).

PhysProof itself is untouched — it still pins fork rev `c5b7505` (the 4.30
state) and builds on v4.30.0-rc1. Re-pinning is a separate decision.

## The dominant cause

Lean 4.31 made definitional-equality checking properly respect transparency.
This is **not** name churn. It changes *when `simpa`, `convert`, and `rfl`
succeed*, so each break needs individual reasoning about why two defeq terms
stopped being interchangeable.

## Reusable fix patterns

| Symptom | Cause | Fix |
|---|---|---|
| `simpa … using h` → "Type mismatch: After simplification" | `simpa` now closes at *reducible* transparency | `simpa … using! h` |
| `convert X; tac` → unsolved `case e'_N` / instance equality | `convert` now emits congruence goals for instances and coercions that defeq-at-reducible used to absorb | `convert X <;> first \| rfl \| tac` |
| `rfl` fails on an instance goal (e.g. `Real.instPreorder = …toPreorder`) | same | add an explicit `· rfl` bullet, or `case e'_N => rfl` |
| "has already been declared" | Mathlib upstreamed the lemma | delete the local duplicate |
| `rw [iInf, iSup]` fails | equation theorems no longer usable | `rw [← sInf_range, ← sSup_range]` |
| unqualified `mul_smul` / `smul_mul` / `mul_apply` resolve wrongly | name resolution changed | qualify: `Matrix.smul_mul`, `Module.End.mul_apply` |
| `(deterministic) timeout at whnf` | costlier defeq | `set_option maxHeartbeats N in` (place it **before** the docstring, not between docstring and declaration) |

## Renames encountered

- `Mathlib.Analysis.Matrix` — **deleted**, not merely deprecated → `Mathlib.Analysis.Matrix.Normed`
  (this one deletion cascaded into 29 "bad import" failures)
- `DFunLike.coe_injective'` → `coe_injective` (field renamed; old name survives only as a deprecated alias)
- `LinearOrderedCommMonoidWithZero.zero_le` → `isBot_zero` (now `IsBotZeroClass`)
- `Set.mem_diff` → `Set.mem_sdiff`; `Finset.sum_eq_add_sum_diff_singleton_of_mem` → `…_sdiff_…`
- `*_finset_sum` → `*_finsetSum` family (`AddSubgroup.val_`, `Polynomial.eval_`,
  `continuous_`, `MeasureTheory.integrable_`, `intervalIntegral.integral_`)
- `Real.finset_prod_rpow` → `Real.finsetProd_rpow`
- namespace `unitary` → `Unitary` (e.g. `Unitary.star_mul_self_of_mem`)
- `Matrix.IsHermitian.spectral_theorem` restated via `Unitary.conjStarAlgAut`
  (`conjStarAlgAut_apply` is a `@[simp]` `rfl` lemma)
- `@[gcongr]` lemmas that lack an `f ~ g` hypothesis must now be `@[gcongr only]`

## The hardest single site — `CFC.lean:858` (now fixed)

`typeclass instance problem is stuck: TopologicalSpace ?m` inside
`convert this.comp (show ContinuousWithinAt (fun p => (x₀, p)) T …) ?_ using 1`.

Annotating `p : ℝ` did **not** help. Annotating `x₀ : X` did **not** help. The
undetermined type was deeper inside `ContinuousWithinAt.comp`, reached only by
taking the `show …  from ?_` / `?_` placeholders out of the term entirely and
binding them as typed hypotheses first:

```lean
have hinner : ContinuousWithinAt (fun (p : ℝ) => ((x₀ : X), p)) T ((A x₀).H.eigenvalues i) :=
  ContinuousWithinAt.prodMk continuousWithinAt_const continuousWithinAt_id
have hmaps : Set.MapsTo (fun (p : ℝ) => ((x₀ : X), p)) T (S ×ˢ T) :=
  fun x hx => ⟨hx₀, hx⟩
convert this.comp hinner hmaps using 1 <;> rfl
```

**Generalisable lesson:** when 4.31 reports a stuck instance inside a `convert`
whose arguments are `?_` placeholders, adding type ascriptions *inside* the term
often will not reach the metavariable. Lift each placeholder into a `have` with a
fully written type. That both fixes the elaboration order and documents the proof.

`inner_eq_doubly_stochastic_sum` in `HermitianMat/Inner.lean` now needs
`maxHeartbeats 4000000` (was under the default 200000). Worth revisiting whether
the proof can be made cheaper rather than just given more budget.

## `ResourceTheory/SteinsLemma.lean` — swept in by accident

This file carried pre-existing **uncommitted** WIP from the *previous* (4.30)
upgrade — one sorry closed, two annotated with notes about 4.30's `ring_nf`
change. The stated intent was to leave it untouched and unstaged, since it is
outside PhysProof's import closure and is not this migration's work.

**It was nonetheless committed**, in `b2bc153`, by a broad
`git add -A -- QuantumInfo`. The commit message for `b2bc153` does not mention
it. Nothing was lost or altered — the content is exactly as it was found, and it
is an improvement — but the provenance is now misattributed to a Schatten commit.
Flagged rather than rewritten: history is not worth rewriting for this, but the
record should say what happened.

Lesson, and it is in the project memory already: `git add -A -- <dir>` sweeps
whatever else happens to be dirty in that directory. Stage explicit paths when
there is known unrelated WIP in the tree.

## The second-hardest site — `Proj.lean:108` (now fixed)

`simp +decide [Matrix.sum_apply, mul_comm]` reported "made no progress", with
4.31's note that the target is not type-correct at `instances` transparency.
The printed goal was trivial (`Matrix.sum_apply`, then `mul_comm` under a sum),
but doing those two steps explicitly failed too: the `rw` landed on a *different*
goal than the one printed.

The cause was **positional dispatch**. The preceding line is
`convert … using 1 <;> simp […]`, which fans over every goal the `convert`
produces; whatever survived was then met by a bare positional `simp`. Under 4.31
the `convert` produces a different number/order of goals than it used to, so the
positional tactic addressed the wrong one. Fix — dispatch per goal:

```lean
all_goals
  first
    | rfl
    | simp +decide [ Matrix.sum_apply, mul_comm ]
    | (rw [Matrix.sum_apply]; exact Finset.sum_congr rfl fun _ _ => mul_comm _ _)
    | (simp only [Matrix.sum_apply]; exact Finset.sum_congr rfl fun _ _ => mul_comm _ _)
```

**Generalisable lesson (the single most useful one here):** when a proof breaks
*after* a `convert`, suspect that the goal count or order changed, not that the
mathematics changed. A tactic that "makes no progress" or rewrites the wrong
term is usually addressing a goal that is no longer in that position. Replacing
positional tactics with `all_goals first | …` or named `case … =>` fixes a large
fraction of 4.31 breakage — and is more robust than the original either way.

## The single most useful lesson: positional tactics

By far the most common cause of breakage after the transparency change was not
the mathematics — it was **goal count and order changing after `convert`**.
A proof written as

```lean
convert foo using 1
tac_for_goal_1
tac_for_goal_2
```

breaks when `convert` starts producing an extra congruence goal, because every
subsequent positional tactic now addresses the wrong goal. The symptoms are
misleading: you get "simp made no progress", or a `rw` that reports it cannot
find a pattern that is plainly visible in the goal you were shown — because the
tactic is looking at a *different* goal.

The fix that works nearly every time, and is more robust than the original:

```lean
convert foo using 1
all_goals
  first
    | rfl
    | tac_for_goal_1
    | tac_for_goal_2
```

or name goals explicitly with `case e'_N =>` / `case convert_N =>`.

**And when `convert` exposes a metavariable as its own goal** (e.g. `case
convert_1` whose target is `Matrix d d 𝕜`, not a Prop), stop using `convert`:
state the missing argument as an explicit `have` and apply the lemma directly.
That is what `LogExp.lean`'s `add_posSemidef` site needed.

## `ForMathlib/HermitianMat/Schatten.lean` (**FIXED** — kept for the lessons)

Started at 5 errors; all closed. The two write-ups below are the ones worth
keeping, because each is a distinct 4.31 behaviour.

### `Schatten.lean:34` — `schattenNorm_hermitian_pow` (**FIXED**)

Was a chain of five consecutive `convert`s whose `congr_arg _` metavariables
4.31 no longer resolves. Rewriting it as the actual argument took ~20 minutes
once the definitions were read rather than pattern-matched:

```lean
unfold schattenNorm
congr 1
rw [← Matrix.IsHermitian.cfc_eq]
have hmat : A.mat.conjTranspose * A.mat.conjTranspose.conjTranspose = (A ^ (2 : ℕ)).mat := by
  rw [HermitianMat.mat_pow, sq]
  rw [A.H, A.H]          -- two occurrences: the outer ᴴ and the one nested inside it
rw [hmat, ← HermitianMat.mat_cfc, HermitianMat.cfc_sq_rpow_eq_cfc_rpow A hA p hp,
  ← HermitianMat.trace_eq_re_trace]
rfl                       -- `A ^ p` is definitionally `A.cfc (Real.rpow · p)`
```

The four facts it needed, all of which are `rfl` or one-liners once located:
`Matrix.IsHermitian.cfc_eq : cfc f A = hA.cfc f` (Mathlib),
`HermitianMat.mat_pow : (A ^ n).mat = A.mat ^ n`,
`HermitianMat.mat_cfc : (A.cfc f).mat = cfc f A.mat`,
`HermitianMat.trace_eq_re_trace : A.trace = RCLike.re A.mat.trace`.

**Lesson:** the convert chain was never doing anything subtle — it was hiding a
four-step rewrite behind metavariable guessing. Writing the steps out is shorter,
faster to compile, and says what the proof means.

### `Schatten.lean` — `HermitianMat.trace_young` (**FIXED**)

The last error in the fork, and the one that most rewarded printing the goal
state instead of theorising about it. `trace_state` showed that after the two
leading `convert`s there are **five** goals, two of them bare metavariables:

| goal | target |
|---|---|
| *(untagged)* + `case e'_3` | `⟪A, B⟫_ℝ = ∑ x, λ x * ∑ i, μ i * ‖C x i‖ ^ 2` |
| `case e'_4` | `(A^p).trace/p + (B^q).trace/q = ∑ᵢ∑ⱼ (λᵢ^p/p + μⱼ^q/q)‖Cᵢⱼ‖²` |
| `case convert_1` | `Finset d` — the outer index set |
| `case convert_2` | `d → Finset d` — the inner index set |

**Three fixes, each addressing a different 4.31 behaviour:**

1. **Index sets.** `case convert_1 => exact Finset.univ` /
   `case convert_2 => exact fun _ => Finset.univ`. 4.30 unified these silently.
2. **The two `⟪A,B⟫` goals.** `refine (inner_eq_doubly_stochastic_sum A B).trans ?_`
   then `simp only [Finset.mul_sum, mul_assoc]`. Note `rw` with that lemma does
   **not** work — it opens with `let C := …`, so only `.trans` gets at it.
3. **`e'_4` proved directly.** `congr! 2` no longer splits it (checked at depths
   1–5: one goal every time), so the 4.30 script's two bullets were simply
   wrong. The identity is honest and short once written out: expand with
   `add_mul` + `Finset.sum_add_distrib`, push the `/p` inside with
   `Finset.sum_div`, then use that `C = Uᴴ V` is unitary so its squared-norm row
   and column sums are 1 (`Matrix.unitary_row_sum_norm_sq` /
   `unitary_col_sum_norm_sq`), with `HermitianMat.trace_rpow_eq_sum` on the left.
   The `μ` half — and only that half — genuinely wants `Finset.sum_comm`.

Two API details that cost a build each:
`Unitary.star_mem` must be qualified (bare `star_mem` demands a `StarMemClass`
instance the `unitary` submonoid does not carry); and the `case` blocks must be
ordered so that `e'_4` precedes `e'_3`.

### Cleanup done

The `schattenNorm_trace_as_eigenvalue_sum` site (~line 139) briefly ended
`… <;> first | rfl | skip`. The `skip` was dead — removing it changes nothing,
so `rfl` was closing that goal all along. It now reads `<;> rfl`. Worth the
check: a `| skip` alternative is exactly the shape that can silently hide an
unproved goal, and it should never be left in on the assumption that it is
harmless.


---

# SSA.lean — the last file in the closure (**DONE**)

Green: `ForMathlib/*` (all), `ClassicalInfo/*`, `Finite/Braket`, `Finite/MState`,
`Finite/Unitary`, `Finite/CPTPMap/{Unbundled,Bundled,CPTP,Dual}`,
`Finite/Entropy/VonNeumann`, `Finite/Entropy/SSA`.

SSA went 27 → 17 → 14 → 7 → 5 → **0** in five build cycles. An SSA-only rebuild
is ~23 s, which is the single most useful fact about working on this file: it is
cheap enough to print a goal rather than reason about it, and every cycle below
was driven by the previous cycle's actual error text.

## Before touching SSA, read the patterns table above

Roughly 80 % of everything fixed in this migration was one of five shapes.
The two highest-yield:

- `simpa … using h` → **`simpa … using! h`**
- a proof that breaks *after* a `convert` → the goal count/order changed, so
  positional tactics now address the wrong goal. Use
  `convert X <;> first | rfl | <original tactic>` or name goals with `case … =>`.

**When stuck, run `trace_state`.** Every hard site in this migration gave way
immediately once the goals were printed, and every regression came from
theorising instead. Budget one build for the truth.

**Two traps that cost the most time:**

1. Inside `first | a | b | c`, a *partial* tactic (`congr! 1`, `constructor`)
   counts as SUCCESS while leaving subgoals, so `first` stops and the leftovers
   never reach later alternatives. Symptom: the error jumps out to the enclosing
   `by` and names a goal your alternatives obviously handle. Use only total
   tactics as alternatives, or close the partial one (`congr! 1 <;> rfl`).
2. A `failed to synthesize` whose message *also* mentions a heartbeat timeout is
   a **budget** problem, not a missing instance. Raise
   `synthInstance.maxHeartbeats` and stop hunting for the instance. This alone
   took SSA from 40 errors to 27.

## The correction worth recording: the 27 *did* cluster

The prior note in this file said the 27 errors "do **not** cluster — each wants
its goal read individually." That was wrong, and believing it would have cost a
day. **16 of the 27 were one shape**: 4.31's `convert` emits congruence goals
that defeq-at-reducible used to absorb, and every one of them closes by `rfl`.
Two families:

- *instance equalities* — `Complex.instRing = NormedField.toNormedCommRing.toRing`,
  `Complex.partialOrder = RCLike.toPartialOrder`,
  `Complex.instStarRing = Complex.instRCLike.toStarRing`,
  `Complex.instRing = Complex.instField.toDivisionRing.toRing`;
- *coercion equalities* — `↑A⁻¹ = (↑A)⁻¹` and `↑(A.reindex e) = Matrix.reindex e e ↑A`,
  which are literally `HermitianMat.mat_inv` and `HermitianMat.mat_reindex`,
  **both `@[simp]` and both proved by `rfl`**.

So the highest-yield single edit in this file was appending `<;> rfl` to a
`convert`. That one move (11 sites) took 27 → 14. The lesson generalises: before
reading 27 goals one at a time, read all 27 goal *statements* and sort them.
The doc's own advice — print the goals — pays off at the level of the whole file,
not just the hard site.

The two `IsUnit … .det` sites (`convert Matrix.nonsing_inv_mul _ _` and
`convert Matrix.nonsing_inv_nonsing_inv _ _`) are the same story wearing a
disguise: the extra `rfl` goal *displaced* the side-goal, so the following
`exact isUnit_iff_ne_zero.mpr …` reported a type mismatch against a coercion
equation. Symptom looks like a broken term; cause is goal order.

## The genuinely individual sites (7 of them)

| site | cause | fix |
|---|---|---|
| `V_sigma_isometry` | `simp [V_sigma]` now unfolds `⇑e.symm` to a raw `Prod.swap ∘ Prod.map id Prod.swap`, which no longer matches `Matrix.submatrix_mul_equiv` | drop the `simp`; `unfold` + `Matrix.reindex_apply`, `conjTranspose_submatrix`, `submatrix_mul_equiv` |
| `T₁_isometry` | ditto, via `convert congr_arg (Matrix.reindex …) h_kron` leaving both an entrywise goal *and* `1 = reindex … 1` | same shape as `V_sigma_isometry`: `T₁_mat` reindexes only *columns*, so the summed index is untouched and `submatrix_mul_equiv` applies directly |
| `inner_kron_one_eq_inner_traceRight` | `aesop_cat` drops the `Finset.filter` membership hypotheses before reaching `Finset.sum_bij`'s injectivity goal | keep `aesop_cat` for the other three goals; give injectivity an explicit proof that `simp only [Finset.mem_filter, …] at h₁ h₂` first |
| `inner_one_kron_eq_inner_traceLeft` | new congruence goal `⟪B, M.traceLeft⟫ = ⟪B, (M.reindex prodComm).traceRight⟫` | the file **already contained** this proof inline at the `W_mat` site — lift it to a `have` and dispatch |
| `hermitianMat_log_inv_eq_neg` | `?_` inside `show … from funext fun x => ?_` no longer lands where `x` is in scope, and `convert` reorders the two remaining goals | lift the `?_` to a named `have` (the doc's own CFC lesson), then dispatch per goal |
| `wm_inner_lhs` | `convert congr_arg₂ (· + ·) _ _` exposed **bare `ℝ` metavariables as goals** (`⊢ ℝ`), so `ext` reported "no extensionality theorem for `ℝ`" | stop using `convert`: split with `HermitianMat.inner_add_left` and prove each summand as its own `have` |
| `MState.approx_by_pd` | `convert h_pos_def _ _ _ _ _ ⟨_, _⟩` exposed `Matrix d₁ d₁ ℂ` and `ℝ` metavariables as goals | apply the lemma directly with explicit arguments; rename the two shadowed `h_pos_def`s so both are referenceable |

The last two are the doc's existing rule — *when `convert` exposes a metavariable
as its own goal, stop using `convert`* — and they are the only two sites here
that needed the proof rewritten rather than redispatched.

### A trap this file adds to the list

`Edit`-style substring replacement will happily match a 4-space-indented line
with a 2-space-indented pattern, silently re-indenting the replacement block and
moving tactics out of their enclosing `have`. It surfaced as
`Finset.sum_bij … has type ∑ … = ∑ … but is expected to have type ⟪M, A ⊗ₖ 1⟫ = …`
— i.e. the tactic had escaped one block outward. Build after every batch; the
error is loud but the cause is invisible in the diff.

## The v4.32.2 hop

**Nine files, and a completely different break profile from 4.31.** Where 4.31
was one shape (`convert` emitting `rfl`-able congruence goals), 4.32.2 was six
unrelated ones. Do not carry 4.31 intuitions into it.

| cause | sites | fix |
|---|---|---|
| `Mathlib.Tactic.Positivity`: `Strictness` gained an `Option Q(PartialOrder _)` index | **13** extensions | see idiom below |
| `Mathlib.Topology.Semicontinuous` split into the `…Semicontinuity/` directory | 1 import | → `Mathlib.Topology.Semicontinuity.Basic` |
| **`LeftOrdContinuous` STRENGTHENED** to quantify only over nonempty sets | 1 theorem | genuine new case split — see below |
| `A ^ (-1)` now elaborates the exponent at `ℕ` (reports a missing `Neg ℕ`) | 1 | ascribe `(-1 : ℤ)` |
| `linarith` no longer sees through an unreduced `((fun x => 1) + id) t` | 3 | `simp only [Pi.add_apply, id_eq]` first |
| `convert … using 1` yielding an `Iff` of two props where it used to yield an equality of two functions | 1 | drop the now-inapplicable `ext`; apply the `_iff_` lemma directly |

### The positivity idiom (13 sites — the bulk of the hop)

`Strictness` is now indexed by `Option Q(PartialOrder $α)`, so `.positive` and
`.nonnegative` only typecheck once `pα?` is known to be `some`. The match must be
**the body itself**, with `do` *inside* the branch — a `match` written inside a
`do` block does not refine the expected type, and you get the identical error
back:

```lean
def evalFoo : PositivityExt where eval {_u _α} _zα pα? e :=
  match pα? with | none => pure .none | some _pα => do
  …                                   -- body continues at the SAME indentation
```

For extensions that keep a running `Strictness` value, the argument order also
moved (`Strictness zα e pα?`, `e` before the order instance):
`let mut best : Strictness _zα e (some pα) := .none`.

### `LeftOrdContinuous` — the one real mathematical change

Mathlib now defines it as
`∀ ⦃s⦄ ⦃x⦄, s.Nonempty → IsLUB s x → IsLUB (f '' s) (f x)`.
`LeftOrdContinuous.comp_lowerSemicontinuousOn_strong_assumptions` applied it to
`Set.Iio (f x)` unconditionally and leaned on the empty case being vacuously
fine. That case now needs its own argument, and it has one: `Iio (f x) = ∅` says
`f x` is the minimum of γ, so `f x ≤ f z` everywhere and `Monotone g` alone gives
`y < g (f x) ≤ g (f z)` on all of `univ`. The theorem statement is unchanged.

**This is the only place in the hop where the mathematics moved rather than the
syntax.** Worth checking whether PhysProof uses `LeftOrdContinuous` anywhere
before its own hop.

### The counting lesson: at 4.32 the error count goes UP before it goes down

Fixing a root error *unmasks* its dependents, which had been hidden behind
`bad import`. The sequence for the five target modules was
**2 → 27 → 3 → 6 → 2 → 1 → 2 → 1 → 0**, and the 27 was one file's worth of
positivity extensions that the first fix revealed. An early full-repo build
reported **80 errors of which 72 were `bad import` cascade and only 8 were
real** — and even the 8 were a floor, not a total.

Always split root errors from cascade before quoting a number:

```sh
grep "^error: " build.log | grep -vc "bad import"   # root
grep "^error: " build.log | grep -c  "bad import"   # cascade
```

## Remaining out-of-closure breakage (NOT this migration's work)

Before these modules were split out of the default target, a full `lake build`
of the fork failed with **56 errors in 5 files**, none of which PhysProof
imports and none of which import `SSA.lean`:

| file | errors |
|---|---|
| `QuantumInfo/Finite/Entropy/Relative.lean` | 40 |
| `QuantumInfo/ForMathlib/LimSupInf.lean` | 6 |
| `QuantumInfo/Finite/POVM.lean` | 2 |
| `QuantumInfo/Finite/Qubit/Basic.lean` | 1 |
| `QuantumInfo/Finite/Ensemble.lean` | 1 |

`ResourceTheory/SteinsLemma.lean` is also outside the closure (see the
accidental-commit note above). This breakage was introduced by the fork's own
toolchain bumps (upstream was on `v4.28.0`); it is not inherited upstream debt,
but it does not block PhysProof.

All five files now compile on `v4.32.2`: the fixes were back-ported from the
`origin/physproof-lean-4.36` branch where they applied, and the remaining
`convert` instance-goal failures were closed with the patterns above. The same
was done for the modules that had been hidden behind them (`Entropy/DPI`,
`Pinching`, `Entanglement`, `ResourceTheory/FreeState`,
`ResourceTheory/HypothesisTesting`); no `sorry` was added.

`ResourceTheory/SteinsLemma.lean` still fails (about 20 errors) and is imported
only from `QuantumInfo/Experimental.lean`, which the root `QuantumInfo` module
does not import. Plain `lake build` is therefore green, and `lake build
QuantumInfo.PhysProof` builds exactly the PhysProof closure. Move SteinsLemma
back into `QuantumInfo.lean` once it compiles again.

## After SSA is green

1. `git push forgejo main`. ✅
2. Capture the new fork rev. ✅
3. **Not done — decide first.** In PhysProof: `lean-toolchain` → `v4.31.0`;
   `lakefile.toml` mathlib `rev` → `v4.31.0` and `quantumInfo` `rev` → the new
   fork rev; `lake update`; `lake exe cache get`; full build.
4. PhysProof's own exposure, measured: **244** `simpa … using` sites, **101**
   `convert` sites, 5 `Set.mem_diff`, 2 `rw [iInf]`, zero `coe_injective'`,
   zero `*_finset_sum`. About 4× the fork by size — but PhysProof's proofs are
   hand-written rather than machine-generated, so expect fewer breaks per LOC
   than this fork produced.

   Now that the fork's real cost is known, the honest reading is that the
   `<;> rfl` cluster is the dominant term and it is *mechanical*: the count of
   `convert` sites (101) is a better predictor of PhysProof's work than the
   count of `simpa … using` sites (244), because `using!` is a one-token fix
   while a displaced `convert` goal is a diagnosis. Budget against the 101.
