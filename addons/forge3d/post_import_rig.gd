@tool
extends RefCounted
## Submodulo de sockets, montaria, attachments skinned e CharacterBody3D.


static func _nome_marker_socket(chave: String) -> String:
	var k := chave.strip_edges()
	var mapa := {
		"Hand.R": "Socket_HandR",
		"RightHand": "Socket_HandR",
		"Socket_HandR": "Socket_HandR",
		"Hand.L": "Socket_HandL",
		"LeftHand": "Socket_HandL",
		"Socket_HandL": "Socket_HandL",
		"Back": "Socket_Back",
		"Chest": "Socket_Back",
		"UpperTorso": "Socket_Back",
		"Socket_Back": "Socket_Back",
		"Cape": "Socket_Cape",
		"Socket_Cape": "Socket_Cape",
		"Mount": "Socket_Mount",
		"MountSeat": "Socket_Mount",
		"Socket_Mount": "Socket_Mount",
		"Head": "Socket_Head",
		"Socket_Head": "Socket_Head",
		"Shoulder.L": "Socket_ShoulderL",
		"LeftShoulder": "Socket_ShoulderL",
		"Socket_ShoulderL": "Socket_ShoulderL",
		"Shoulder.R": "Socket_ShoulderR",
		"RightShoulder": "Socket_ShoulderR",
		"Socket_ShoulderR": "Socket_ShoulderR",
	}
	if mapa.has(k):
		return str(mapa[k])
	if k.begins_with("Socket_"):
		return k
	return "Socket_" + k.replace(".", "")


static func _basis_orthonormal_positiva(b: Basis) -> Basis:
	var out := b.orthonormalized()
	if out.determinant() < 0.0:
		out.x = -out.x
	return out


static func _espelhar_basis_yz_det_positivo(b: Basis) -> Basis:
	var mx := Basis(Vector3(-1.0, 0.0, 0.0), Vector3(0.0, 1.0, 0.0), Vector3(0.0, 0.0, 1.0))
	return _basis_orthonormal_positiva(mx * b * mx)


static func _obter_ou_criar_bone_attachment(skel: Skeleton3D, bone_name: String, owner_node: Node) -> BoneAttachment3D:
	for child in skel.get_children():
		if child is BoneAttachment3D and (child as BoneAttachment3D).bone_name == bone_name:
			return child as BoneAttachment3D
	var attachment := BoneAttachment3D.new()
	attachment.name = "BoneAttachment_" + bone_name
	attachment.bone_name = bone_name
	skel.add_child(attachment)
	if owner_node != null:
		attachment.owner = owner_node
	return attachment


