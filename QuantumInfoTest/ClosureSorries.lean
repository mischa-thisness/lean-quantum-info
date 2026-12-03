/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.PhysProof

/-! # Declarations in the PhysProof closure that use a non-standard axiom

`#closure_nonstandard_axioms` lists every declaration defined in a local module
(`QuantumInfo`, `ClassicalInfo` or `StatMech`) imported by `QuantumInfo.PhysProof`
(the closure includes several `ClassicalInfo` modules) whose type or value depends, directly or
transitively, on an axiom other than `propext`, `Classical.choice` and `Quot.sound`.
The closure defines no axioms of its own, so in practice these are the declarations
that depend on a `sorry`.

The `#guard_msgs` below pins the list, so the build fails whenever it changes. When a
proof removes a `sorry`, delete the names that disappear from the expectation. Never add
a name to it: a new entry means a new `sorry` or axiom reached the closure, which must be
fixed (or recorded in a tracked issue) instead.
-/

open Lean Elab Command

namespace QuantumInfoTest

/-- The roots of this package's libraries; a closure module is any module under one of them. -/
def localLibraryRoots : List Name := [`QuantumInfo, `ClassicalInfo, `StatMech]

/-- The axioms results in the PhysProof closure are allowed to use. -/
def standardAxioms : List Name := [``propext, ``Classical.choice, ``Quot.sound]

/-- Whether constant `n` depends on an axiom outside `standardAxioms`. Memoised across
calls; visits the same constants as `Lean.collectAxioms` (type, value, constructors). -/
partial def usesNonstandardAxiom (env : Environment) (n : Name) :
    StateM (Std.HashMap Name Bool) Bool := do
  if let some b := (← get)[n]? then return b
  -- Mark as visited first so that (mutually) recursive references terminate.
  modify (·.insert n false)
  let deps : Array Name := match env.find? n with
    | none => #[]
    | some (.axiomInfo _) => #[]
    | some (.defnInfo v) => v.type.getUsedConstants ++ v.value.getUsedConstants
    | some (.thmInfo v) => v.type.getUsedConstants ++ v.value.getUsedConstants
    | some (.opaqueInfo v) => v.type.getUsedConstants ++ v.value.getUsedConstants
    | some (.quotInfo _) => #[]
    | some (.ctorInfo v) => v.type.getUsedConstants
    | some (.recInfo v) => v.type.getUsedConstants
    | some (.inductInfo v) => v.type.getUsedConstants ++ v.ctors.toArray
  let isBadAxiom := match env.find? n with
    | some (.axiomInfo _) => !standardAxioms.contains n
    | _ => false
  let r ← if isBadAxiom then pure true else deps.anyM (usesNonstandardAxiom env)
  modify (·.insert n r)
  return r

/-- List the declarations of the PhysProof closure that use a non-standard axiom. -/
elab "#closure_nonstandard_axioms" : command => do
  let env ← getEnv
  let closureMods : Std.HashSet Name := env.header.moduleNames.foldl (init := {})
    fun s m => if localLibraryRoots.any (·.isPrefixOf m) then s.insert m else s
  let mut bad : Array Name := #[]
  let mut memo : Std.HashMap Name Bool := {}
  for (n, _) in env.constants.map₁.toList do
    if n.isInternalDetail then continue
    let some idx := env.getModuleIdxFor? n | continue
    let some m := env.header.moduleNames[idx.toNat]? | continue
    unless closureMods.contains m do continue
    let (b, memo') := (usesNonstandardAxiom env n).run memo
    memo := memo'
    if b then bad := bad.push n
  let sorted := bad.qsort (fun a b => a.toString < b.toString)
  let lines := sorted.toList.map (fun n => s!"  {n}")
  logInfo m!"{sorted.size} closure declarations use a non-standard axiom:\n{"\n".intercalate lines}"

end QuantumInfoTest

/--
info: 30 closure declarations use a non-standard axiom:
  CPTPMap.dual
  CPTPMap.dual.PTP_POVM
  CPTPMap.dual_pos
  CPTPMap.exp_val_Dual
  CPTPMap.fin_1_piProd
  CPTPMap.piProd
  CPTPMap.piProd_comp
  HermitianMat.lieb_thirring_le_one
  HermitianMat.trace_rpow_add_le
  LinearMap.IsSymmetric.conj_unitary_eigenvalue_equiv
  Matrix.traceNorm_convex
  Matrix.traceNorm_eq_max_tr_U
  Matrix.traceNorm_triangleIneq
  Matrix.traceNorm_triangleIneq'
  MatrixMap.Dual.trace_eq
  MatrixMap.IsCompletelyPositive.dual
  MatrixMap.IsCompletelyPositive.piProd
  MatrixMap.IsHermitianPreserving.dual
  MatrixMap.IsPositive.dual
  MatrixMap.IsTracePreserving.dual
  MatrixMap.dual_Unital
  MatrixMap.dual_choi_matrix
  MatrixMap.dual_choi_matrix_posSemidef_of_posSemidef
  MatrixMap.dual_id
  MatrixMap.dual_kron
  MatrixMap.dual_unique
  MatrixMap.exists_kraus
  MatrixMap.piProd
  MatrixMap.piProd_comp
  Module.Basis.piTensorProduct
-/
#guard_msgs in
#closure_nonstandard_axioms
