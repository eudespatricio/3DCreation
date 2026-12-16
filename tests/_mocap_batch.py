import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))

import autorig
import autorig_pose_natural
import bmesh
import bpy
import mocap_retarget
import postprocess
import postprocess_deform
import postprocess_lod_col
from bpy_extras import anim_utils
from mathutils import Matrix, Quaternion, Vector

dados_in = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
out_path = Path(sys.argv[sys.argv.index("--") + 2])


def _marcos_apose45():
    # L = -X, R = +X, frente = +Y, cima = +Z (45 deg apose exata)
    return {
        "z_min": 0.0, "z_max": 1.80, "altura": 1.80, "cy": 0.0,
        "torso_hw": 0.14, "neck_hw": 0.05,
        "leg_top_z": 0.80, "hip_z": 0.88, "spine_z": 1.00, "spine1_z": 1.12,
        "chest_z": 1.24, "chest_top_z": 1.40, "neck_z": 1.50, "head_top_z": 1.80,
        "knee_z": 0.44, "ankle_z": 0.08,
        "leg_x_L": -0.10, "leg_x_R": 0.10, "foot_x_L": -0.10, "foot_x_R": 0.10,
        "foot_y": 0.14, "toe_y": 0.20,
        "braco_L": {
            "clav_x": -0.06,
            "shoulder": Vector((-0.18, 0.0, 1.38)),
            "elbow": Vector((-0.38, 0.0, 1.18)),
            "wrist": Vector((-0.56, 0.0, 1.00)),
            "tip": Vector((-0.64, 0.0, 0.92)),
        },
        "braco_R": {
            "clav_x": 0.06,
            "shoulder": Vector((0.18, 0.0, 1.38)),
            "elbow": Vector((0.38, 0.0, 1.18)),
            "wrist": Vector((0.56, 0.0, 1.00)),
            "tip": Vector((0.64, 0.0, 0.92)),
        },
    }


def _criar_rig_e_malha(nome_rig, esqueleto, *, com_malha_hum=True):
    ossos = autorig._construir_ossos(esqueleto, _marcos_apose45())
    rig = postprocess.criar_armadura(ossos, nome=nome_rig)
    if not com_malha_hum:
        return rig, None
    bm = bmesh.new()
    # Caixa de corpo + bracos/pernas para dar pesos reais aos ossos
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= 0.25
        v.co.y *= 0.20
        v.co.z = (v.co.z + 0.5) * 1.80
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=3, use_grid_fill=True)
    # Adiciona vertices nas pontas de bracos e pernas para G16/natural_pose
    for b in rig.data.bones:
        bmesh.ops.create_cube(bm, size=0.04, matrix=Matrix.Translation(b.head_local))
    me = bpy.data.meshes.new(f"{nome_rig}_mesh")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(f"{nome_rig}_obj", me)
    bpy.context.scene.collection.objects.link(obj)
    uv = me.uv_layers.new(name="UVMap")
    for lp in me.loops:
        uv.data[lp.index].uv = ((lp.vertex_index % 2) * 0.5, 0.5)
    # Atribui cada vertice ao osso mais proximo
    bone_pts = [(b.name, (b.head_local + b.tail_local) * 0.5) for b in rig.data.bones]
    for bname, _ in bone_pts:
        obj.vertex_groups.new(name=bname)
    for v in me.vertices:
        bname = min(bone_pts, key=lambda bp: (v.co - bp[1]).length)[0]
        obj.vertex_groups[bname].add([v.index], 1.0, "REPLACE")
    obj.parent = rig
    mod = obj.modifiers.new("Arm", "ARMATURE")
    mod.object = rig
    return rig, obj