static func _configurar_sockets(scene: Node, manifesto: Dictionary) -> void:
	if scene == null:
		return
	var skel: Skeleton3D = scene as Skeleton3D
	if skel == null:
		var skels := scene.find_children("*", "Skeleton3D", true, false)
		if not skels.is_empty():
			skel = skels[0] as Skeleton3D
	if skel == null:
		return

	var sockets_cfg: Dictionary = {}
	var raw_sockets: Variant = manifesto.get("sockets", null)
	if typeof(raw_sockets) == TYPE_DICTIONARY:
		for k in (raw_sockets as Dictionary).keys():
			var item: Variant = (raw_sockets as Dictionary)[k]
			if typeof(item) == TYPE_DICTIONARY:
				sockets_cfg[_nome_marker_socket(str(k))] = item
	elif typeof(raw_sockets) == TYPE_ARRAY:
		for entry_var in (raw_sockets as Array):
			if typeof(entry_var) == TYPE_DICTIONARY:
				var entry := (entry_var as Dictionary).duplicate()
				var chave := str(entry.get("nome", entry.get("id", entry.get("osso", ""))))
				if chave != "":
					entry["_bone_local"] = true
					sockets_cfg[_nome_marker_socket(chave)] = entry

	var fallbacks := [
		{"marker": "Socket_HandR", "ossos": ["Hand.R", "RightHand"], "pos": [0.0, 0.0, 0.0]},
		{"marker": "Socket_HandL", "ossos": ["Hand.L", "LeftHand"], "pos": [0.0, 0.0, 0.0]},
		{"marker": "Socket_Back", "ossos": ["Chest", "UpperTorso"], "pos": [0.0, 0.08, 0.15]},
		{"marker": "Socket_Cape", "ossos": ["Cape", "Chest"], "pos": [0.0, 0.02, 0.03]},
		{"marker": "Socket_Mount", "ossos": ["MountSeat"], "pos": [0.0, 0.15, 0.0]},
	]
	for fb in fallbacks:
		var m_name: String = fb["marker"]
		if sockets_cfg.has(m_name):
			continue
		for cand_osso in fb["ossos"]:
			if skel.find_bone(str(cand_osso)) >= 0:
				sockets_cfg[m_name] = {
					"osso": str(cand_osso),
					"posicao_m": fb["pos"],
					"_fallback": true,
				}
				break

	var basis_hand_r_padrao := Basis(
		Vector3(0.0, 1.0, 0.0),
		Vector3(0.0, 0.0, -1.0),
		Vector3(-1.0, 0.0, 0.0)
	)
	var basis_hand_r_final := basis_hand_r_padrao
	var local_hand_r_final := basis_hand_r_padrao
	if sockets_cfg.has("Socket_HandR"):
		var cfg_r: Dictionary = sockets_cfg["Socket_HandR"]
		var osso_r := str(cfg_r.get("osso", ""))
		var idx_r := skel.find_bone(osso_r) if osso_r != "" else -1
		var hand_r_rest_basis := (
			_basis_orthonormal_positiva(skel.get_bone_global_rest(idx_r).basis)
			if idx_r >= 0
			else Basis.IDENTITY
		)
		var q_r: Variant = cfg_r.get("rotacao_quat_wxyz", null)
		var eh_bl_r := bool(cfg_r.get("_bone_local", false))
		var tem_q_r := false
		var local_q_r := Basis.IDENTITY
		if typeof(q_r) == TYPE_ARRAY and (q_r as Array).size() == 4:
			var arr_r := q_r as Array
			var quat_r := Quaternion(float(arr_r[1]), float(arr_r[2]), float(arr_r[3]), float(arr_r[0])).normalized()
			local_q_r = _basis_orthonormal_positiva(Basis(quat_r))
			if eh_bl_r:
				tem_q_r = true
			elif not quat_r.is_equal_approx(Quaternion.IDENTITY):
				basis_hand_r_final = local_q_r
				tem_q_r = true
		if eh_bl_r and tem_q_r:
			var skel_r := _basis_orthonormal_positiva(hand_r_rest_basis * local_q_r)
			if skel_r.is_equal_approx(Basis.IDENTITY):
				basis_hand_r_final = basis_hand_r_padrao
				local_hand_r_final = _basis_orthonormal_positiva(hand_r_rest_basis.inverse() * basis_hand_r_final)
			else:
				basis_hand_r_final = skel_r
				local_hand_r_final = local_q_r
		else:
			local_hand_r_final = _basis_orthonormal_positiva(hand_r_rest_basis.inverse() * basis_hand_r_final)

	for marker_name in sockets_cfg.keys():
		var cfg: Dictionary = sockets_cfg[marker_name]
		var osso := str(cfg.get("osso", ""))
		if osso == "" or skel.find_bone(osso) < 0:
			continue
		var bone_idx := skel.find_bone(osso)
		var bone_rest_basis := _basis_orthonormal_positiva(skel.get_bone_global_rest(bone_idx).basis)
		var attachment := _obter_ou_criar_bone_attachment(skel, osso, scene)

		var marker: Marker3D = null
		for ch in attachment.get_children():
			if ch is Marker3D and String(ch.name) == marker_name:
				marker = ch as Marker3D
				break
		if marker == null:
			marker = Marker3D.new()
			marker.name = marker_name
			attachment.add_child(marker)
			marker.owner = scene

		var pos := Vector3.ZERO
		var raw_pos: Variant = cfg.get("posicao_local", cfg.get("posicao_m", null))
		if typeof(raw_pos) == TYPE_ARRAY and (raw_pos as Array).size() == 3:
			var p_arr := raw_pos as Array
			pos = Vector3(float(p_arr[0]), float(p_arr[1]), float(p_arr[2]))
		elif marker_name == "Socket_Back":
			pos = Vector3(0.0, 0.08, 0.15)
		elif marker_name == "Socket_Cape":
			pos = Vector3(0.0, 0.02, 0.03)
		elif marker_name == "Socket_Mount":
			pos = Vector3(0.0, 0.15, 0.0)
		marker.position = pos

		var eh_bone_local := bool(cfg.get("_bone_local", false))
		var target_skel_basis := Basis.IDENTITY
		var local_quat_basis := Basis.IDENTITY
		var tem_quat_custom := false
		var raw_q: Variant = cfg.get("rotacao_quat_wxyz", null)
		if typeof(raw_q) == TYPE_ARRAY and (raw_q as Array).size() == 4:
			var q_arr := raw_q as Array
			var quat := Quaternion(float(q_arr[1]), float(q_arr[2]), float(q_arr[3]), float(q_arr[0])).normalized()
			local_quat_basis = _basis_orthonormal_positiva(Basis(quat))
			if eh_bone_local:
				tem_quat_custom = true
			elif not quat.is_equal_approx(Quaternion.IDENTITY):
				target_skel_basis = local_quat_basis
				tem_quat_custom = true

		if marker_name == "Socket_Mount":
			marker.basis = _basis_orthonormal_positiva(bone_rest_basis.inverse() * Basis.IDENTITY)
		elif eh_bone_local and tem_quat_custom:
			if marker_name == "Socket_HandR" and _basis_orthonormal_positiva(bone_rest_basis * local_quat_basis).is_equal_approx(Basis.IDENTITY):
				local_quat_basis = _basis_orthonormal_positiva(bone_rest_basis.inverse() * basis_hand_r_padrao)
			elif marker_name == "Socket_HandL":
				if _basis_orthonormal_positiva(bone_rest_basis * local_quat_basis).is_equal_approx(Basis.IDENTITY):
					var target_l := _espelhar_basis_yz_det_positivo(basis_hand_r_final)
					local_quat_basis = _basis_orthonormal_positiva(bone_rest_basis.inverse() * target_l)
				if sockets_cfg.has("Socket_HandR"):
					if local_quat_basis.is_equal_approx(local_hand_r_final):
						local_quat_basis = _espelhar_basis_yz_det_positivo(local_hand_r_final)
					if local_quat_basis.is_equal_approx(local_hand_r_final):
						local_quat_basis = _basis_orthonormal_positiva(
							Basis(-local_quat_basis.x, local_quat_basis.y, -local_quat_basis.z)
						)
			marker.basis = local_quat_basis
		elif marker_name == "Socket_HandR":
			if not tem_quat_custom:
				target_skel_basis = basis_hand_r_padrao
			marker.basis = _basis_orthonormal_positiva(bone_rest_basis.inverse() * target_skel_basis)
		elif marker_name == "Socket_HandL":
			if not tem_quat_custom or target_skel_basis.is_equal_approx(basis_hand_r_final):
				target_skel_basis = _espelhar_basis_yz_det_positivo(basis_hand_r_final)
			var local_l := _basis_orthonormal_positiva(bone_rest_basis.inverse() * target_skel_basis)
			if local_l.is_equal_approx(local_hand_r_final):
				local_l = _espelhar_basis_yz_det_positivo(local_hand_r_final)
			if local_l.is_equal_approx(local_hand_r_final):
				local_l = _basis_orthonormal_positiva(Basis(-local_l.x, local_l.y, -local_l.z))
			marker.basis = local_l
		else:
			marker.basis = _basis_orthonormal_positiva(bone_rest_basis.inverse() * target_skel_basis)


