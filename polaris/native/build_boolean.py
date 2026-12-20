# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the Windows static library from the same Rattle modules as the CLI."""

import argparse
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
MODULES = ("boolean", "boolean_cdt", "boolean_check", "boolean_classify",
           "boolean_cut", "loft_exact", "numeric")


def build(out, rustc="rustc"):
    if sys.platform != "win32":
        raise RuntimeError("This build target requires the Windows MSVC toolchain")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    inputs = [HERE.parent / "src" / (name + ".rt") for name in MODULES]
    for src in inputs + [HERE / "stack.rt", HERE / "panel.rt"]:
        first, sep, code = src.read_text(encoding="utf-8").partition("\n")
        if not sep or first != "#![dialect(Rust)]":
            raise ValueError(f"Expected the Rust dialect in {src.name}")
        (out / (src.stem + ".rs")).write_text(code, encoding="utf-8", newline="\n")
    (out / "bridge.rs").write_bytes((HERE / "bridge.rs").read_bytes())
    subprocess.run(
        [str(rustc), "--edition=2021", "--crate-type=staticlib", "--crate-name=polaris_boolean",
         "-C", "opt-level=2", "-C", "overflow-checks=yes", "--print", "native-static-libs",
         "bridge.rs", "-o", "polaris_boolean.lib"],
        cwd=out, check=True,
    )
    return out / "polaris_boolean.lib"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    print(build(args.out, args.rustc))