def _dir_mundo_osso(rig, osso_nome):
    pb = rig.pose.bones[osso_nome]
    return ((rig.matrix_world @ pb.matrix).to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized()


def _ang_vecs_deg(v1, v2):
    d = max(-1.0, min(1.0, float(v1.normalized().dot(v2.normalized()))))
    return math.degrees(math.acos(d))


def _avaliar_frame(rig, acao, frame_idx):
    rig.animation_data_create()
    rig.animation_data.action = acao
    if hasattr(rig.animation_data, "action_slot") and getattr(acao, "slots", None):
        rig.animation_data.action_slot = acao.slots[0]
    bpy.context.scene.frame_set(frame_idx)
    bpy.context.view_layer.update()


bpy.ops.wm.read_factory_settings(use_empty=True)

perfil_g4 = dados_in["perfil_g4"]
perfil_g4_aa = dados_in["perfil_g4_aa"]
perfil_r15 = dados_in["perfil_r15"]

# 1. Rigs de teste: godot-humanoid@1 (45), godot-humanoid-aa@1 (45), r15@1 (natural_14 apos bake)
rig_g4, mesh_g4 = _criar_rig_e_malha("RigG4", "godot-humanoid@1")
rig_aa, mesh_aa = _criar_rig_e_malha("RigAA", "godot-humanoid-aa@1")
rig_r15, mesh_r15 = _criar_rig_e_malha("RigR15", "r15@1")

# Exporta rig_g4 limpo em GLB para round-trip CLI import-anim --alvo
bpy.ops.object.select_all(action="DESELECT")
rig_g4.select_set(True)
mesh_g4.select_set(True)
bpy.context.view_layer.objects.active = rig_g4
postprocess_lod_col.exportar(dados_in["rig_base_glb"], [rig_g4, mesh_g4], True, com_animacao=False)

# Assa pose rest natural 14 deg em r15@1
info_nat = autorig_pose_natural.assar_pose_rest_natural(mesh_r15, rig_r15, angulo_alvo_graus=14.0)

pipe_g4 = dados_in["pipe_g4"]
pipe_aa = dados_in["pipe_aa"]
pipe_r15 = dados_in["pipe_r15"]

res_g4 = mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_g4], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=False)
res_aa = mocap_retarget.retarget_clipes_mocap(rig_aa, [pipe_aa], perfil_g4_aa, aplicar_ik_pes=False, aplicar_ground_clamp=False)
res_r15 = mocap_retarget.retarget_clipes_mocap(rig_r15, [pipe_r15], perfil_r15, aplicar_ik_pes=False, aplicar_ground_clamp=False)

ac_g4 = rig_g4.animation_data.nla_tracks["tpose_raise"].strips[0].action
ac_aa = rig_aa.animation_data.nla_tracks["tpose_raise"].strips[0].action
ac_r15 = rig_r15.animation_data.nla_tracks["tpose_raise"].strips[0].action

conjugacao_diffs = {}
pares_ossos = [
    ("UpperArm.L", "LeftUpperArm"),
    ("LowerArm.L", "LeftLowerArm"),
    ("UpperArm.R", "RightUpperArm"),
    ("UpperLeg.L", "LeftUpperLeg"),
]
tpose_f0_arm_l_err = {}
for fr in (int(round(ac_g4.frame_range[0])), int(round(ac_g4.frame_range[1]))):
    _avaliar_frame(rig_g4, ac_g4, fr)
    _avaliar_frame(rig_aa, ac_aa, fr)
    _avaliar_frame(rig_r15, ac_r15, fr)
    if fr == int(round(ac_g4.frame_range[0])):
        tpose_f0_arm_l_err["g4"] = _ang_vecs_deg(_dir_mundo_osso(rig_g4, "UpperArm.L"), Vector((-1.0, 0.0, 0.0)))
        tpose_f0_arm_l_err["r15"] = _ang_vecs_deg(_dir_mundo_osso(rig_r15, "LeftUpperArm"), Vector((-1.0, 0.0, 0.0)))
    for og, or15 in pares_ossos:
        d_g4_r15 = _ang_vecs_deg(_dir_mundo_osso(rig_g4, og), _dir_mundo_osso(rig_r15, or15))
        d_g4_aa = _ang_vecs_deg(_dir_mundo_osso(rig_g4, og), _dir_mundo_osso(rig_aa, og))
        conjugacao_diffs[f"{og}_f{fr}_g4_r15"] = round(d_g4_r15, 4)
        conjugacao_diffs[f"{og}_f{fr}_g4_aa"] = round(d_g4_aa, 4)