static func montar_cavaleiro_em_montaria(
	cavaleiro: Node3D,
	montaria: Node3D,
	clipe_cavaleiro: String = "ride_idle"
) -> Node3D:
	if cavaleiro == null or montaria == null:
		return null
	var socket_mount := montaria.find_child("Socket_Mount", true, false) as Node3D
	if socket_mount == null:
		var skels := montaria.find_children("*", "Skeleton3D", true, false)
		var skel: Skeleton3D = montaria as Skeleton3D if montaria is Skeleton3D else (skels[0] as Skeleton3D if not skels.is_empty() else null)
		if skel != null:
			var osso_mount := ""
			for cand in ["MountSeat", "Spine1", "Chest", "Spine", "Hips"]:
				if skel.find_bone(cand) >= 0:
					osso_mount = cand
					break
			if osso_mount != "":
				var bone_idx := skel.find_bone(osso_mount)
				var bone_rest_basis := _basis_orthonormal_positiva(skel.get_bone_global_rest(bone_idx).basis)
				var ba := _obter_ou_criar_bone_attachment(skel, osso_mount, montaria)
				var m := Marker3D.new()
				m.name = "Socket_Mount"
				m.position = Vector3(0.0, 0.15, 0.0)
				m.basis = _basis_orthonormal_positiva(bone_rest_basis.inverse() * Basis.IDENTITY)
				ba.add_child(m)
				m.owner = montaria
				socket_mount = m
		if socket_mount == null:
			var m_fallback := Marker3D.new()
			m_fallback.name = "Socket_Mount"
			m_fallback.position = Vector3(0.0, 1.0, 0.0)
			m_fallback.basis = Basis.IDENTITY
			montaria.add_child(m_fallback)
			m_fallback.owner = montaria
			socket_mount = m_fallback

	if cavaleiro.get_parent() != null:
		cavaleiro.get_parent().remove_child(cavaleiro)
	socket_mount.add_child(cavaleiro)
	cavaleiro.owner = montaria.owner if montaria.owner != null else montaria
	cavaleiro.transform = Transform3D.IDENTITY

	for node in cavaleiro.find_children("*", "AnimationPlayer", true, false):
		var player := node as AnimationPlayer
		if player == null:
			continue
		var escolhido := ""
		if clipe_cavaleiro != "" and player.has_animation(clipe_cavaleiro):
			escolhido = clipe_cavaleiro
		elif player.has_animation("ride_idle"):
			escolhido = "ride_idle"
		if escolhido != "":
			var anim := player.get_animation(escolhido)
			if anim != null:
				anim.loop_mode = Animation.LOOP_LINEAR
			player.autoplay = escolhido
			player.play(escolhido)
	return socket_mount


