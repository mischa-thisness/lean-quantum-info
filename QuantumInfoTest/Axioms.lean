/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.PhysProof

/-! # Axiom guards for the public SSA results

Each guard pins the exact axioms a public result of `QuantumInfo.Finite.Entropy.SSA`
depends on: only `propext`, `Classical.choice` and `Quot.sound`. A `sorry` or a new
axiom anywhere in the PhysProof closure that reaches one of these results makes the
build of this file fail.

Never edit an expectation here to accept another axiom (in particular a `sorry`).
If a guard must change, open an issue that records the regression first.
-/

/-- info: 'Sᵥₙ_wm' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms Sᵥₙ_wm

/-- info: 'Sᵥₙ_strong_subadditivity' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms Sᵥₙ_strong_subadditivity

/-- info: 'Sᵥₙ_subadditivity' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms Sᵥₙ_subadditivity

/-- info: 'Sᵥₙ_pure_tripartite_triangle' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms Sᵥₙ_pure_tripartite_triangle

/-- info: 'Sᵥₙ_triangle_ineq_one_way' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms Sᵥₙ_triangle_ineq_one_way

/-- info: 'Sᵥₙ_triangle_subaddivity' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms Sᵥₙ_triangle_subaddivity

/-- info: 'Sᵥₙ_weak_monotonicity' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms Sᵥₙ_weak_monotonicity

/-- info: 'qConditionalEnt_strong_subadditivity' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms qConditionalEnt_strong_subadditivity

/-- info: 'qMutualInfo_strong_subadditivity' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms qMutualInfo_strong_subadditivity

/-- info: 'qcmi_nonneg' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms qcmi_nonneg

/-- info: 'qcmi_le_2_log_dim' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms qcmi_le_2_log_dim

/-- info: 'qcmi_le_2_log_dim'' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms qcmi_le_2_log_dim'

/-! ## n-fold tensor products of channels

`CPTPMap.piProd` (the `Λ^⊗n` of the capacity definitions) used to rest on a sorried basis
and a sorried trace-preservation proof. These guards keep it and its basic API sorry-free. -/

/-- info: 'CPTPMap.piProd' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms CPTPMap.piProd

/-- info: 'CPTPMap.piProd_id' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms CPTPMap.piProd_id

/-- info: 'CPTPMap.fin_1_piProd' depends on axioms: [propext, Classical.choice, Quot.sound] -/
#guard_msgs in
#print axioms CPTPMap.fin_1_piProd
