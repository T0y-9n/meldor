# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate distance variants for a selected static mesh."""

import meldor as m

from .meldor_mesh_ui import _localized_error, available, mesh_object, text


_DISTANCE_ERRORS = {
    "A distance model needs at least four triangles and four vertices":
        "距離別モデルには三角形と頂点がそれぞれ4つ以上必要です。",
    "Apply shear on a copy before generating distance models": "コピーでせん断変形を適用してから生成してください。",
    "Triangle count changed during mesh conversion": "メッシュの変換中に三角形数が変わりました。",
    "Choose a static mesh in Object Mode": "オブジェクトモードで静的なメッシュを選択してください。",
    "Choose a static mesh without animation or rigging": "アニメーションやリグのない静的なメッシュを選んでください。",
    "Apply modifiers and realize instances on a copy first":
        "コピーでモディファイアーを適用し、インスタンスを実体化してください。",
    "Distance models support up to 65,536 input triangles": "元のメッシュの三角形数は65,536以下にしてください。",
    "Use 0 < far < medium < 1": "遠距離と中距離の割合は 0 < 遠距離 < 中距離 < 1 にしてください。",
    "Choose a far budget of at least four triangles": "遠距離版の予算は三角形4つ以上にしてください。",
}


_MEDIUM = ("Medium", "中景")
_FAR = ("Far", "遠景")
_UNAVAILABLE = ("Mesh LOD generation is unavailable in this build.",
                "このビルドではメッシュの距離別モデルを生成できません。")
_SELECTION = ("Select an active mesh in Object Mode.", "オブジェクトモードで対象のメッシュを選択してください。")
_STATIC = ("Select a static mesh without a rig, shape keys, or animation.",
           "リグ・シェイプキー・アニメーションのない静的メッシュを選択してください。")
_RATIOS = ("Set percentages so that 0 < Far < Medium < 100.",
           "割合は 0％ ＜ 遠景 ＜ 中景 ＜ 100％ にしてください。")
_ADOPTION = ("Review before use.", "基準を満たさない候補があります。")


def _animated(data):
    animation = getattr(data, "animation_data", None)
    return animation is not None and bool(animation.action or animation.drivers or animation.nla_tracks)


def _target(context):
    if not available("lod_object"):
        return None, _UNAVAILABLE
    obj = mesh_object(context) if context.mode == 'OBJECT' else None
    if obj is None:
        return None, _SELECTION
    if (obj.data.shape_keys is not None or obj.parent_type == 'BONE' or obj.find_armature() is not None
            or _animated(obj) or _animated(obj.data)):
        return None, _STATIC
    return obj, None


def _level_summary(name, level, passed):
    label = text(*name)
    verdict = text("Passed", "達成") if passed else text("Not met", "未達")
    return text("{} {} triangles (max {:.3g} px, {})", "{} {} 三角形（最大 {:.3g} px、{}）").format(
        label, level["triangles"], level["views"]["maximum_px"], verdict)


def _report_result(operator, result):
    try:
        medium, far = result["medium"], result["far"]
        medium_passed = medium["passed"] and medium["views"]["passed"]
        far_passed = far["passed"] and far["views"]["passed"]
        near = text("Near {} triangles", "近景 {} 三角形").format(result["near_triangles"])
        summary = " | ".join((near, _level_summary(_MEDIUM, medium, medium_passed),
                              _level_summary(_FAR, far, far_passed)))
    except (KeyError, TypeError, ValueError):
        operator.report({'WARNING'}, text("Could not read the generation result.", "生成結果を確認できません。"))
        return
    if not (medium_passed and far_passed):
        operator.report({'WARNING'}, text(*_ADOPTION) + " " + summary)
    else:
        operator.report({'INFO'}, summary)



def draw_levels(operator, context):
    layout = operator.layout
    layout.label(text=text("Near: original mesh", "近景には元のメッシュを使います"), translate=False)
    layout.prop(operator, "medium", text=text(*_MEDIUM), translate=False)
    layout.prop(operator, "far", text=text(*_FAR), translate=False)
    _, problem = _target(context)
    if problem or operator.medium <= operator.far:
        layout.label(text=text(*(problem or _RATIOS)), icon='ERROR', translate=False)
    layout.label(text=text("New levels start hidden in the Outliner.",
                           "中景と遠景は非表示で追加します。"), translate=False)


def execute_levels(operator, context):
    source, problem = _target(context)
    if problem:
        operator.report({'ERROR'}, text(*problem))
        return {'CANCELLED'}
    if source != getattr(operator, "_source", source) or getattr(operator, "_source_mode", 'OBJECT') != 'OBJECT':
        operator.report({'ERROR'}, text("Reopen the tool for this mesh.", "対象が変わりました。操作を開き直してください。"))
        return {'CANCELLED'}
    if operator.medium <= operator.far:
        operator.report({'ERROR'}, text(*_RATIOS))
        return {'CANCELLED'}
    try:
        result = m.reduce_object(source, mode="lod", medium=operator.medium / 100,
                                 far=operator.far / 100, context=context)
    except (ValueError, RuntimeError, ReferenceError, ArithmeticError, TypeError, KeyError) as exc:
        operator.report({'ERROR'}, _localized_error(exc, (
            "Distance models could not be created.", "距離別モデルを作成できませんでした。元のメッシュと予算を確認してください。",
        ), _DISTANCE_ERRORS))
        return {'CANCELLED'}
    _report_result(operator, result)
    return {'FINISHED'}


classes = ()
