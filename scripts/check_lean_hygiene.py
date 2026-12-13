#!/usr/bin/env python3
"""Zero-dependency Lean 4 escape-hatch & copyleft hygiene gate for lean-quantum-info.

Ratified by Executive Council CNL-20261209-2612 (Phase 0): closes the narrow
`ci.yml` axiom-only regex blind spot on existing Lean `v4.32.2` without requiring
a Mathlib toolchain bump.

Uses a nesting-aware Lean 4 lexer (handling `/- ... -/` nested block comments,
`--` line comments, `Char` literals, raw strings `r#"..."#`, `{...}` string
interpolations, and guillemet-escaped identifiers) to enforce strictly ZERO:
  - `implemented_by`, `csimp`, `@[extern]` / `attribute [...] extern`
  - Lean `unsafe` declarations/modifiers (ignoring `@[aesop ... unsafe ...]`)
  - `debug.skipKernelTC`, `trustedArith`, `bv_decide`, `native_decide`
  - `Lean.ofReduceBool`, `Lean.ofReduceNat`, `Lean.trustCompiler`, `enableInitializersExecution`
  - `addDeclCore`, `doCheck := false`, `setEnv`
plus a fail-closed copyleft (`AGPL`/`GPL`/`LGPL`) supply-chain scan across
`lakefile.*`, `lake-manifest.json`, `.gitmodules`, and tracked `.lean` sources.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

AESOP_ATTR_RE = re.compile(r"(?:@\[|\battribute\s*\[)\s*aesop\b(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]")

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("implemented_by", re.compile(r"(?<!`)\bimplemented_by\b")),
    ("csimp", re.compile(r"(?<!`)\bcsimp\b")),
    ("@[extern]", re.compile(r"(?:@\[|\battribute\s*\[)(?:[^\[\]\n]|\[[^\[\]\n]*\])*\bextern\b")),
    ("debug.skipKernelTC", re.compile(r"(?<!`)\b(?:debug\.)?skipKernelTC\b")),
    ("trustedArith", re.compile(r"(?<!`)\btrustedArith\b")),
    ("native_decide", re.compile(r"(?<!`)\bnative_decide\b")),
    ("bv_decide", re.compile(r"(?<!`)\bbv_decide\b")),
    ("Lean.ofReduceBool", re.compile(r"(?<!`)\bLean\.ofReduceBool\b")),
    ("Lean.ofReduceNat", re.compile(r"(?<!`)\bLean\.ofReduceNat\b")),
    ("Lean.trustCompiler", re.compile(r"(?<!`)\bLean\.trustCompiler\b")),
    ("enableInitializersExecution", re.compile(r"(?<!`)\benableInitializersExecution\b")),
    ("addDeclCore", re.compile(r"(?<!`)\baddDeclCore\b")),
    ("doCheck := false", re.compile(r"\bdoCheck\s*:=\s*false\b")),
    ("setEnv", re.compile(r"(?<!`)\bsetEnv\b")),
    ("unsafe", re.compile(r"(?<!`)\bunsafe\b")),
]

COPYLEFT_DENYLIST: list[tuple[str, re.Pattern[str]]] = [
    ("LGPL", re.compile(r"\bLGPL(?:v[23]|-[23](?:\.\d)?)?\b", re.IGNORECASE)),
    ("GPL/AGPL", re.compile(r"\b(?:A?GPL(?:v[23]|-[23](?:\.\d)?)?)\b", re.IGNORECASE)),
]

MANIFEST_FILENAMES = frozenset(
    {
        ".gitmodules",
        "lakefile.toml",
        "lakefile.lean",
        "lake-manifest.json",
    }
)

_CHAR_LIT_RE = re.compile(r"^'(?:\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\.|[^'\\\n])'")


def _is_lean_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch in "_'₀₁₂₃₄₅₆₇₈₉ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ" or (ord(ch) > 127 and not ch.isspace())


def _raw_str_hashes(src: str, pos: int) -> int:
    n = len(src)
    if pos >= n or src[pos] != "r":
        return 0
    if pos > 0 and _is_lean_ident_char(src[pos - 1]):
        return 0
    j = pos + 1
    while j < n and src[j] == "#":
        j += 1
    k = j - (pos + 1)
    return k if (k >= 1 and j < n and src[j] == '"') else 0


def lex_code_only(src: str) -> str:
    """Return code-only view stripping nested comments, line comments, chars, and string bodies."""
    n = len(src)
    out: list[str] = []

    def lex_span(i: int, stop_on_rbrace: bool) -> int:
        depth = 0
        brace_depth = 1 if stop_on_rbrace else 0
        while i < n:
            ch = src[i]
            nxt = src[i + 1] if i + 1 < n else ""
            if depth > 0:
                if ch == "/" and nxt == "-":
                    depth += 1
                    out.append("  ")
                    i += 2
                elif ch == "-" and nxt == "/":
                    depth -= 1
                    out.append("  ")
                    i += 2
                else:
                    out.append("\n" if ch == "\n" else " ")
                    i += 1
                continue

            if stop_on_rbrace:
                if ch == "{":
                    brace_depth += 1
                    out.append("{")
                    i += 1
                    continue
                if ch == "}":
                    brace_depth -= 1
                    out.append("}")
                    i += 1
                    if brace_depth == 0:
                        return i
                    continue

            if ch == "/" and nxt == "-":
                depth = 1
                out.append("  ")
                i += 2
                continue
            if ch == "-" and nxt == "-":
                while i < n and src[i] != "\n":
                    out.append(" ")
                    i += 1
                continue

            raw_k = _raw_str_hashes(src, i)
            if raw_k > 0:
                end_tok = '"' + ("#" * raw_k)
                open_len = 2 + raw_k
                out.append('"' + (" " * (open_len - 1)))
                i += open_len
                while i < n:
                    if src.startswith(end_tok, i):
                        out.append((" " * (len(end_tok) - 1)) + '"')
                        i += len(end_tok)
                        break
                    out.append("\n" if src[i] == "\n" else " ")
                    i += 1
                continue

            if ch == "'" and (i == 0 or not _is_lean_ident_char(src[i - 1])):
                m_ch = _CHAR_LIT_RE.match(src[i:])
                if m_ch:
                    out.append(" " * len(m_ch.group(0)))
                    i += len(m_ch.group(0))
                    continue

            if ch == '"':
                is_interp = i >= 2 and src[i - 1] == "!" and _is_lean_ident_char(src[i - 2])
                out.append('"')
                i += 1
                while i < n:
                    c2 = src[i]
                    if c2 == "\\" and i + 1 < n:
                        out.append(" \n" if src[i + 1] == "\n" else "  ")
                        i += 2
                    elif c2 == '"':
                        out.append('"')
                        i += 1
                        break
                    elif is_interp and c2 == "{":
                        out.append("{")
                        i = lex_span(i + 1, stop_on_rbrace=True)
                    else:
                        out.append("\n" if c2 == "\n" else " ")
                        i += 1
                continue

            if ch == "«":
                out.append(" ")
                i += 1
                while i < n and src[i] != "»":
                    out.append(src[i])
                    i += 1
                if i < n:
                    out.append(" ")
                    i += 1
                continue

            out.append(ch)
            i += 1
        return i

    lex_span(0, stop_on_rbrace=False)
    return "".join(out)


def scan_lean_source(rel: str, src: str) -> list[str]:
    code = lex_code_only(src)
    code_no_aesop = AESOP_ATTR_RE.sub(
        lambda m: "".join("\n" if c == "\n" else " " for c in m.group(0)),
        code,
    )
    findings: list[str] = []
    for label, rx in FORBIDDEN_PATTERNS:
        target = code_no_aesop if label == "unsafe" else code
        for m in rx.finditer(target):
            ln = target.count("\n", 0, m.start()) + 1
            findings.append(f"{rel}:{ln}: forbidden escape hatch `{label}` (`{m.group(0).strip()}`)")
    return findings


def scan_copyleft_text(rel: str, txt: str) -> list[str]:
    findings: list[str] = []
    for label, rx in COPYLEFT_DENYLIST:
        for m in rx.finditer(txt):
            ln = txt.count("\n", 0, m.start()) + 1
            findings.append(f"{rel}:{ln}: forbidden copyleft token `{label}` (`{m.group(0).strip()}`)")
    return findings


def run_self_test() -> None:
    clean = """-- unsafe implemented_by csimp @[extern "x"] native_decide bv_decide
