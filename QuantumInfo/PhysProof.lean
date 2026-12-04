/-
Copyright (c) 2025 Alex Meiburg. All rights reserved.
Released under MIT license as described in the file LICENSE.
Authors: Alex Meiburg
-/
import QuantumInfo.Finite.MState
import QuantumInfo.Finite.CPTPMap.Bundled
import QuantumInfo.Finite.CPTPMap.CPTP
import QuantumInfo.Finite.Entropy.VonNeumann
import QuantumInfo.Finite.Entropy.SSA

/-! # The PhysProof import closure

This file is the single definition of the modules that the downstream PhysProof
project imports. Build it with

    lake build QuantumInfo.PhysProof

The documentation, CI and the MCP server's `physproof_closure` build target all
refer to this file; add or remove a module here rather than editing a copied list.
It is also imported by the root `QuantumInfo` module, so the default `lake build`
always covers it.
-/