static func _remapear_skin_para_esqueleto(
	mesh_inst: MeshInstance3D,
	src_skel: Skeleton3D,
	target_skel: Skeleton3D
) -> void:
	if mesh_inst == null or mesh_inst.skin == null or target_skel == null or target_skel.get_bone_count() == 0:
		return
	var old_skin := mesh_inst.skin
	var bind_count := old_skin.get_bind_count()
	if bind_count <= 0:
		return
	var new_skin := Skin.new()
	var chest_idx := target_skel.find_bone("Chest")
	var fallback_idx := chest_idx if chest_idx >= 0 else 0
	for i in range(bind_count):
		var bname := String(old_skin.get_bind_name(i))
		if bname == "" and src_skel != null:
			var old_idx := old_skin.get_bind_bone(i)
			if old_idx >= 0 and old_idx < src_skel.get_bone_count():
				bname = src_skel.get_bone_name(old_idx)
		var tidx := target_skel.find_bone(bname) if bname != "" else -1
		if tidx < 0:
			var orig_idx := old_skin.get_bind_bone(i)
			tidx = orig_idx if (orig_idx >= 0 and orig_idx < target_skel.get_bone_count()) else fallback_idx
		new_skin.add_bind(tidx, old_skin.get_bind_pose(i))
	mesh_inst.skin = new_skin


static func attach_skinned_mesh(
	mesh_inst: MeshInstance3D,
	target_skel: Skeleton3D,
	source_skel: Skeleton3D = null
) -> bool:
	if mesh_inst == null or target_skel == null:
		return false
	var src_skel := source_skel
	if src_skel == null and mesh_inst.skeleton != NodePath(""):
		src_skel = mesh_inst.get_node_or_null(mesh_inst.skeleton) as Skeleton3D
	if mesh_inst.skin != null and src_skel != null and src_skel != target_skel:
		_remapear_skin_para_esqueleto(mesh_inst, src_skel, target_skel)
	if mesh_inst.get_parent() != target_skel:
		if mesh_inst.get_parent() != null:
			mesh_inst.get_parent().remove_child(mesh_inst)
		mesh_inst.owner = null
		target_skel.add_child(mesh_inst)
	mesh_inst.transform = Transform3D.IDENTITY
	if target_skel.owner != null:
		mesh_inst.owner = target_skel.owner
	elif mesh_inst.owner == null:
		mesh_inst.owner = target_skel
	mesh_inst.skeleton = mesh_inst.get_path_to(target_skel)
	return true


static func _tentar_anexar_skinned(anexo_node: Node, skel: Skeleton3D) -> bool:
	if anexo_node == null or skel == null:
		return false
	var an_info: Variant = _manifesto_no(anexo_node).get("anexo", null)
	var flag_skinned := typeof(an_info) == TYPE_DICTIONARY and bool((an_info as Dictionary).get("skinned", false))
	if not flag_skinned:
		return false

	var src_skel: Skeleton3D = anexo_node as Skeleton3D
	if src_skel == null:
		var src_skels := anexo_node.find_children("*", "Skeleton3D", true, false)
		if not src_skels.is_empty():
			src_skel = src_skels[0] as Skeleton3D

	var meshes_skinned: Array[MeshInstance3D] = []
	if anexo_node is MeshInstance3D:
		var mi_self := anexo_node as MeshInstance3D
		if mi_self.skin != null or src_skel != null:
			meshes_skinned.append(mi_self)
	else:
		for ch in anexo_node.find_children("*", "MeshInstance3D", true, false):
			var mi := ch as MeshInstance3D
			if mi != null and (mi.skin != null or (src_skel != null and mi.get_parent() == src_skel)):
				meshes_skinned.append(mi)

	if meshes_skinned.is_empty():
		return false
	if src_skel != null:
		var compartilha_osso := false
		for bi in range(src_skel.get_bone_count()):
			if skel.find_bone(src_skel.get_bone_name(bi)) >= 0:
				compartilha_osso = true
				break
		if not compartilha_osso:
			return false
	else:
		var tem_skin := false
		for mi in meshes_skinned:
			if mi.skin != null:
				tem_skin = true
				break
		if not tem_skin:
			return false

	for mi in meshes_skinned:
		attach_skinned_mesh(mi, skel, src_skel)
	if not (anexo_node is MeshInstance3D):
		if anexo_node.get_parent() != null:
			anexo_node.get_parent().remove_child(anexo_node)
		anexo_node.free()
	return true


