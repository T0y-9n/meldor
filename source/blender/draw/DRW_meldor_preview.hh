/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once

#include "BLI_function_ref.hh"

namespace blender {
struct Mesh;
struct Object;

namespace draw {
/** Draw a single editor preview without submitting changes to the dependency graph. */
bool meldor_draw_preview(Object &original, Mesh &mesh, FunctionRef<void()> draw);
}  // namespace draw
}  // namespace blender
