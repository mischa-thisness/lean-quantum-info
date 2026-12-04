/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.Finite.ResourceTheory.SteinsLemma

/-! # Modules outside the default build

The root `QuantumInfo` module, and therefore the default `lake build`, does not
import this file. It collects the modules that currently fail to compile on the
pinned toolchain, or that import one that does:

* failing directly: `Finite.ResourceTheory.SteinsLemma` (about 20 errors from
  the Lean 4.31/4.32 bumps; `origin/physproof-lean-4.36` has a partial port).

Build it on its own with `lake build QuantumInfo.Experimental`; it is expected
to fail until those modules are repaired. When a module builds again, move its
import back to `QuantumInfo.lean` and drop it from the lists above.
-/