static func montar_character_body(
	body_node: Node,
	anexos: Dictionary = {},
	capsule_h: float = 1.85,
	capsule_r: float = 0.35,
	remover_static_body: bool = true
) -> CharacterBody3D:
	var cap_h := capsule_h
	var cap_r := capsule_r
	var eh_quadrupede := false
	var bx := 0.0
	var by := 0.0
	var bz := 0.0
	var tem_bbox := false

	if body_node != null and body_node.has_meta("forge3d_manifest"):
		var man: Variant = body_node.get_meta("forge3d_manifest")
		if typeof(man) == TYPE_DICTIONARY:
			var tipo := str((man as Dictionary).get("tipo", ""))
			var rig_v: Variant = (man as Dictionary).get("rig", null)
			var esq := str((rig_v as Dictionary).get("esqueleto", "")) if typeof(rig_v) == TYPE_DICTIONARY else ""
			if tipo in ["criatura_quadrupede", "montaria"] or esq in ["quadruped@1", "winged_mount@1"]:
				eh_quadrupede = true

	if body_node != null and body_node.has_meta("forge3d_geometry"):
		var geom: Variant = body_node.get_meta("forge3d_geometry")
		if typeof(geom) == TYPE_DICTIONARY and (geom as Dictionary).has("bbox_m"):
			var bbox: Variant = (geom as Dictionary)["bbox_m"]
			if typeof(bbox) == TYPE_ARRAY and (bbox as Array).size() == 3:
				bx = float(bbox[0])
				by = float(bbox[1])
				bz = float(bbox[2])
				tem_bbox = true
				if bz > by * 1.25:
					eh_quadrupede = true

	if tem_bbox and is_equal_approx(capsule_h, 1.85):
		if eh_quadrupede:
			cap_r = maxf(0.15, minf(bx, by) * 0.45)
			cap_h = maxf(0.4, bz)
		else:
			cap_h = max(0.4, by)
			cap_r = max(0.15, max(bx, bz) * 0.42)
		if cap_h < cap_r * 2.0:
			cap_h = cap_r * 2.01

	var char_body := CharacterBody3D.new()
	var col_shape := CollisionShape3D.new()
	col_shape.name = "CollisionShape3D"
	var capsule := CapsuleShape3D.new()
	if cap_h > capsule.height:
		capsule.height = cap_h
		capsule.radius = cap_r
	else:
		capsule.radius = cap_r
		capsule.height = cap_h
	col_shape.shape = capsule
	if eh_quadrupede:
		col_shape.rotation_degrees.x = 90.0
		col_shape.position = Vector3(0.0, maxf(cap_r, by * 0.5) if tem_bbox else cap_r, 0.0)
	else:
		col_shape.position = Vector3(0.0, cap_h / 2.0, 0.0)
	char_body.add_child(col_shape)
	col_shape.owner = char_body

	if body_node == null:
		return char_body

	if body_node.get_parent() != null:
		body_node.get_parent().remove_child(body_node)
	char_body.add_child(body_node)
	if body_node.owner == null:
		body_node.owner = char_body

	if remover_static_body:
		for node in body_node.find_children("*", "StaticBody3D", true, false):
			var sb := node as StaticBody3D
			if sb != null and String(sb.name).ends_with("_col"):
				if sb.get_parent() != null:
					sb.get_parent().remove_child(sb)
				sb.free()

	if not anexos.is_empty():
		var skel: Skeleton3D = body_node as Skeleton3D
		if skel == null:
			var skels := body_node.find_children("*", "Skeleton3D", true, false)
			if not skels.is_empty():
				skel = skels[0] as Skeleton3D
		if skel != null:
			for osso_nome in anexos.keys():
				var anexo_node := anexos[osso_nome] as Node
				if anexo_node == null:
					continue
				if _tentar_anexar_skinned(anexo_node, skel):
					continue
				var bone_name := str(osso_nome)
				if skel.find_bone(bone_name) < 0:
					push_warning("Forge3D PostImport: osso '%s' nao encontrado em Skeleton3D" % bone_name)
					continue
				if anexo_node.get_parent() != null:
					anexo_node.get_parent().remove_child(anexo_node)
				var attachment := _obter_ou_criar_bone_attachment(skel, bone_name, char_body)
				var expected_marker := _nome_marker_socket(bone_name)
				var socket_marker: Marker3D = null
				for ch in attachment.get_children():
					if ch is Marker3D:
						if String(ch.name) == expected_marker:
							socket_marker = ch as Marker3D
							break
						if socket_marker == null:
							socket_marker = ch as Marker3D
				if socket_marker != null:
					socket_marker.add_child(anexo_node)
					if anexo_node is Node3D:
						var n3d := anexo_node as Node3D
						if _orientar_anexo_socket(n3d, skel, bone_name):
							n3d.basis = _basis_orthonormal_positiva(socket_marker.basis.inverse()) * n3d.basis
						n3d.position = _resolver_offset_pos_anexo(n3d)
				else:
					if anexo_node is Node3D:
						var n3d_sem := anexo_node as Node3D
						_orientar_anexo_socket(n3d_sem, skel, bone_name)
						var off_sem := _resolver_offset_pos_anexo(n3d_sem)
						if not off_sem.is_zero_approx():
							n3d_sem.position = off_sem
					attachment.add_child(anexo_node)
				var an_elmo: Variant = _manifesto_no(anexo_node).get("anexo", null)
				if anexo_node is Node3D and typeof(an_elmo) == TYPE_DICTIONARY and str((an_elmo as Dictionary).get("parte", "")).strip_edges().to_lower() == "elmo":
					ajustar_elmo_a_cabeca(anexo_node as Node3D, skel, body_node, socket_marker)
				if anexo_node.owner == null:
					anexo_node.owner = char_body

	return char_body


