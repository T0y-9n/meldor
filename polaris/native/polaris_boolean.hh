/* SPDX-License-Identifier: GPL-3.0-or-later */

/* Included inside blender::geometry::boolean, next to the Exact conversion helpers.
 * The arrays in the view are valid only as long as the owner is alive. */
namespace polaris {

struct Input {
  const float (*positions)[3];
  const int *offsets, *corners, *vert_starts, *face_starts;
  size_t nv, nf, nc, count, operation;
};

struct View {
  const float (*positions)[3];
  const int *offsets, *corners, *vert_orig, *face_orig;
  size_t nv, nf, nc;
};

extern "C" void *polaris_boolean(const Input *input, View *view);
extern "C" void polaris_boolean_release(void *owner);

static_assert(sizeof(float3) == 3 * sizeof(float) && sizeof(int) == 4);

static int operation(const meshintersect::BoolOpType mode)
{
  switch (mode) {
    case meshintersect::BoolOpType::Union:
      return 0;
    case meshintersect::BoolOpType::Difference:
      return 1;
    case meshintersect::BoolOpType::Intersect:
      return 2;
    default:
      return -1;
  }
}

static void trace(const char *route, const int op, const int inputs, const int faces)
{
  if (std::getenv("POLARIS_BOOLEAN_TRACE")) {
    std::fprintf(stderr, "POLARIS Boolean %s op=%d inputs=%d faces=%d\n", route, op, inputs, faces);
  }
}

/* An edge trimmed by a cut inherits the source edge's seams and sharpness.
 * The tolerance only identifies attribute sources. It never welds geometry. */
static bool on_segment(const float3 &p, const float3 &a, const float3 &b)
{
  if (p == a || p == b) {
    return true;
  }
  const double3 v = double3(b) - double3(a);
  const double3 w = double3(p) - double3(a);
  const double len_sq = math::dot(v, v);
  const double along = math::dot(v, w);
  if (len_sq == 0.0 || along <= 0.0 || along >= len_sq) {
    return false;
  }
  const double3 residual = w - (along / len_sq) * v;
  return math::dot(residual, residual) <= 1.0e-13 * len_sq;
}

static void transfer(const Mesh &src,
                     const Span<const Mesh *> meshes,
                     const Span<Array<short>> remaps,
                     const MeshOffsets &starts,
                     const Span<int> point_map,
                     const Span<int> face_map,
                     Mesh &dst,
                     Vector<int> *cut_edges)
{
  const bke::AttributeAccessor source = src.attributes();
  bke::MutableAttributeAccessor attrs = dst.attributes_for_write();
  gather_attributes_with_check(source,
                               bke::AttrDomain::Point,
                               bke::AttrDomain::Point,
                               bke::attribute_filter_from_skip_ref({"position"}),
                               point_map,
                               attrs);
  gather_attributes_with_check(source,
                               bke::AttrDomain::Face,
                               bke::AttrDomain::Face,
                               bke::attribute_filter_from_skip_ref({"material_index"}),
                               face_map,
                               attrs);
  if (source.contains("material_index") || !remaps.is_empty()) {
    bke::SpanAttributeWriter indices = attrs.lookup_or_add_for_write_only_span<int>(
        "material_index", bke::AttrDomain::Face);
    if (remaps.is_empty()) {
      const VArraySpan original = *source.lookup<int>("material_index");
      copy_attribute_using_map(original, face_map, indices.span);
    }
    else {
      set_material_from_map(face_map, remaps, meshes, starts, indices.span);
    }
    indices.finish();
  }

  const OffsetIndices original = src.faces();
  const Span<int> orig_verts = src.corner_verts();
  const Span<int> orig_edges = src.corner_edges();
  const Span<float3> orig_points = src.vert_positions();
  const Span<float3> points = dst.vert_positions();
  const Span<int> verts = dst.corner_verts();
  const Span<int> edges = dst.corner_edges();
  const OffsetIndices faces = dst.faces();
  Array<int> corner_map(dst.corners_num, -1);
  Array<int> edge_map(dst.edges_num, -1);
  Array<int> edge_owner(cut_edges ? dst.edges_num : 0, -1);
  for (const int face : faces.index_range()) {
    const int parent = face_map[face];
    const IndexRange src_face = original[parent];
    const IndexRange out_face = faces[face];
    const int owner = cut_edges ? mesh_id_for_face(parent, starts) : -1;
    for (const int corner : out_face) {
      const int edge = edges[corner];
      if (cut_edges) {
        if (edge_owner[edge] == -1) {
          edge_owner[edge] = owner;
        }
        else if (edge_owner[edge] != owner) {
          cut_edges->append(edge);
        }
      }
      const int next = corner == out_face.last() ? out_face.first() : corner + 1;
      const float3 &p = points[verts[corner]];
      const float3 &q = points[verts[next]];
      for (const int c : src_face) {
        const int after = c == src_face.last() ? src_face.first() : c + 1;
        const float3 &a = orig_points[orig_verts[c]];
        const float3 &b = orig_points[orig_verts[after]];
        if (p == a) {
          corner_map[corner] = c;
        }
        if (edge_map[edge] == -1 && on_segment(p, a, b) && on_segment(q, a, b)) {
          edge_map[edge] = orig_edges[c];
        }
      }
    }
  }
  gather_attributes_with_check(source,
                               bke::AttrDomain::Edge,
                               bke::AttrDomain::Edge,
                               bke::attribute_filter_from_skip_ref({".edge_verts"}),
                               edge_map,
                               attrs);
  interpolate_corner_attributes(attrs, source, &dst, &src, corner_map, face_map);
}

static Mesh *solve(const Span<const Mesh *> meshes,
                   const Span<float4x4> transforms,
                   const Span<Array<short>> remaps,
                   const Mesh &joined,
                   const meshintersect::BoolOpType mode,
                   Vector<int> *cut_edges)
{
  const int op = operation(mode);
  if (op < 0 || meshes.size() < 2 || meshes.size() > 128 || joined.verts_num > 32768 ||
      joined.faces_num > 32768 || joined.corners_num > 131072 ||
      (!transforms.is_empty() && transforms[0] != float4x4::identity())) {
    return nullptr;
  }
  const MeshOffsets starts(meshes);
  if (joined.verts_num != starts.vert_start.last() ||
      joined.faces_num != starts.face_start.last() ||
      joined.corners_num != starts.corner_start.last() || joined.faces_num == 0 ||
      !joined.loose_edges().is_empty() || !joined.verts_no_face().is_empty()) {
    return nullptr;
  }
  const Span<float3> positions = joined.vert_positions();
  const Span<int> corners = joined.corner_verts();
  const Span<int> offsets = joined.face_offsets();
  Array<int> flipped;
  if (!transforms.is_empty()) {
    for (const int i : meshes.index_range()) {
      if (!math::is_negative(transforms[i])) {
        continue;
      }
      if (flipped.is_empty()) {
        flipped = Array<int>(corners);
      }
      for (const int f : starts.face_offsets[i]) {
        const IndexRange face = joined.faces()[f];
        std::reverse(flipped.begin() + face.start(), flipped.begin() + face.one_after_last());
      }
    }
  }
  const Input input{reinterpret_cast<const float (*)[3]>(positions.data()),
                    offsets.data(),
                    flipped.is_empty() ? corners.data() : flipped.data(),
                    starts.vert_start.data(),
                    starts.face_start.data(),
                    size_t(joined.verts_num),
                    size_t(joined.faces_num),
                    size_t(joined.corners_num),
                    size_t(meshes.size()),
                    size_t(op)};
  View view{};
  std::unique_ptr<void, decltype(&polaris_boolean_release)> owner(
      polaris_boolean(&input, &view), polaris_boolean_release);
  if (!owner) {
    return nullptr;
  }
  Mesh *result = BKE_mesh_new_nomain(int(view.nv), 0, int(view.nf), int(view.nc));
  BKE_mesh_copy_parameters_for_eval(result, &joined);
  if (view.nf != 0) {
    MutableSpan<float3> output = result->vert_positions_for_write();
    for (const int i : output.index_range()) {
      output[i] = float3(view.positions[i]);
    }
    result->face_offsets_for_write().copy_from(Span<int>(view.offsets, int64_t(view.nf + 1)));
    result->corner_verts_for_write().copy_from(Span<int>(view.corners, int64_t(view.nc)));
    bke::mesh_calc_edges(*result, false, false);
    transfer(joined,
             meshes,
             remaps,
             starts,
             Span<int>(view.vert_orig, int64_t(view.nv)),
             Span<int>(view.face_orig, int64_t(view.nf)),
             *result,
             cut_edges);
    result->tag_loose_verts_none();
  }
  trace("Rattle", op, int(meshes.size()), result->faces_num);
  return result;
}
}  // namespace polaris
