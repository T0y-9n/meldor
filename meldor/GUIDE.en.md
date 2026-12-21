# Meldor

## Editable assemblies

Press N in the 3D Viewport and open Meldor. In Object Mode, choose a design and build it. Select any of its parts to work on the assembly. Set the unit scale of the scene to 1.

In the Python console, this example lengthens a hull to 45 m. It opens the saved project as a separate assembly and restores only the original hull to its first revision.

```python
from pathlib import Path
import meldor as m

g = m.create("@hull")
p = m.preview(g, length=45)
m.apply(g, p)
print(m.inspect(g))
path = Path.home() / "hull-45.pmz"
m.save(g, path)
copy = m.open_project(path)
m.extract(path, path.with_suffix(".blend"))
m.extract(path, path.with_suffix(".glb"))
m.extract(path, path.with_suffix(".pma"))
m.restore(g, 0)
```

Use `m.examples()` to list the bundled designs, `m.history(g)` for the revisions and `m.objects(g)` for the part names. If a change would overwrite a part you edited by hand, the operation stops before applying it.

A .pma design holds the dimensions and construction steps and can be up to 4 MiB. A .pmz project keeps the design, history, inspection results, an editable .blend and a GLB together. Keep unrelated objects and external dependencies out of the assembly. Use a new filename when saving or extracting. Integrity checks detect damage but cannot authenticate the author. Only open files you trust.

### Building on Windows

Use the Windows x64 libraries for Blender 5.3.1, Visual Studio 2022 C++ tools, CMake, Python and the Rust MSVC toolchain. Put `rustc` on PATH, enable GMP and `WITH_POLARIS_BOOLEAN=ON`, and build the CMake install target in Release mode. On Windows, rustc compiles the .rt sources written in the Rust dialect of Rattle into a static library linked into the application.

Start `meldor-launcher.exe` in the installation directory. To override the default settings directory, use `MELDOR_USER_CONFIG`. Other operating systems have not been tested.