static func _resolver_offset_pos_anexo(n3d: Node3D) -> Vector3:
	var man_dict := _manifesto_no(n3d)
	if man_dict.is_empty():
		return Vector3.ZERO
	var an_info: Variant = man_dict.get("anexo", null)
	if typeof(an_info) == TYPE_DICTIONARY:
		var off_pos: Variant = (an_info as Dictionary).get("offset_pos", null)
		if typeof(off_pos) == TYPE_ARRAY and (off_pos as Array).size() == 3:
			var arr := off_pos as Array
			return Vector3(float(arr[0]), float(arr[1]), float(arr[2]))

	var raw_sockets: Variant = man_dict.get("sockets", null)
	if typeof(raw_sockets) == TYPE_ARRAY:
		for entry_var in (raw_sockets as Array):
			if typeof(entry_var) != TYPE_DICTIONARY:
				continue
			var entry := entry_var as Dictionary
			if str(entry.get("nome", entry.get("id", ""))) != "Grip":
				continue
			var p_loc: Variant = entry.get("posicao_local", null)
			if typeof(p_loc) == TYPE_ARRAY and (p_loc as Array).size() == 3:
				var p_arr := p_loc as Array
				return -(n3d.basis * Vector3(float(p_arr[0]), float(p_arr[1]), float(p_arr[2])))
	elif typeof(raw_sockets) == TYPE_DICTIONARY:
		var dict_socks := raw_sockets as Dictionary
		var grip_var: Variant = dict_socks.get("Grip", dict_socks.get("Socket_Grip", null))
		if typeof(grip_var) != TYPE_DICTIONARY:
			for k in dict_socks.keys():
				var item_var: Variant = dict_socks[k]
				if typeof(item_var) == TYPE_DICTIONARY and str((item_var as Dictionary).get("nome", "")) == "Grip":
					grip_var = item_var
					break
		if typeof(grip_var) == TYPE_DICTIONARY:
			var p_loc_d: Variant = (grip_var as Dictionary).get("posicao_local", null)
			if typeof(p_loc_d) == TYPE_ARRAY and (p_loc_d as Array).size() == 3:
				var pd_arr := p_loc_d as Array
				return -(n3d.basis * Vector3(float(pd_arr[0]), float(pd_arr[1]), float(pd_arr[2])))
	return Vector3.ZERO