rig_g4.animation_data.action = None
rig_aa.animation_data.action = None
rig_r15.animation_data.action = None

pipe_c_g4 = dados_in["pipe_c_g4"]
pipe_c_r15 = dados_in["pipe_c_r15"]
mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_c_g4], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=False)
mocap_retarget.retarget_clipes_mocap(rig_r15, [pipe_c_r15], perfil_r15, aplicar_ik_pes=False, aplicar_ground_clamp=False)

ac_c_g4 = rig_g4.animation_data.nla_tracks["collapse_2_1"].strips[0].action
ac_c_r15 = rig_r15.animation_data.nla_tracks["collapse_2_1"].strips[0].action
_avaliar_frame(rig_g4, ac_c_g4, 1)
_avaliar_frame(rig_r15, ac_c_r15, 1)

collapse_diffs = {
    "torso_g4_vs_r15": round(_ang_vecs_deg(_dir_mundo_osso(rig_g4, "Chest"), _dir_mundo_osso(rig_r15, "UpperTorso")), 4),
    "arm_l_g4_vs_r15": round(_ang_vecs_deg(_dir_mundo_osso(rig_g4, "UpperArm.L"), _dir_mundo_osso(rig_r15, "LeftUpperArm")), 4),
    "torso_tilt_deg": round(_ang_vecs_deg(_dir_mundo_osso(rig_r15, "UpperTorso"), Vector((0.0, 0.0, 1.0))), 4),
}
rig_g4.animation_data.action = None
rig_r15.animation_data.action = None

pipe_raw = dados_in["pipe_raw"]
pipe_ik = dados_in["pipe_ik"]

mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_raw], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=False)
mocap_retarget.retarget_clipes_mocap(rig_g4, [pipe_ik], perfil_g4, aplicar_ik_pes=True, aplicar_ground_clamp=True)

action_after_retarget_is_none = (rig_g4.animation_data.action is None)

_, _, z_chao = autorig_pose_natural.altura_rig_e_chao(rig_g4)
ac_raw = rig_g4.animation_data.nla_tracks["ik_raw_fk"].strips[0].action
ac_ik = rig_g4.animation_data.nla_tracks["ik_locked"].strips[0].action


def _foot_xy_and_min_z(rig, acao, frame_ids):
    pts_xy = []
    min_z = float("inf")
    mw = rig.matrix_world
    for fr in frame_ids:
        _avaliar_frame(rig, acao, fr)
        pb_l = rig.pose.bones["Foot.L"]
        pos_l = (mw @ pb_l.matrix).translation
        pts_xy.append((float(pos_l.x), float(pos_l.y)))
        for pn in ("Foot.L", "Foot.R", "Toe.L", "Toe.R"):
            pb = rig.pose.bones.get(pn)
            if pb is not None:
                m_w = mw @ pb.matrix
                min_z = min(min_z, float(m_w.translation.z), float((m_w @ Vector((0.0, pb.bone.length, 0.0))).z))
    ref_x, ref_y = pts_xy[0]
    slide = max(math.hypot(x - ref_x, y - ref_y) for x, y in pts_xy)
    return slide, min_z


fr_ik0 = int(round(ac_ik.frame_range[0]))
fr_ik1 = int(round(ac_ik.frame_range[1]))
slide_raw_int, _ = _foot_xy_and_min_z(rig_g4, ac_raw, [fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6])
slide_ik_int, _ = _foot_xy_and_min_z(rig_g4, ac_ik, [fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6])
slide_raw_all, _ = _foot_xy_and_min_z(rig_g4, ac_raw, [fr_ik0 + 2, fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6, fr_ik0 + 7])
slide_ik_all, _ = _foot_xy_and_min_z(rig_g4, ac_ik, [fr_ik0 + 2, fr_ik0 + 3, fr_ik0 + 4, fr_ik0 + 5, fr_ik0 + 6, fr_ik0 + 7])
_, min_z_ik = _foot_xy_and_min_z(rig_g4, ac_ik, list(range(fr_ik0, fr_ik1 + 1)))
rig_g4.animation_data.action = None

