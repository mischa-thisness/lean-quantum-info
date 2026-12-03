import Lake
open System Lake DSL

package «quantumInfo»

require "mathlib" from git "https://github.com/leanprover-community/mathlib4.git" @ "v4.32.2"

@[default_target]
lean_lib QuantumInfo

lean_lib ClassicalInfo

lean_lib StatMech

/-- Regression checks: axiom guards for the public SSA results, API smoke tests for the
PhysProof closure, and the pinned list of closure declarations that depend on `sorry`. -/
@[default_target]
lean_lib QuantumInfoTest