static func _orientar_anexo_socket(n3d: Node3D, skel: Skeleton3D, bone_name: String) -> bool:
	var bone_idx := skel.find_bone(bone_name)
	if bone_idx < 0:
		return false
	var an_info: Variant = _manifesto_no(n3d).get("anexo", null)
	if typeof(an_info) != TYPE_DICTIONARY:
		return false
	var an_dict := an_info as Dictionary
	var parte := str(an_dict.get("parte", "")).to_lower()
	if parte == "":
		return false
	if an_dict.has("offset_rot"):
		var off: Variant = an_dict["offset_rot"]
		if typeof(off) == TYPE_ARRAY:
			var arr := off as Array
			if arr.size() == 3:
				n3d.basis = Basis.from_euler(Vector3(float(arr[0]), float(arr[1]), float(arr[2]))).scaled(n3d.scale)
				return true
			if arr.size() == 4:
				n3d.basis = Basis(Quaternion(float(arr[0]), float(arr[1]), float(arr[2]), float(arr[3]))).scaled(n3d.scale)
				return true

	var bone_rest_basis := _basis_orthonormal_positiva(skel.get_bone_global_rest(bone_idx).basis)
	var target_basis_skel := Basis.IDENTITY
	var tratado := false
	var lado_r := bone_name.ends_with(".R") or bone_name.begins_with("Right")
	if parte == "arma":
		var basis_r := Basis(Vector3(0.0, 1.0, 0.0), Vector3(0.0, 0.0, -1.0), Vector3(-1.0, 0.0, 0.0))
		target_basis_skel = basis_r if lado_r else _espelhar_basis_yz_det_positivo(basis_r)
		tratado = true
	elif parte == "escudo":
		if lado_r:
			target_basis_skel = Basis(Vector3(0.0, 0.0, 1.0), Vector3(0.0, 1.0, 0.0), Vector3(-1.0, 0.0, 0.0))
		else:
			target_basis_skel = Basis(Vector3(0.0, 0.0, -1.0), Vector3(0.0, 1.0, 0.0), Vector3(1.0, 0.0, 0.0))
		tratado = true
	elif parte in ["elmo", "cabelo", "capa", "ombreiras", "peitoral", "luvas", "calcas", "calças", "botas"]:
		target_basis_skel = Basis.IDENTITY
		tratado = true
	if tratado:
		n3d.basis = _basis_orthonormal_positiva(bone_rest_basis.inverse() * target_basis_skel).scaled(n3d.scale)
		return true
	return false


static func _manifesto_no(n: Node) -> Dictionary:
	if n != null and n.has_meta("forge3d_manifest"):
		var v: Variant = n.get_meta("forge3d_manifest")
		if typeof(v) == TYPE_DICTIONARY:
			return v as Dictionary
	return {}

static func _transform_ate_ancestral(node: Node, limite: Node = null) -> Transform3D:
	var xf := Transform3D.IDENTITY
	var cur: Node = node
	while cur != null and cur != limite:
		if cur is Node3D:
			xf = (cur as Node3D).transform * xf
		cur = cur.get_parent()
	return xf

static func _xf_para_ref(node: Node, ref: Node) -> Transform3D:
	if node == ref or node == null or ref == null:
		return Transform3D.IDENTITY
	if ref.is_ancestor_of(node):
		return _transform_ate_ancestral(node, ref)
	if node.is_inside_tree() and ref.is_inside_tree() and node.get_tree() == ref.get_tree() and node is Node3D and ref is Node3D:
		return (ref as Node3D).global_transform.affine_inverse() * (node as Node3D).global_transform
	return _transform_ate_ancestral(ref).affine_inverse() * _transform_ate_ancestral(node)

static func _coletar_verts_fit(raiz: Node, ref: Node, pular_ba: bool) -> PackedVector3Array:
	var out := PackedVector3Array()
	if raiz == null or ref == null:
		return out
	var cands := raiz.find_children("*", "MeshInstance3D", true, false)
	if raiz is MeshInstance3D:
		cands.push_front(raiz)
	for node in cands:
		var mi := node as MeshInstance3D
		if mi == null or mi.mesh == null:
			continue
		var cur: Node = mi
		var ignorar := false
		while cur != null:
			var nm := String(cur.name)
			if nm.contains("LOD") or nm.contains("_colisao") or (pular_ba and cur != raiz and cur is BoneAttachment3D):
				ignorar = true
				break
			if cur == raiz:
				break
			cur = cur.get_parent()
		if ignorar:
			continue
		var xf := _xf_para_ref(mi, ref)
		for si in range(mi.mesh.get_surface_count()):
			var arr := mi.mesh.surface_get_arrays(si)
			if arr.size() > Mesh.ARRAY_VERTEX and arr[Mesh.ARRAY_VERTEX] is PackedVector3Array:
				for v in (arr[Mesh.ARRAY_VERTEX] as PackedVector3Array):
					out.append(xf * v)
	return out

static func _aabb_pontos(pts: PackedVector3Array) -> AABB:
	var bb := AABB(pts[0], Vector3.ZERO)
	for p in pts:
		bb = bb.expand(p)
	return bb

static func _estimar_cavidade_eixo(vals: Array[float], prop_dim: float) -> float:
	if vals.size() < 4:
		return 0.86 * prop_dim
	vals.sort()
	var p10: float = vals[clampi(int(floor(float(vals.size() - 1) * 0.10)), 0, vals.size() - 1)]
	return (0.86 * prop_dim) if p10 < 0.35 * prop_dim else minf(2.0 * p10, prop_dim)