# Verificar Blender 5.2.5 Slotted Actions, LINEAR keyframes e NLA muted
track_ik = rig_g4.animation_data.nla_tracks["ik_locked"]
strip_ik = track_ik.strips[0]
has_slots = bool(getattr(ac_ik, "slots", None))
cb = anim_utils.action_get_channelbag_for_slot(ac_ik, ac_ik.slots[0]) if has_slots else None
fcurves_ik = list(cb.fcurves) if cb is not None else []
interps = sorted({kp.interpolation for fc in fcurves_ik for kp in fc.keyframe_points})
slotted_ok = (
    has_slots
    and cb is not None
    and len(fcurves_ik) > 0
    and interps == ["LINEAR"]
    and bool(track_ik.mute)
    and getattr(strip_ik, "action_slot", None) == ac_ik.slots[0]
)

# 4b. Regressao #20: ground clamp em todos sub-frames (sem short-circuit) + IK ciclico em clip_walk.bvh
mocap_retarget.retarget_clipes_mocap(rig_g4, [dados_in["pipe_sub_clamp"]], perfil_g4, aplicar_ik_pes=False, aplicar_ground_clamp=True)
ac_sub = rig_g4.animation_data.nla_tracks["subframe_clamp"].strips[0].action
fr_sub0 = int(round(ac_sub.frame_range[0]))
fr_sub1 = int(round(ac_sub.frame_range[1]))
_, min_z_sub_all = _foot_xy_and_min_z(rig_g4, ac_sub, list(range(fr_sub0, fr_sub1 + 1)))
rig_g4.animation_data.action = None

rig_cyc, mesh_cyc = _criar_rig_e_malha("RigCyc", "godot-humanoid@1")
mocap_retarget.retarget_clipes_mocap(rig_cyc, [dados_in["pipe_walk_cyc"]], perfil_g4, aplicar_ik_pes=True, aplicar_ground_clamp=True)
bpy.ops.object.select_all(action="DESELECT")
rig_cyc.select_set(True)
mesh_cyc.select_set(True)
bpy.context.view_layer.objects.active = rig_cyc
postprocess_lod_col.exportar(dados_in["walk_cyc_glb"], [rig_cyc, mesh_cyc], True, com_animacao=True)

# 5. Teste postprocess_deform.medir_deformacao_animacao: pico em 6.0s entre pontos 1/8 + paridade glb_lbs
bpy.ops.wm.read_factory_settings(use_empty=True)
rig_d, mesh_d = _criar_rig_e_malha("RigDef", "godot-humanoid@1", com_malha_hum=False)
bm_d = bmesh.new()
# Caixa pequena na mao conectada entre Hips e UpperLeg.L para gerar esticamento > 5x ao girar UpperLeg.L 150 deg
ret_leg = bmesh.ops.create_cube(bm_d, size=0.1)
for v in ret_leg["verts"]:
    v.co += Vector((0.10, 0.0, 0.45))
ret_hand = bmesh.ops.create_cube(bm_d, size=0.02)
v_hand = ret_hand["verts"]
for v in v_hand:
    v.co += Vector((0.10, 0.0, 0.25))
me_d = bpy.data.meshes.new("DefMesh")
bm_d.to_mesh(me_d)
bm_d.free()
mesh_d = bpy.data.objects.new("DefMesh", me_d)
bpy.context.scene.collection.objects.link(mesh_d)
uv_d = me_d.uv_layers.new(name="UVMap")
for lp in me_d.loops:
    uv_d.data[lp.index].uv = ((lp.vertex_index % 2) * 0.5, 0.5)
vg_hips = mesh_d.vertex_groups.new(name="Hips")
vg_leg = mesh_d.vertex_groups.new(name="UpperLeg.L")
vg_hips.add(list(range(8)) + [8, 9], 1.0, "REPLACE")
vg_leg.add([10, 11, 12, 13, 14, 15], 1.0, "REPLACE")
mesh_d.parent = rig_d
mod_d = mesh_d.modifiers.new("Arm", "ARMATURE")
mod_d.object = rig_d

