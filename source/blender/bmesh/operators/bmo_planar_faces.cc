/* SPDX-FileCopyrightText: 2023 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup bmesh
 *
 * Iteratively flatten 4+ sided faces.
 */

#include "MEM_guardedalloc.h"

#include "BLI_ghash.hh"
#include "BLI_map.hh"
#include "BLI_vector.hh"
#include "BLI_math_geom_c.hh"
#include "BLI_math_vector_c.hh"

#include "bmesh.hh"

#include "intern/bmesh_operators_private.hh" /* own include */

namespace blender {

#define ELE_VERT_ADJUST (1 << 0)
#define ELE_FACE_ADJUST (1 << 1)

struct VertAccum {
  float co[3] = {};
  int co_tot = 0;
};

#ifdef WITH_MELDOR_PLANAR
extern "C" int meldor_planar(float *xyz,
                             size_t vertex_count,
                             const size_t *starts,
                             const size_t *corners,
                             size_t corner_count,
                             const float *normals,
                             const float *centers,
                             size_t face_count,
                             float factor,
                             size_t repeat);

/* Pack only the selected faces. Keep the original loop order and edit-mode
 * planes. Shared vertices get one slot even across disconnected selections. */
static bool meldor_planar_selected(BMOperator *op,
                                   const int faces_num,
                                   const float factor,
                                   const int iterations)
{
  static_assert(sizeof(float3) == sizeof(float) * 3);
  if (faces_num < 64 || iterations < 1 || iterations > 10000) {
    return false;
  }
  Map<BMVert *, size_t> slots;
  Vector<BMVert *> vertices;
  Vector<float3> positions, normals, centers;
  Vector<size_t> starts, corners;
  starts.reserve(int64_t(faces_num) + 1);
  normals.reserve(faces_num);
  centers.reserve(faces_num);
  corners.reserve(int64_t(faces_num) * 4);
  slots.reserve(faces_num);
  vertices.reserve(faces_num);
  positions.reserve(faces_num);
  starts.append(0);
  BMOIter iter;
  BMFace *face;
  BMO_ITER (face, &iter, op->slots_in, "faces", BM_FACE) {
    if (face->len == 3) {
      continue;
    }
    float3 center;
    BM_face_calc_center_median_weighted(face, center);
    centers.append(center);
    normals.append(float3(face->no));
    BMLoop *first = BM_FACE_FIRST_LOOP(face);
    BMLoop *loop = first;
    do {
      BMVert *v = loop->v;
      const size_t next = size_t(vertices.size());
      const size_t index = slots.lookup_or_add(v, next);
      if (index == next) {
        vertices.append(v);
        positions.append(float3(v->co));
      }
      corners.append(index);
    } while ((loop = loop->next) != first);
    starts.append(size_t(corners.size()));
  }
  if (normals.is_empty()) {
    return true;
  }
  if (!meldor_planar(&positions[0].x,
                     vertices.size(),
                     starts.data(),
                     corners.data(),
                     corners.size(),
                     &normals[0].x,
                     &centers[0].x,
                     normals.size(),
                     factor,
                     size_t(iterations)))
  {
    return false;
  }
  for (const int64_t i : vertices.index_range()) {
    copy_v3_v3(vertices[i]->co, positions[i]);
  }
  return true;
}
#endif

void bmo_planar_faces_exec(BMesh *bm, BMOperator *op)
{
  const float fac = BMO_slot_float_get(op->slots_in, "factor");
  const int iterations = BMO_slot_int_get(op->slots_in, "iterations");
  const int faces_num = BMO_slot_buffer_len(op->slots_in, "faces");

#ifdef WITH_MELDOR_PLANAR
  if (meldor_planar_selected(op, faces_num, fac, iterations)) {
    return;
  }
#endif

  const float eps = 0.00001f;
  const float eps_sq = square_f(eps);

  BMOIter oiter;
  BMFace *f;
  float (*faces_center)[3];
  int i, iter_step, shared_vert_num;

  faces_center = MEM_new_array_uninitialized<float[3]>(faces_num, __func__);

  shared_vert_num = 0;
  BMO_ITER_INDEX (f, &oiter, op->slots_in, "faces", BM_FACE, i) {
    BMLoop *l_iter, *l_first;

    if (f->len == 3) {
      continue;
    }

    BM_face_calc_center_median_weighted(f, faces_center[i]);

    l_iter = l_first = BM_FACE_FIRST_LOOP(f);
    do {
      if (!BMO_vert_flag_test(bm, l_iter->v, ELE_VERT_ADJUST)) {
        BMO_vert_flag_enable(bm, l_iter->v, ELE_VERT_ADJUST);
        shared_vert_num += 1;
      }
    } while ((l_iter = l_iter->next) != l_first);

    BMO_face_flag_enable(bm, f, ELE_FACE_ADJUST);
  }

  Map<BMVert *, VertAccum> vaccum_map;
  vaccum_map.reserve(shared_vert_num);

  for (iter_step = 0; iter_step < iterations; iter_step++) {
    bool changed = false;

    BMO_ITER_INDEX (f, &oiter, op->slots_in, "faces", BM_FACE, i) {
      BMLoop *l_iter, *l_first;
      float plane[4];

      if (!BMO_face_flag_test(bm, f, ELE_FACE_ADJUST)) {
        continue;
      }
      BMO_face_flag_disable(bm, f, ELE_FACE_ADJUST);

      BLI_assert(f->len != 3);

/* keep original face data (else we 'move' the face) */
#if 0
      BM_face_normal_update(f);
      BM_face_calc_center_median_weighted(f, f_center);
#endif

      plane_from_point_normal_v3(plane, faces_center[i], f->no);

      l_iter = l_first = BM_FACE_FIRST_LOOP(f);
      do {
        VertAccum &va = vaccum_map.lookup_or_add_default(l_iter->v);
        float co[3];
        closest_to_plane_normalized_v3(co, plane, l_iter->v->co);
        va.co_tot += 1;

        interp_v3_v3v3(va.co, va.co, co, 1.0f / float(va.co_tot));
      } while ((l_iter = l_iter->next) != l_first);
    }

    for (const auto &item : vaccum_map.items()) {
      BMVert *v = item.key;
      const VertAccum &va = item.value;
      BMIter iter;

      if (len_squared_v3v3(v->co, va.co) > eps_sq) {
        BMO_vert_flag_enable(bm, v, ELE_VERT_ADJUST);
        interp_v3_v3v3(v->co, v->co, va.co, fac);
        changed = true;
      }

      /* tag for re-calculation */
      BM_ITER_ELEM (f, &iter, v, BM_FACES_OF_VERT) {
        if (f->len != 3) {
          BMO_face_flag_enable(bm, f, ELE_FACE_ADJUST);
        }
      }
    }

    /* if nothing changed, break out early */
    if (changed == false) {
      break;
    }

    vaccum_map.clear();
  }

  MEM_delete(faces_center);
}

}  // namespace blender