static func _medir_envelope_cabeca_skel(skel: Skeleton3D, body_node: Node, socket_y: float = NAN) -> Dictionary:
	var head_idx := skel.find_bone("Head") if skel != null else -1
	if head_idx < 0:
		return {}
	var head_pos: Vector3 = skel.get_bone_global_rest(head_idx).origin
	var pts := PackedVector3Array()
	var pts_low := PackedVector3Array()
	for vs in _coletar_verts_fit(body_node if body_node != null else skel, skel, true):
		if absf(vs.x - head_pos.x) >= 0.28 or absf(vs.z - head_pos.z) >= 0.28:
			continue
		if vs.y >= head_pos.y + 0.06:
			pts.append(vs)
		elif vs.y >= head_pos.y + 0.02:
			pts_low.append(vs)
	if pts.size() < 12:
		pts.append_array(pts_low)
	if pts.size() < 12:
		return {}
	var yc := socket_y if (not is_nan(socket_y) and socket_y >= head_pos.y + 0.06) else (head_pos.y + 0.18)
	var band := PackedVector3Array()
	for p in pts:
		if p.y >= yc - 0.05 and p.y <= yc + 0.05:
			band.append(p)
	var bb := _aabb_pontos(band if band.size() >= 8 else pts)
	if bb.size.x <= 1e-4 or bb.size.z <= 1e-4:
		return {}
	return {"head_w": bb.size.x, "head_d": bb.size.z, "head_rest_pos": head_pos}


static func ajustar_elmo_a_cabeca(elmo_node: Node3D, skel: Skeleton3D, body_node: Node = null, socket_marker: Marker3D = null, margem_m: float = 0.005, forcar: bool = false) -> Dictionary:
	if elmo_node == null or skel == null or skel.find_bone("Head") < 0:
		return {"aplicado": false, "motivo": "osso_head_ausente"}
	var socket_y := NAN
	if socket_marker != null:
		var p_sock := socket_marker.get_parent()
		var bidx := skel.find_bone((p_sock as BoneAttachment3D).bone_name) if p_sock is BoneAttachment3D else -1
		socket_y = (skel.get_bone_global_rest(bidx) * socket_marker.position).y if bidx >= 0 else _xf_para_ref(socket_marker, skel).origin.y
	var env := _medir_envelope_cabeca_skel(skel, body_node, socket_y)
	if env.is_empty():
		return {"aplicado": false, "motivo": "cabeca_nao_medida"}
	var elmo_pts := _coletar_verts_fit(elmo_node, elmo_node, false)
	if elmo_pts.is_empty():
		return {"aplicado": false, "motivo": "elmo_sem_malha"}
	var bb := _aabb_pontos(elmo_pts)
	var ctr := bb.get_center()
	var r_lat: Array[float] = []
	var r_fb: Array[float] = []
	for p in elmo_pts:
		var dx := absf(p.x - ctr.x)
		var dz := absf(p.z - ctr.z)
		var r := Vector2(dx, dz).length()
		if dx >= 0.65 * r:
			r_lat.append(r)
		if dz >= 0.65 * r:
			r_fb.append(r)
	var inner_w := _estimar_cavidade_eixo(r_lat, bb.size.x)
	var inner_d := _estimar_cavidade_eixo(r_fb, bb.size.z)
	var head_w := float(env["head_w"])
	var head_d := float(env["head_d"])
	var sx := clampf((head_w + 2.0 * margem_m) / maxf(inner_w, 0.04), 0.55, 1.55)
	var sz := clampf((head_d + 2.0 * margem_m) / maxf(inner_d, 0.04), 0.55, 1.55)
	var sy := clampf(sqrt(sx * sz), 0.70, 1.30)
	var sf: Variant = _manifesto_no(elmo_node).get("smart_fit", null)
	var cg: Variant = (sf as Dictionary).get("corpo_glb", null) if typeof(sf) == TYPE_DICTIONARY else null
	if not forcar and cg != null and str(cg).strip_edges() != "" and absf(sx - 1.0) <= 0.12 and absf(sz - 1.0) <= 0.12:
		return {"aplicado": false, "motivo": "ja_moldado_compativel", "sx": sx, "sz": sz}
	elmo_node.basis = _basis_orthonormal_positiva(elmo_node.basis).scaled_local(Vector3(sx, sy, sz))
	return {"aplicado": true, "escala": [sx, sy, sz], "head_xz_m": [head_w, head_d], "inner_xz_m": [inner_w, inner_d], "prop_dims_m": [bb.size.x, bb.size.y, bb.size.z]}
