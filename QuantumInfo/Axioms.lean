/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.Finite.Entropy.DPI

/-! # Custom axioms

Every custom `axiom` of this library is declared in this file and nowhere else, so that
depending on one is a visible `import QuantumInfo.Axioms`. A module that does not import
this file (directly or transitively) cannot use any of them.

* `sandwichedRenyiEntropy_DPI_ax`: the data processing inequality for the sandwiched
  Rényi relative entropy with `1 ≤ α`, the statement of `sandwichedRenyiEntropy_DPI`
  (whose proof is a `sorry`). The inequality is a published result (it holds for all
  `α ≥ 1/2`, see Frank and Lieb, arXiv:1306.5358, and Beigi, arXiv:1306.5920), but here it
  is assumed, not machine-checked. The Generalized Quantum Stein's Lemma in
  `QuantumInfo.Finite.ResourceTheory.SteinsLemma` rests on it, through
  `QuantumInfo.Finite.ResourceTheory.HypothesisTesting`.

The PhysProof closure (`QuantumInfo.PhysProof`) must never import this file;
`QuantumInfoTest/ClosureSorries.lean` fails the build if it does. Do not add an axiom
anywhere else: CI requires the `#print axioms` guard below to stay in this file.
-/

/-- The Data Processing Inequality for the sandwiched Rényi relative entropy, assumed as an
axiom. This is exactly the statement of the (unproved) `sandwichedRenyiEntropy_DPI`; delete
this axiom once that theorem is proved and use the theorem instead. -/
axiom sandwichedRenyiEntropy_DPI_ax : type_of% @sandwichedRenyiEntropy_DPI

/--
info: 'sandwichedRenyiEntropy_DPI_ax' depends on axioms: [propext,
 sandwichedRenyiEntropy_DPI_ax,
 Classical.choice,
 Quot.sound]
-/
#guard_msgs in
#print axioms sandwichedRenyiEntropy_DPI_ax
