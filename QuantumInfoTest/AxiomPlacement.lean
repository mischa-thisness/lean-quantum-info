/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo

/-! # Custom axioms are declared only in `QuantumInfo.Axioms`

`#assert_axioms_only_in_axioms_module` fails the build if any module of the default build
(everything `QuantumInfo` imports) declares an `axiom` outside `QuantumInfo.Axioms`. It reads
the elaborated environment, so unlike the lexical scan in CI it cannot be dodged by how the
declaration is written (a docstring on the same line, extra modifiers, a macro). The
`#guard_msgs` below also pins the list of custom axioms, so adding one is a visible change.
-/

open Lean Elab Command

namespace QuantumInfoTest

/-- Fail unless every axiom declared in a local module comes from `QuantumInfo.Axioms`, and
list those axioms. -/
elab "#assert_axioms_only_in_axioms_module" : command => do
  let env ← getEnv
  let roots : List Name := [`QuantumInfo, `ClassicalInfo, `StatMech]
  let mut found : Array Name := #[]
  for (n, c) in env.constants.map₁ do
    let .axiomInfo _ := c | continue
    let some idx := env.getModuleIdxFor? n | continue
    let some m := env.header.moduleNames[idx.toNat]? | continue
    unless roots.any (·.isPrefixOf m) do continue
    if m != `QuantumInfo.Axioms then
      throwError "axiom {n} is declared in {m}; custom axioms belong in QuantumInfo.Axioms"
    found := found.push n
  let sorted := found.qsort (fun a b => a.toString < b.toString)
  logInfo m!"custom axioms: {sorted.toList}"

end QuantumInfoTest

/-- info: custom axioms: [sandwichedRenyiEntropy_DPI_ax] -/
#guard_msgs in
#assert_axioms_only_in_axioms_module
