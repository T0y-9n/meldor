#ifdef MELDOR_GEOMETRY_ACCEL
#include "BLI_task.hh"
#include "BLI_task_c.hh"
#include <atomic>
extern "C" int workers202();
extern "C" int curve202(int,float,float,float,int,int,void*);
#endif
/* SPDX-FileCopyrightText: 2023 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "BKE_curves.hh"

#include "node_geometry_util.hh"

namespace blender::nodes::node_geo_curve_primitive_star_cc {

static void node_declare(NodeDeclarationBuilder &b)
{
  b.add_input<decl::Int>("Points"_ustr)
      .default_value(8)
      .min(3)
      .max(256)
      .subtype(PROP_UNSIGNED)
      .description("Number of points on each of the circles");
  b.add_input<decl::Float>("Inner Radius"_ustr)
      .default_value(1.0f)
      .min(0.0f)
      .subtype(PROP_DISTANCE)
      .description("Radius of the inner circle; can be larger than outer radius");
  b.add_input<decl::Float>("Outer Radius"_ustr)
      .default_value(2.0f)
      .min(0.0f)
      .subtype(PROP_DISTANCE)
      .description("Radius of the outer circle; can be smaller than inner radius");
  b.add_input<decl::Float>("Twist"_ustr)
      .subtype(PROP_ANGLE)
      .description("The counterclockwise rotation of the inner set of points");
  b.add_output<decl::Geometry>("Curve"_ustr);
  b.add_output<decl::Bool>("Outer Points"_ustr)
      .anonymous_attribute_output()
      .description("An attribute field with a selection of the outer points");
}

#ifdef MELDOR_GEOMETRY_ACCEL
static BLI_NOINLINE bool fill_parallel202(MutableSpan<float3> positions, float inner_radius, float outer_radius, float twist)
{
  const int n202 = int(positions.size());
  if (BLI_task_scheduler_num_threads() >= 8 && n202 >= 131072 && n202 <= 1000000 && workers202() >= 8 && inner_radius>=0 && outer_radius>=0 && inner_radius<=10.0f && outer_radius<=10.0f && twist>=-3.142f && twist<=3.142f) {
    std::atomic<bool> valid{true};
    threading::parallel_for(IndexRange(n202), 16384, [&](IndexRange range) {
      if (!curve202(n202,inner_radius,outer_radius,twist,int(range.start()),int(range.size()),positions.data()+range.start())) {
        valid.store(false);
      }
    });
    if (valid.load()) { return true; }
  }
  return false;
}

#endif
static Curves *create_star_curve(const float inner_radius,
                                 const float outer_radius,
                                 const float twist,
                                 const int points)
{
  Curves *curves_id = bke::curves_new_nomain_single(points * 2, CURVE_TYPE_POLY);
  bke::CurvesGeometry &curves = curves_id->geometry.wrap();
  curves.cyclic_for_write().first() = true;

  MutableSpan<float3> positions = curves.positions_for_write();

#ifdef MELDOR_GEOMETRY_ACCEL

  if (fill_parallel202(positions, inner_radius, outer_radius, twist)) { return curves_id; }
#endif
  const float theta_step = (2.0f * M_PI) / float(points);
  for (const int i : IndexRange(points)) {
    const float x = outer_radius * cos(theta_step * i);
    const float y = outer_radius * sin(theta_step * i);
    positions[i * 2] = {x, y, 0.0f};

    const float inner_x = inner_radius * cos(theta_step * i + theta_step * 0.5f + twist);
    const float inner_y = inner_radius * sin(theta_step * i + theta_step * 0.5f + twist);
    positions[i * 2 + 1] = {inner_x, inner_y, 0.0f};
  }

  return curves_id;
}

static void create_selection_output(CurveComponent &component, const StringRef &r_attribute)
{
  SpanAttributeWriter<bool> selection =
      component.attributes_for_write()->lookup_or_add_for_write_only_span<bool>(r_attribute,
                                                                                AttrDomain::Point);
  for (int i : selection.span.index_range()) {
    selection.span[i] = i % 2 == 0;
  }
  selection.finish();
}

static void node_geo_exec(GeoNodeExecParams params)
{
  Curves *curves = create_star_curve(
      std::max(params.extract_input<float>("Inner Radius"_ustr), 0.0f),
      std::max(params.extract_input<float>("Outer Radius"_ustr), 0.0f),
      params.extract_input<float>("Twist"_ustr),
      std::max(params.extract_input<int>("Points"_ustr), 3));
  GeometrySet output = GeometrySet::from_curves(curves);

  if (std::optional<std::string> outer_points_id =
          params.get_output_anonymous_attribute_id_if_needed("Outer Points"_ustr))
  {
    create_selection_output(output.get_component_for_write<CurveComponent>(), *outer_points_id);
  }
  params.set_output("Curve"_ustr, std::move(output));
}

static void node_register()
{
  static bke::bNodeType ntype;
  geo_node_type_base(&ntype, "GeometryNodeCurveStar"_ustr, GEO_NODE_CURVE_PRIMITIVE_STAR);
  ntype.ui_name = "Star";
  ntype.ui_description =
      "Generate a poly spline in a star pattern by connecting alternating points of two circles";
  ntype.enum_name_legacy = "CURVE_PRIMITIVE_STAR";
  ntype.nclass = NODE_CLASS_GEOMETRY;
  ntype.declare = node_declare;
  ntype.geometry_node_execute = node_geo_exec;
  bke::node_register_type(ntype);
}
NOD_REGISTER_NODE(node_register)

}  // namespace blender::nodes::node_geo_curve_primitive_star_cc
