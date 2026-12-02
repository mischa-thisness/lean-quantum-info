/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.Finite.Qubit.Basic
import QuantumInfo.Finite.ResourceTheory.FreeState
import QuantumInfo.Finite.ResourceTheory.SteinsLemma
import QuantumInfo.Finite.Capacity
import QuantumInfo.Finite.Ensemble
import QuantumInfo.Finite.Entanglement
import QuantumInfo.Finite.Entropy
import QuantumInfo.Finite.Pinching
import QuantumInfo.Finite.POVM

/-! # Modules outside the default build

The root `QuantumInfo` module, and therefore the default `lake build`, does not
import this file. It collects the modules that currently fail to compile on the
pinned toolchain, or that import one that does:

* failing directly: `Finite.Entropy.Relative`, `ForMathlib.LimSupInf`,
  `Finite.POVM`, `Finite.Qubit.Basic`, `Finite.Ensemble`;
* blocked by those: `Finite.Entropy` (the aggregator) and `Finite.Entropy.DPI`,
  `Finite.Pinching`, `Finite.Capacity`, `Finite.Entanglement`,
  `Finite.ResourceTheory.FreeState`, `Finite.ResourceTheory.HypothesisTesting`
  and `Finite.ResourceTheory.SteinsLemma`.

Build it on its own with `lake build QuantumInfo.Experimental`; it is expected
to fail until those modules are repaired. When a module builds again, move its
import back to `QuantumInfo.lean` and drop it from the lists above.
-/