rig_d.animation_data_create()
def _criar_acao_spike(rig_obj, nome, kf_degs):
    ac = bpy.data.actions.new(nome)
    rig_obj.animation_data.action = ac
    if hasattr(rig_obj.animation_data, "action_slot") and getattr(ac, "slots", None):
        rig_obj.animation_data.action_slot = ac.slots[0]
    pb = rig_obj.pose.bones["UpperLeg.L"]
    pb.rotation_mode = "QUATERNION"
    for fr, deg in kf_degs:
        pb.rotation_quaternion = Quaternion((1.0, 0.0, 0.0), math.radians(deg))
        pb.keyframe_insert("rotation_quaternion", frame=fr)
    cb = anim_utils.action_get_channelbag_for_slot(ac, ac.slots[0])
    for fc in cb.fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
        fc.update()
    tr = rig_obj.animation_data.nla_tracks.new()
    tr.name = nome
    st = tr.strips.new(nome, 1, ac)
    if hasattr(st, "action_slot") and getattr(ac, "slots", None):
        st.action_slot = ac.slots[0]
    tr.mute = True
    rig_obj.animation_data.action = None
    pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)


bpy.context.scene.render.fps = 24
# 1.0s (24 frames -> 9 amostras, dt=3 frames): pico entre fr 10 e 13 (t=0.4375s -> fr 11.5) nao e amostrado
_criar_acao_spike(rig_d, "spike_1s", ((1, 0.0), (10, 0.0), (11, 150.0), (12, 150.0), (13, 0.0), (25, 0.0)))
# 6.0s (144 frames -> 37 amostras, dt=4 frames): fr 65, 69 entre grade 1/8 (55, 73)
_criar_acao_spike(rig_d, "spike_6s", ((1, 0.0), (59, 0.0), (65, 150.0), (66, 150.0), (69, 150.0), (71, 0.0), (145, 0.0)))
# 20.0s (480 frames -> teto 65 amostras, dt=7.5 frames): k=3 -> fr 1 + 22.5 -> fr 23,24 (t=0.9375s)
_criar_acao_spike(rig_d, "spike_20s", ((1, 0.0), (21, 0.0), (23, 150.0), (24, 150.0), (26, 0.0), (481, 0.0)))

deform_bl_1s = postprocess_deform.medir_deformacao_animacao(
    mesh_d, rig_d, [{"nome": "spike_1s", "duracao_s": 1.0, "frames": 24}]
)
deform_bl = postprocess_deform.medir_deformacao_animacao(
    mesh_d, rig_d, [{"nome": "spike_6s", "duracao_s": 6.0, "frames": 144}]
)
deform_bl_20s = postprocess_deform.medir_deformacao_animacao(
    mesh_d, rig_d, [{"nome": "spike_20s", "duracao_s": 20.0, "frames": 480}]
)
bpy.ops.object.select_all(action="DESELECT")
rig_d.select_set(True)
mesh_d.select_set(True)
bpy.context.view_layer.objects.active = rig_d
postprocess_lod_col.exportar(dados_in["spike_glb"], [rig_d, mesh_d], True, com_animacao=True)

out_path.write_text(json.dumps({
    "info_nat": info_nat,
    "tpose_f0_arm_l_err": tpose_f0_arm_l_err,
    "conjugacao_diffs": conjugacao_diffs,
    "collapse_diffs": collapse_diffs,
    "slide_raw_int": slide_raw_int,
    "slide_ik_int": slide_ik_int,
    "slide_raw_all": slide_raw_all,
    "slide_ik_all": slide_ik_all,
    "z_chao": z_chao,
    "min_z_ik": min_z_ik,
    "min_z_sub_all": min_z_sub_all,
    "action_after_retarget_is_none": action_after_retarget_is_none,
    "slotted_ok": slotted_ok,
    "interps": interps,
    "deform_bl_1s": deform_bl_1s,
    "deform_bl": deform_bl,
    "deform_bl_20s": deform_bl_20s,
}), encoding="utf-8")
