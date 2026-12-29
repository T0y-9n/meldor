/* SPDX-FileCopyrightText: 2005 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup modifiers
 */

#include "BLI_array_utils.hh"
#include "BLI_array.hh"

#include "BLI_utildefines.hh"

#include "BLI_math_vector_c.hh"
#include "BLI_rand_c.hh"

#include "BLT_translation.hh"

#include "DNA_mesh_types.h"
#include "DNA_screen_types.h"

#include "DEG_depsgraph_query.hh"

#include "BKE_attribute_legacy_convert.hh"
#include "BKE_customdata.hh"
#include "BKE_mesh.hh"
#include "BKE_modifier.hh"
#include "BKE_scene.hh"

#include "UI_interface_layout.hh"
#include "UI_resources.hh"

#include "RNA_access.hh"
#include "RNA_prototypes.hh"

#include "MOD_ui_common.hh"

namespace blender {

static void init_data(ModifierData *md)
{
  BuildModifierData *bmd = reinterpret_cast<BuildModifierData *>(md);
  INIT_DEFAULT_STRUCT_AFTER(bmd, modifier);
}

static bool depends_on_time(Scene * /*scene*/, ModifierData * /*md*/)
{
  return true;
}

#ifdef MELDOR_GEOMETRY_ACCEL
extern "C" int meldor_build_counts(int points,
                                   int edges,
                                   int faces,
                                   float frame,
                                   float start,
                                   float length,
                                   int reverse,
                                   int output[3]);
#endif

static Mesh *modify_mesh(ModifierData *md, const ModifierEvalContext *ctx, Mesh *mesh)
{
  Mesh *result;
  BuildModifierData *bmd = reinterpret_cast<BuildModifierData *>(md);
  int i, j, k;
  int loops_dst_num = 0;
  /* maps vert indices in old mesh to indices in new mesh */
  Map<int, int> vertHash;
  const int vert_src_num = mesh->verts_num;
  const Span<int2> edges_src = mesh->edges();
  const OffsetIndices faces_src = mesh->faces();
  const Span<int> corner_verts_src = mesh->corner_verts();
  const Span<int> corner_edges_src = mesh->corner_edges();

  const Scene *scene = DEG_get_input_scene(ctx->depsgraph);
  const float frame = BKE_scene_ctime_get(scene);
  const bool reverse = (bmd->flag & MOD_BUILD_FLAG_REVERSE) != 0;
  int counts[3];
#ifdef MELDOR_GEOMETRY_ACCEL
  if (!meldor_build_counts(vert_src_num,
                           int(edges_src.size()),
                           int(faces_src.size()),
                           frame,
                           bmd->start,
                           bmd->length,
                           reverse,
                           counts))
#endif
  {
    float frac = (frame - bmd->start) / bmd->length;
    CLAMP(frac, 0.0f, 1.0f);
    if (reverse) {
      frac = 1.0f - frac;
    }
    counts[0] = int(vert_src_num * frac);
    counts[1] = int(edges_src.size() * frac);
    counts[2] = int(faces_src.size() * frac);
  }
  const int faces_dst_num = counts[2];
  int edges_dst_num = counts[1];

  /* Only one domain determines the order. The natural order needs no index buffer. */
  Array<int> order;
  if ((bmd->flag & MOD_BUILD_FLAG_RANDOMIZE) && (faces_dst_num || edges_dst_num || counts[0])) {
    const int size = faces_dst_num ? int(faces_src.size()) :
                     edges_dst_num ? int(edges_src.size()) : vert_src_num;
    order.reinitialize(size);
    array_utils::fill_index_range<int>(order);
    BLI_array_randomize(order.data(), sizeof(int), size, bmd->seed);
  }
  const auto source_index = [&](const int index) { return order.is_empty() ? index : order[index]; };

  /* In face mode the visible edges are a subset in source order. The reverse
   * map is only needed to remap corners. In edge mode the order is already known. */
  Array<int> edge_sources;
  Array<int> edge_destinations;
  /* if there's at least one face, build based on faces */
  if (faces_dst_num) {
    uintptr_t hash_num;

    /* get the set of all vert indices that will be in the final mesh,
     * mapped to the new indices
     */
    hash_num = 0;
    for (i = 0; i < faces_dst_num; i++) {
      const IndexRange face = faces_src[source_index(i)];
      for (j = 0; j < face.size(); j++) {
        const int vert_i = corner_verts_src[face[j]];
        if (vertHash.add(vert_i, hash_num)) {
          hash_num++;
        }
      }

      loops_dst_num += face.size();
    }
    BLI_assert(hash_num == vertHash.size());

    /* get the set of edges that will be in the new mesh (i.e. all edges
     * that have both verts in the new mesh)
     */
    edge_sources.reinitialize(edges_src.size());
    edge_destinations.reinitialize(edges_src.size());
    edges_dst_num = 0;
    for (const int edge_i : edges_src.index_range()) {
      const int2 &edge = edges_src[edge_i];
      if (vertHash.contains(edge[0]) && vertHash.contains(edge[1])) {
        edge_sources[edges_dst_num] = edge_i;
        edge_destinations[edge_i] = edges_dst_num++;
      }
      else {
        edge_destinations[edge_i] = -1;
      }
    }
  }
  else if (edges_dst_num) {
    uintptr_t hash_num;

    /* get the set of all vert indices that will be in the final mesh,
     * mapped to the new indices
     */
    const int2 *edges = edges_src.data();
    hash_num = 0;
    BLI_assert(hash_num == vertHash.size());
    for (i = 0; i < edges_dst_num; i++) {
      const int2 &edge = edges[source_index(i)];
      if (vertHash.add(edge[0], hash_num)) {
        hash_num++;
      }
      if (vertHash.add(edge[1], hash_num)) {
        hash_num++;
      }
    }
    BLI_assert(hash_num == vertHash.size());
  }
  else {
    const int verts_num = counts[0];

    /* get the set of all vert indices that will be in the final mesh,
     * mapped to the new indices
     */
    for (i = 0; i < verts_num; i++) {
      vertHash.add(source_index(i), i);
    }
  }

  const auto source_edge = [&](const int index) {
    return faces_dst_num ? edge_sources[index] : source_index(index);
  };

  /* now we know the number of verts, edges and faces, we can create the mesh. */
  result = BKE_mesh_new_nomain_from_template(
      mesh, vertHash.size(), edges_dst_num, faces_dst_num, loops_dst_num);
  MutableSpan<int2> result_edges = result->edges_for_write();
  MutableSpan<int> result_face_offsets = result->face_offsets_for_write();
  MutableSpan<int> result_corner_verts = result->corner_verts_for_write();
  MutableSpan<int> result_corner_edges = result->corner_edges_for_write();

  bke::LegacyMeshInterpolator vert_interp(*mesh, *result, bke::AttrDomain::Point);
  bke::LegacyMeshInterpolator edge_interp(*mesh, *result, bke::AttrDomain::Edge);
  bke::LegacyMeshInterpolator face_interp(*mesh, *result, bke::AttrDomain::Face);
  bke::LegacyMeshInterpolator corner_interp(*mesh, *result, bke::AttrDomain::Corner);

  /* copy the vertices across */
  for (const auto &item : vertHash.items()) {
    const int oldIndex = item.key;
    const int newIndex = item.value;
    vert_interp.copy(oldIndex, newIndex, 1);
  }

  /* copy the edges across, remapping indices */
  for (i = 0; i < edges_dst_num; i++) {
    int2 source;
    int2 *dest;
    int oldIndex = source_edge(i);

    source = edges_src[oldIndex];
    dest = &result_edges[i];

    source[0] = vertHash.lookup(source[0]);
    source[1] = vertHash.lookup(source[1]);

    edge_interp.copy(oldIndex, i, 1);
    *dest = source;
  }

  /* copy the faces across, remapping indices */
  k = 0;
  for (i = 0; i < faces_dst_num; i++) {
    const IndexRange src_face = faces_src[source_index(i)];
    result_face_offsets[i] = k;

    face_interp.copy(source_index(i), i, 1);

    corner_interp.copy(src_face.start(), k, src_face.size());

    for (j = 0; j < src_face.size(); j++, k++) {
      const int vert_src = corner_verts_src[src_face[j]];
      const int edge_src = corner_edges_src[src_face[j]];
      result_corner_verts[k] = vertHash.lookup(vert_src);
      BLI_assert(edge_destinations[edge_src] >= 0);
      result_corner_edges[k] = edge_destinations[edge_src];
    }
  }

  /* TODO(sybren): also copy flags & tags? */
  return result;
}

static void panel_draw(const bContext * /*C*/, Panel *panel)
{
  ui::Layout &layout = *panel->layout;

  PointerRNA *ptr = modifier_panel_get_property_pointers(panel, nullptr);

  layout.use_property_split_set(true);

  layout.prop(ptr, "frame_start", UI_ITEM_NONE, std::nullopt, ICON_NONE);
  layout.prop(ptr, "frame_duration", UI_ITEM_NONE, std::nullopt, ICON_NONE);
  layout.prop(ptr, "use_reverse", UI_ITEM_NONE, std::nullopt, ICON_NONE);

  modifier_error_message_draw(layout, ptr);
}

static void random_panel_header_draw(const bContext * /*C*/, Panel *panel)
{
  ui::Layout &layout = *panel->layout;

  PointerRNA *ptr = modifier_panel_get_property_pointers(panel, nullptr);

  layout.prop(ptr, "use_random_order", UI_ITEM_NONE, std::nullopt, ICON_NONE);
}

static void random_panel_draw(const bContext * /*C*/, Panel *panel)
{
  ui::Layout &layout = *panel->layout;

  PointerRNA *ptr = modifier_panel_get_property_pointers(panel, nullptr);

  layout.use_property_split_set(true);

  layout.active_set(RNA_boolean_get(ptr, "use_random_order"));
  layout.prop(ptr, "seed", UI_ITEM_NONE, std::nullopt, ICON_NONE);
}

static void panel_register(ARegionType *region_type)
{
  PanelType *panel_type = modifier_panel_register(region_type, eModifierType_Build, panel_draw);
  modifier_subpanel_register(
      region_type, "randomize", "", random_panel_header_draw, random_panel_draw, panel_type);
}

ModifierTypeInfo modifierType_Build = {
    /*idname*/ "Build",
    /*name*/ N_("Build"),
    /*struct_name*/ "BuildModifierData",
    /*struct_size*/ sizeof(BuildModifierData),
    /*srna*/ &RNA_BuildModifier,
    /*type*/ ModifierTypeType::Nonconstructive,
    /*flags*/ eModifierTypeFlag_AcceptsMesh | eModifierTypeFlag_AcceptsCVs,
    /*icon*/ ICON_MOD_BUILD,

    /*copy_data*/ BKE_modifier_copydata_generic,

    /*deform_verts*/ nullptr,
    /*deform_matrices*/ nullptr,
    /*deform_verts_EM*/ nullptr,
    /*deform_matrices_EM*/ nullptr,
    /*modify_mesh*/ modify_mesh,
    /*modify_geometry_set*/ nullptr,

    /*init_data*/ init_data,
    /*required_data_mask*/ nullptr,
    /*free_data*/ nullptr,
    /*is_disabled*/ nullptr,
    /*update_depsgraph*/ nullptr,
    /*depends_on_time*/ depends_on_time,
    /*depends_on_normals*/ nullptr,
    /*foreach_ID_link*/ nullptr,
    /*foreach_tex_link*/ nullptr,
    /*free_runtime_data*/ nullptr,
    /*panel_register*/ panel_register,
    /*blend_write*/ nullptr,
    /*blend_read*/ nullptr,
    /*foreach_cache*/ nullptr,
    /*foreach_working_space_color*/ nullptr,
};

}  // namespace blender
