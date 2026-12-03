/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.ForMathlib.HermitianMat

/-! Lieb's Inequality .. todo -/

variable {m n : Type*} [Fintype m] [Fintype n] {q r : ℝ}

noncomputable section
open ComplexOrder
open Classical
open RealInnerProductSpace

/-- Lieb's concavity theorem: for `q, r ≥ 0` with `q + r ≤ 1`, the map
`(X, Y) ↦ Tr[K Xᵠ K† Yʳ]` is jointly concave on pairs of positive semidefinite matrices.

It is stated on the PSD cone only: `x ^ q` applies `Real.rpow` to every eigenvalue, which is not
the operator power on negative eigenvalues, so concavity over all Hermitian pairs is not Lieb's
theorem. -/
theorem LiebConcavity (K : Matrix n m ℂ) (hq : 0 ≤ q) (hr : 0 ≤ r) (hqr : q + r ≤ 1) :
  let F : (HermitianMat m ℂ × HermitianMat n ℂ) → ℝ :=
      fun (x,y) ↦ ⟪(x ^ q).conj K, y ^ r⟫;
    ConcaveOn ℝ {p | 0 ≤ p.1 ∧ 0 ≤ p.2} F := by
  sorry
