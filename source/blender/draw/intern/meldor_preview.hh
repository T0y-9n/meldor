/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once

#include "DRW_meldor_preview.hh"

#include "BKE_lib_id.hh"
#include "BKE_material.hh"
#include "BKE_object.hh"
#include "BKE_object_types.hh"
#include "BLI_memory_utils.hh"
#include "BLI_vector.hh"
#include "DEG_depsgraph_query.hh"
#include "DNA_mesh_types.h"
#include "DNA_object_types.h"

namespace blender::draw {

/* Keep the proxy and its runtime alive through batch extraction and drawing.
 * Never replace data on a scene object or its evaluated copy. */
struct MeldorDrawPreview {
  Object &original;
  Mesh &mesh;
  Object proxy;
  bke::ObjectRuntime runtime;
  Vector<Material *> materials;
  Vector<char> links;
  bool submitted = false;

  MeldorDrawPreview(Object &object, Mesh &geometry) : original(object), mesh(geometry) {}

  Object *substitute(Object *ob)
  {
    if (ob->type != OB_MESH || DEG_get_original(ob) != &original ||
        ob->mode != OB_MODE_OBJECT || ob->totcol != mesh.totcol)
    {
      return ob;
    }
    if (!submitted) {
      runtime = *ob->runtime;
      proxy = dna::shallow_copy(*ob);
      proxy.runtime = &runtime;
      BKE_object_replace_data_on_shallow_copy(&proxy, &mesh.id);
      /* Resolve object overrides and mesh slots from the evaluated source. Do not
       * link materials between the scene and the isolated preview database. */
      for (int i = 0; i < ob->totcol; i++) {
        materials.append(BKE_object_material_get(ob, short(i + 1)));
        links.append(1);
      }
      proxy.mat = materials.is_empty() ? nullptr : materials.data();
      proxy.matbits = links.is_empty() ? nullptr : links.data();
      submitted = true;
    }
    return &proxy;
  }
};

static thread_local MeldorDrawPreview *active_preview = nullptr;

bool meldor_draw_preview(Object &original, Mesh &mesh, FunctionRef<void()> draw)
{
  if (active_preview || original.type != OB_MESH || original.mode != OB_MODE_OBJECT ||
      !BKE_id_is_in_global_main(&original.id) || BKE_id_is_in_global_main(&mesh.id) ||
      mesh.totcol != original.totcol || mesh.faces_num == 0 || !DEG_is_original(&mesh))
  {
    return false;
  }
  MeldorDrawPreview preview(original, mesh);
  active_preview = &preview;
  BLI_SCOPED_DEFER([&]() { active_preview = nullptr; });
  draw();
  return preview.submitted;
}

}  // namespace blender::draw
