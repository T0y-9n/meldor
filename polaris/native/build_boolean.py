# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the Windows static library from the same Rattle modules as the CLI."""

import argparse
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def build(out, rustc="rustc"):
    if sys.platform != "win32":
        raise RuntimeError("This build target requires the Windows MSVC toolchain")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    # Compiler diagnostics can embed the toolchain's installation directory.
    # Remap both path separators, including rustup's Windows paths.
    sysroot = subprocess.check_output([str(rustc), "--print", "sysroot"], text=True).strip()
    remap = []
    for path, label in ((Path(sysroot), "/rust"), (out, "/meldor")):
        for prefix in sorted({str(path), path.as_posix()}):
            remap.extend(["--remap-path-prefix", f"{prefix}={label}"])
    inputs = sorted((HERE.parent / "src").glob("*.rt"))
    for src in inputs + [HERE / "stack.rt", HERE / "panel.rt", HERE / "meldor_command.rt"]:
        first, sep, code = src.read_text(encoding="utf-8").partition("\n")
        if not sep or first != "#![dialect(Rust)]":
            raise ValueError(f"Expected the Rust dialect in {src.name}")
        (out / (src.stem + ".rs")).write_text(code, encoding="utf-8", newline="\n")
    for name in ("bridge.rs", "engine.rs", "command_bridge.rs"):
        (out / name).write_bytes((HERE / name).read_bytes())
    subprocess.run(
        [str(rustc), *remap, "--edition=2021", "--crate-type=staticlib", "--crate-name=polaris_boolean",
         "-C", "opt-level=2", "-C", "overflow-checks=yes", "--print", "native-static-libs",
         "engine.rs", "-o", "polaris_boolean.lib"],
        cwd=out, check=True,
    )
    subprocess.run(
        [str(rustc), *remap, "--edition=2021", "--crate-name=meldor_command",
         "-C", "opt-level=2", "-C", "overflow-checks=yes", "-C", "strip=debuginfo",
         "meldor_command.rs", "-o", "meldor-command.exe"],
        cwd=out, check=True,
    )
    return out / "polaris_boolean.lib"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    print(build(args.out, args.rustc))