/- outer /- unsafe csimp -/ implemented_by -/
def s := "unsafeHelper native_decide debug.skipKernelTC trustedArith"
def n := `native_decide
@[aesop norm unsafe apply] theorem ok : True := trivial
@[aesop (rule_sets := [finiteness]) unsafe apply] theorem ok2 : True := trivial
attribute [aesop unsafe apply 5% (rule_sets := [Commutes])] ok
"""
    assert scan_lean_source("Clean.lean", clean) == [], f"False positive: {scan_lean_source('Clean.lean', clean)}"
    for label, snippet in [
        ("implemented_by", "@[implemented_by foo] def f : Nat := 0"),
        ("csimp", "@[csimp] theorem t : 0 = 0 := rfl"),
        ("@[extern]", '@[extern "c_impl"] opaque g : Nat -> Nat'),
        ("debug.skipKernelTC", "set_option debug.skipKernelTC true"),
        ("trustedArith", "theorem a : True := by exact trustedArith"),
        ("native_decide", "theorem b : true = true := by native_decide"),
        ("bv_decide", "theorem c : true = true := by bv_decide"),
        ("unsafe", "unsafe def u : Nat := 0"),
        ("unsafe", "@[aesop (rule_sets := [finiteness]) norm] unsafe def u2 : Nat := 0"),
        ("enableInitializersExecution", "def f := Lean.enableInitializersExecution"),
        ("addDeclCore", "def g := env.addDeclCore"),
    ]:
        hits = scan_lean_source("Bad.lean", snippet)
        assert len(hits) == 1 and label in hits[0], f"Missed {label}: {hits}"

    assert scan_copyleft_text("lakefile.lean", 'license := "MIT"\n') == []
    for label, snippet in [
        ("LGPL", 'license = "LGPL-2.1"'),
        ("GPL/AGPL", 'license = "AGPL-3.0-only"'),
    ]:
        hits = scan_copyleft_text("lake-manifest.json", snippet)
        assert any(label in h for h in hits), f"Copyleft self-test missed {label}: {hits}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Static Lean 4 escape-hatch & copyleft hygiene gate")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        run_self_test()

    root = Path(args.root).resolve()
    skip_dirs = {".git", ".lake", "__pycache__", "node_modules", "docs"}
    lean_files: list[Path] = []
    manifest_files: list[Path] = []

    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if any(part in skip_dirs for part in rel_parts):
            continue
        if p.suffix == ".lean":
            lean_files.append(p)
        if p.name in MANIFEST_FILENAMES:
            manifest_files.append(p)

    findings: list[str] = []
    for p in lean_files:
        rel = p.relative_to(root).as_posix()
        txt = p.read_text(encoding="utf-8", errors="replace")
        findings.extend(scan_lean_source(rel, txt))
        findings.extend(scan_copyleft_text(rel, txt))

    for p in manifest_files:
        rel = p.relative_to(root).as_posix()
        txt = p.read_text(encoding="utf-8", errors="replace")
        findings.extend(scan_copyleft_text(rel, txt))

    if findings:
        print(f"Lean hygiene gate FAILED: {len(findings)} finding(s):", file=sys.stderr)
        for f in findings:
            print(f"  - {f}", file=sys.stderr)
        return 1

    print(
        f"Lean escape-hatch & copyleft hygiene gate PASSED "
        f"({len(lean_files)} .lean files + {len(manifest_files)} manifests: 0 escape hatches, 0 copyleft tokens)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
