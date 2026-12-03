/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.PhysProof

/-! # API smoke tests for the PhysProof closure

`example`s that use the `MState`, `CPTPMap` and von Neumann entropy API the downstream
PhysProof project relies on. A rename, a changed signature or a lost instance in the
closure makes this file fail to build, so the break is caught here rather than
downstream. Add an example when PhysProof starts using a new declaration.
-/

noncomputable section

variable {d d₁ d₂ d₃ : Type*} [Fintype d] [Fintype d₁] [Fintype d₂] [Fintype d₃]
variable [DecidableEq d] [DecidableEq d₁] [DecidableEq d₂] [DecidableEq d₃]

/-! ## States -/

example (ψ₁ : Ket d₁) (ψ₂ : Ket d₂) :
    MState.pure (ψ₁ ⊗ᵠ ψ₂) = MState.pure ψ₁ ⊗ᴹ MState.pure ψ₂ :=
  MState.pure_prod_pure ψ₁ ψ₂

example (ρ₁ : MState d₁) (ρ₂ : MState d₂) : (ρ₁ ⊗ᴹ ρ₂).traceLeft = ρ₂ :=
  MState.traceLeft_prod_eq ρ₁ ρ₂

example (ρ₁ : MState d₁) (ρ₂ : MState d₂) : (ρ₁ ⊗ᴹ ρ₂).traceRight = ρ₁ :=
  MState.traceRight_prod_eq ρ₁ ρ₂

example (ρ : MState (d₁ × d₂)) : ρ.SWAP.traceLeft = ρ.traceRight := MState.traceLeft_SWAP ρ

example (ρ : MState (d₁ × d₂)) : ρ.SWAP.traceRight = ρ.traceLeft := MState.traceRight_SWAP ρ

example (ρ : MState d) : (MState.pure ρ.purify).traceRight = ρ := ρ.purify_spec

example [Nonempty d] : MState d := MState.uniform

example (ρ : MState d) : HermitianMat d ℂ := ρ

/-! ## Channels -/

example [Nonempty d₁] (σ : MState d₂) : CPTPMap d₁ d₂ := CPTPMap.replacement σ

example : CPTPMap (d₁ × d₂) d₂ := CPTPMap.traceLeft

example : CPTPMap (d₁ × d₂) d₁ := CPTPMap.traceRight

example : CPTPMap (d₁ × d₂) (d₂ × d₁) := CPTPMap.SWAP

example : CPTPMap d d := CPTPMap.id

example (Λ₂ : CPTPMap d₂ d₃) (Λ₁ : CPTPMap d₁ d₂) : CPTPMap d₁ d₃ := Λ₂ ∘ₘ Λ₁

example (Λ₁ : CPTPMap d₁ d₂) (Λ₂ : CPTPMap d₃ d) : CPTPMap (d₁ × d₃) (d₂ × d) := Λ₁ ⊗ᶜᵖ Λ₂

example (Λ : CPTPMap d₁ d₂) (ρ : MState d₁) : MState d₂ := Λ ρ

/-! ## Entropy -/

example (ρ : MState d) : 0 ≤ Sᵥₙ ρ := Sᵥₙ_nonneg ρ

example (ρ : MState d) : Sᵥₙ ρ ≤ Real.log (Finset.card Finset.univ (α := d)) := Sᵥₙ_le_log_d ρ

example (ψ : Ket d) : Sᵥₙ (MState.pure ψ) = 0 := Sᵥₙ_of_pure_zero ψ

example (ρ : MState (d₁ × d₂)) : Sᵥₙ ρ.SWAP = Sᵥₙ ρ := Sᵥₙ_of_SWAP_eq ρ

example (ρ : MState (d₁ × d₂)) : Sᵥₙ ρ ≤ Sᵥₙ ρ.traceRight + Sᵥₙ ρ.traceLeft :=
  Sᵥₙ_subadditivity ρ

example (ρ : MState (d₁ × d₂)) : Sᵥₙ ρ.traceRight ≤ Sᵥₙ ρ.traceLeft + Sᵥₙ ρ :=
  Sᵥₙ_triangle_ineq_one_way ρ

example (ρ : MState (d₁ × d₂ × d₃)) :
    Sᵥₙ ρ + Sᵥₙ ρ.traceLeft.traceRight ≤ Sᵥₙ ρ.assoc'.traceRight + Sᵥₙ ρ.traceLeft :=
  Sᵥₙ_strong_subadditivity ρ

example (ρ : MState (d₁ × d₂ × d₃)) : 0 ≤ qcmi ρ := qcmi_nonneg ρ

example (ρ : MState (d₁ × d₂)) : qMutualInfo ρ = Sᵥₙ ρ.traceLeft + Sᵥₙ ρ.traceRight - Sᵥₙ ρ :=
  rfl

example (ρ : MState (d₁ × d₂)) : qConditionalEnt ρ = Sᵥₙ ρ - Sᵥₙ ρ.traceLeft := rfl

end
