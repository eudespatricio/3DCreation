@tool
extends RefCounted
## Submodulo de materiais PBR/ORM e texturas para PostImport Godot 4.


static func _coletar_mesh_instances(root: Node) -> Array[MeshInstance3D]:
	var resultado: Array[MeshInstance3D] = []
	if root is MeshInstance3D:
		resultado.append(root as MeshInstance3D)
	for node in root.find_children("*", "MeshInstance3D", true, false):
		var mi := node as MeshInstance3D
		if mi != null:
			resultado.append(mi)
	return resultado


static func _resolver_caminho_manifesto(base_dir: String, rel: String) -> String:
	return rel if rel.begins_with("res://") else base_dir.path_join(rel)


static func _caminho_textura_irma(source_file: String, manifesto: Dictionary, papel: String, sufixo: String) -> String:
	if source_file == "":
		return ""
	var base_dir := source_file.get_base_dir()
	var papel_norm := papel.strip_edges().to_lower()
	var arquivos: Variant = manifesto.get("files", [])
	if typeof(arquivos) == TYPE_ARRAY:
		for item in arquivos:
			if typeof(item) != TYPE_DICTIONARY:
				continue
			if str(item.get("papel", "")).strip_edges().to_lower() == papel_norm:
				var rel := str(item.get("caminho", ""))
				if rel == "":
					continue
				var rel_low := rel.to_lower()
				if papel_norm == "textura" and (
					rel_low.ends_with("_emissive.png")
					or rel_low.get_file() == "emissive.png"
					or rel_low.ends_with("_sss.png")
					or rel_low.get_file() == "sss.png"
				):
					continue
				var cand := _resolver_caminho_manifesto(base_dir, rel)
				if FileAccess.file_exists(cand):
					return cand
	var fallback := source_file.get_basename() + sufixo
	if FileAccess.file_exists(fallback):
		return fallback
	return ""


static func _caminho_textura_emissive(source_file: String, manifesto: Dictionary) -> String:
	if source_file == "":
		return ""
	var base_dir := source_file.get_base_dir()
	var arquivos: Variant = manifesto.get("files", [])
	if typeof(arquivos) == TYPE_ARRAY:
		for item in arquivos:
			if typeof(item) != TYPE_DICTIONARY:
				continue
			var rel := str(item.get("caminho", ""))
			if rel == "":
				continue
			var p_item := str(item.get("papel", "")).strip_edges().to_lower()
			var rel_low := rel.to_lower()
			if p_item == "emissive" or rel_low.ends_with("_emissive.png") or rel_low.get_file() == "emissive.png":
				var cand := _resolver_caminho_manifesto(base_dir, rel)
				if FileAccess.file_exists(cand):
					return cand
	var asset_id := str(manifesto.get("asset_id", "")).strip_edges()
	var candidatos: Array[String] = []
	if asset_id != "":
		candidatos.append(base_dir.path_join(asset_id + "_emissive.png"))
	candidatos.append(source_file.get_basename() + "_emissive.png")
	candidatos.append(base_dir.path_join("emissive.png"))
	for cand in candidatos:
		if FileAccess.file_exists(cand):
			return cand
	return ""


static func _caminho_textura_sss(source_file: String, manifesto: Dictionary) -> String:
	if source_file == "":
		return ""
	var base_dir := source_file.get_base_dir()
	var arquivos: Variant = manifesto.get("files", [])
	if typeof(arquivos) == TYPE_ARRAY:
		for item in arquivos:
			if typeof(item) != TYPE_DICTIONARY:
				continue
			var rel := str(item.get("caminho", ""))
			if rel == "":
				continue
			var p_item := str(item.get("papel", "")).strip_edges().to_lower()
			var rel_low := rel.to_lower()
			if p_item == "sss" or rel_low.ends_with("_sss.png") or rel_low.get_file() == "sss.png":
				var cand := _resolver_caminho_manifesto(base_dir, rel)
				if FileAccess.file_exists(cand):
					return cand
	var asset_id := str(manifesto.get("asset_id", "")).strip_edges()
	var candidatos: Array[String] = []
	if asset_id != "":
		candidatos.append(base_dir.path_join(asset_id + "_sss.png"))
	candidatos.append(source_file.get_basename() + "_sss.png")
	candidatos.append(base_dir.path_join("sss.png"))
	for cand in candidatos:
		if FileAccess.file_exists(cand):
			return cand
	return ""


static func _carregar_textura(caminho: String) -> Texture2D:
	if caminho == "":
		return null
	var res_path := caminho
	if not res_path.begins_with("res://"):
		var local := ProjectSettings.localize_path(caminho)
		if local.begins_with("res://"):
			res_path = local
	if res_path.begins_with("res://") and ResourceLoader.exists(res_path):
		var res := ResourceLoader.load(res_path)
		if res is Texture2D:
			return res as Texture2D
	if not FileAccess.file_exists(caminho):
		return null
	var img := Image.load_from_file(caminho)
	if img == null or img.is_empty():
		return null
	if not img.has_mipmaps():
		img.generate_mipmaps()
	return ImageTexture.create_from_image(img)


static func _usar_filtro_nearest(manifesto: Dictionary, perfil_cfg: Dictionary) -> bool:
	var filtro := ""
	var mat_cfg: Variant = manifesto.get("material", null)
	if typeof(mat_cfg) == TYPE_DICTIONARY:
		filtro = str((mat_cfg as Dictionary).get("filtro", ""))
	if filtro == "":
		filtro = str(manifesto.get("filtro", manifesto.get("texture_filter", "")))
	if filtro != "":
		return filtro.to_lower() == "nearest"
	if str(manifesto.get("rota", "")) == "blocky":
		return true
	if str(manifesto.get("rota", "")) != "":
		return false
	return str(perfil_cfg.get("filtro", "")).to_lower() == "nearest"


static func _copiar_base_material(src: BaseMaterial3D, dst: BaseMaterial3D) -> void:
	dst.resource_name = src.resource_name
	dst.albedo_color = src.albedo_color
	dst.albedo_texture = src.albedo_texture
	dst.cull_mode = src.cull_mode
	dst.transparency = src.transparency
	dst.alpha_scissor_threshold = src.alpha_scissor_threshold
	dst.roughness = src.roughness
	dst.metallic = src.metallic
	dst.metallic_specular = src.metallic_specular
	dst.ao_enabled = src.ao_enabled
	dst.ao_light_affect = src.ao_light_affect
	dst.normal_enabled = src.normal_enabled
	dst.normal_texture = src.normal_texture
	dst.normal_scale = src.normal_scale
	dst.emission_enabled = src.emission_enabled
	dst.emission = src.emission
	dst.emission_energy_multiplier = src.emission_energy_multiplier
	dst.emission_texture = src.emission_texture
	dst.emission_operator = src.emission_operator
	dst.refraction_enabled = src.refraction_enabled
	dst.refraction_scale = src.refraction_scale
	dst.subsurf_scatter_enabled = src.subsurf_scatter_enabled
	dst.subsurf_scatter_strength = src.subsurf_scatter_strength
	dst.subsurf_scatter_skin_mode = src.subsurf_scatter_skin_mode
	dst.subsurf_scatter_texture = src.subsurf_scatter_texture
	dst.subsurf_scatter_transmittance_enabled = src.subsurf_scatter_transmittance_enabled
	dst.subsurf_scatter_transmittance_color = src.subsurf_scatter_transmittance_color
	dst.subsurf_scatter_transmittance_texture = src.subsurf_scatter_transmittance_texture
	dst.subsurf_scatter_transmittance_depth = src.subsurf_scatter_transmittance_depth
	dst.subsurf_scatter_transmittance_boost = src.subsurf_scatter_transmittance_boost
	dst.uv1_scale = src.uv1_scale
	dst.uv1_offset = src.uv1_offset
	dst.texture_filter = src.texture_filter
	dst.shading_mode = src.shading_mode
	dst.vertex_color_use_as_albedo = src.vertex_color_use_as_albedo
	dst.vertex_color_is_srgb = src.vertex_color_is_srgb


static func _aplicar_fallback_dieletrico(alvo: BaseMaterial3D, ref: BaseMaterial3D) -> void:
	if ref.metallic_texture != null or ref.roughness_texture != null:
		return
	if ref.metallic >= 0.99 and ref.roughness >= 0.99:
		alvo.metallic = 0.0
		alvo.roughness = 0.65
		return
	if ref.transparency != BaseMaterial3D.TRANSPARENCY_DISABLED or ref.emission_enabled:
		return
	if ref.metallic <= 0.05 and ref.roughness >= 0.999:
		alvo.roughness = 0.65


static func _processar_material(
	mat: Material,
	orm_tex: Texture2D,
	normal_tex: Texture2D,
	base_color_tex: Texture2D,
	usar_nearest: bool,
	emissive_tex: Texture2D = null,
	sss_tex: Texture2D = null
) -> Material:
	var resultado: Material = mat
	var criado_novo := false
	if orm_tex != null:
		var orm_mat: ORMMaterial3D
		if mat is ORMMaterial3D:
			orm_mat = mat as ORMMaterial3D
		else:
			orm_mat = ORMMaterial3D.new()
			if mat is BaseMaterial3D:
				_copiar_base_material(mat as BaseMaterial3D, orm_mat)
		orm_mat.orm_texture = orm_tex
		orm_mat.ao_enabled = true
		orm_mat.metallic = 1.0
		orm_mat.roughness = 1.0
		resultado = orm_mat
	elif resultado == null and (normal_tex != null or base_color_tex != null or emissive_tex != null):
		var std_mat := StandardMaterial3D.new()
		std_mat.metallic = 0.0
		std_mat.roughness = 0.65
		resultado = std_mat
		criado_novo = true

	if resultado is BaseMaterial3D:
		var bm := resultado as BaseMaterial3D
		if orm_tex == null and not (bm is ORMMaterial3D) and not criado_novo:
			_aplicar_fallback_dieletrico(bm, bm)
		if bm.normal_texture != null:
			bm.normal_enabled = true
		elif normal_tex != null:
			bm.normal_enabled = true
			bm.normal_texture = normal_tex
		if base_color_tex != null and bm.albedo_texture == null:
			bm.albedo_texture = base_color_tex
		if emissive_tex != null:
			bm.emission_enabled = true
			bm.emission_texture = emissive_tex
			if is_zero_approx(bm.emission.r) and is_zero_approx(bm.emission.g) and is_zero_approx(bm.emission.b):
				bm.emission = Color.WHITE
			bm.emission_energy_multiplier = maxf(bm.emission_energy_multiplier, 1.0)
		if bm.emission_texture != null:
			bm.emission_operator = BaseMaterial3D.EMISSION_OP_MULTIPLY
		if sss_tex != null:
			bm.subsurf_scatter_enabled = true
			bm.subsurf_scatter_skin_mode = true
			bm.subsurf_scatter_strength = 0.35
			bm.subsurf_scatter_texture = sss_tex
			bm.subsurf_scatter_transmittance_enabled = true
			bm.subsurf_scatter_transmittance_color = Color(0.85, 0.32, 0.18, 1.0)
			bm.subsurf_scatter_transmittance_depth = 0.15
			bm.subsurf_scatter_transmittance_boost = 0.25
			bm.subsurf_scatter_transmittance_texture = sss_tex
		if bm.transparency == BaseMaterial3D.TRANSPARENCY_ALPHA_SCISSOR or String(bm.resource_name).to_lower().contains("cabelo"):
			bm.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA_SCISSOR
			if bm.alpha_scissor_threshold <= 0.0:
				bm.alpha_scissor_threshold = 0.5
			if String(bm.resource_name).to_lower().contains("cabelo") or String(bm.resource_name).to_lower().contains("hair"):
				bm.cull_mode = BaseMaterial3D.CULL_DISABLED
		bm.texture_filter = (
			BaseMaterial3D.TEXTURE_FILTER_NEAREST_WITH_MIPMAPS
			if usar_nearest
			else BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
		)
	return resultado


static func _eh_mesh_lod_secundario(nome: String) -> bool:
	for n in range(1, 10):
		var tag := "LOD%d" % n
		if nome.begins_with(tag + "_") or nome == tag or nome.ends_with("_" + tag):
			return true
	return false


static func _nome_base_lod(nome: String) -> String:
	var base := nome
	for n in range(0, 10):
		var pref := "LOD%d_" % n
		if base.begins_with(pref):
			base = base.substr(pref.length())
			break
	for n in range(0, 10):
		var suf := "_LOD%d" % n
		if base.ends_with(suf):
			base = base.substr(0, base.length() - suf.length())
			break
	return base


static func _extrair_emissao_base(mat: Material) -> Dictionary:
	if not (mat is BaseMaterial3D):
		return {}
	var bm := mat as BaseMaterial3D
	if not bm.emission_enabled and bm.emission_texture == null:
		return {}
	return {
		"emission_enabled": bm.emission_enabled,
		"emission": bm.emission,
		"emission_energy_multiplier": bm.emission_energy_multiplier,
		"emission_texture": bm.emission_texture,
		"emission_operator": BaseMaterial3D.EMISSION_OP_MULTIPLY if bm.emission_texture != null else bm.emission_operator,
	}


static func _aplicar_emissao_herdada(mat: Material, em_cfg: Dictionary) -> Material:
	if em_cfg.is_empty():
		return mat
	var bm: BaseMaterial3D
	if mat is BaseMaterial3D:
		bm = mat as BaseMaterial3D
	else:
		var novo := StandardMaterial3D.new()
		novo.metallic = 0.0
		novo.roughness = 0.65
		bm = novo
	bm.emission_enabled = bool(em_cfg.get("emission_enabled", true))
	var cor: Variant = em_cfg.get("emission", Color.WHITE)
	if cor is Color:
		bm.emission = cor as Color
	bm.emission_energy_multiplier = float(em_cfg.get("emission_energy_multiplier", 1.0))
	var tex: Variant = em_cfg.get("emission_texture", null)
	if tex is Texture2D:
		bm.emission_texture = tex as Texture2D
	bm.emission_operator = int(em_cfg.get("emission_operator", BaseMaterial3D.EMISSION_OP_MULTIPLY))
	return bm


static func _contar_usos_materiais(meshes: Array[MeshInstance3D]) -> Dictionary:
	var contagem: Dictionary = {}
	for mi in meshes:
		if mi.material_override != null:
			var id_ov := mi.material_override.get_instance_id()
			contagem[id_ov] = int(contagem.get(id_ov, 0)) + 1
		if mi.mesh == null:
			continue
		for idx in range(mi.mesh.get_surface_count()):
			var ov := mi.get_surface_override_material(idx) if idx < mi.get_surface_override_material_count() else null
			var mat: Material = ov if ov != null else mi.mesh.surface_get_material(idx)
			if mat != null:
				var id_m := mat.get_instance_id()
				contagem[id_m] = int(contagem.get(id_m, 0)) + 1
	return contagem


static func _clonar_se_compartilhado(mat: Material, contagem: Dictionary, forcar: bool = false) -> Material:
	if mat == null:
		return null
	if forcar or int(contagem.get(mat.get_instance_id(), 0)) > 1:
		var dup := mat.duplicate() as Material
		if dup != null:
			return dup
	return mat


static func _buscar_emissao_lod0(
	lod0_por_nome: Dictionary,
	lod0_ordem: Array[Dictionary],
	base_nome: String,
	surf_idx: int,
	surf_count: int
) -> Dictionary:
	var info: Dictionary = lod0_por_nome.get(base_nome, {})
	if info.is_empty() and lod0_ordem.size() == 1:
		info = lod0_ordem[0]
	if info.is_empty():
		return {}
	var surfs: Dictionary = info.get("surfaces", {})
	var ov: Dictionary = info.get("override", {})
	if surf_idx < 0:
		return ov if not ov.is_empty() else (surfs.get(0, {}) as Dictionary)
	if surfs.has(surf_idx):
		return surfs[surf_idx] as Dictionary
	var lod0_count := int(info.get("surf_count", 0))
	if lod0_count != surf_count and surfs.has(0):
		return surfs[0] as Dictionary
	return ov


static func _resolver_mat_superficie(
	alvo_mat: Material,
	emissive_tex: Texture2D,
	em_herdado: Dictionary,
	contagem: Dictionary
) -> Material:
	var tem_em_emb := alvo_mat is BaseMaterial3D and (alvo_mat as BaseMaterial3D).emission_texture != null
	if emissive_tex == null and not tem_em_emb and not em_herdado.is_empty():
		var base := _clonar_se_compartilhado(alvo_mat, contagem, true)
		return _aplicar_emissao_herdada(base, em_herdado)
	return _clonar_se_compartilhado(alvo_mat, contagem, false)


static func _configurar_materiais(
	scene: Node,
	source_file: String,
	manifesto: Dictionary,
	perfil_cfg: Dictionary
) -> void:
	var normal_tex := _carregar_textura(_caminho_textura_irma(source_file, manifesto, "normal", "_normal.png"))
	var orm_tex := _carregar_textura(_caminho_textura_irma(source_file, manifesto, "orm", "_orm.png"))
	var base_color_tex := _carregar_textura(_caminho_textura_irma(source_file, manifesto, "textura", "_baseColor.png"))
	var emissive_tex := _carregar_textura(_caminho_textura_emissive(source_file, manifesto))
	var sss_tex := _carregar_textura(_caminho_textura_sss(source_file, manifesto))
	var usar_nearest := _usar_filtro_nearest(manifesto, perfil_cfg)

	var todos_meshes := _coletar_mesh_instances(scene)
	var contagem := _contar_usos_materiais(todos_meshes)
	var lod0_meshes: Array[MeshInstance3D] = []
	var lod_sec_meshes: Array[MeshInstance3D] = []
	for mi in todos_meshes:
		if _eh_mesh_lod_secundario(String(mi.name)):
			lod_sec_meshes.append(mi)
		else:
			lod0_meshes.append(mi)

	var lod0_por_nome: Dictionary = {}
	var lod0_ordem: Array[Dictionary] = []
	var fila: Array[Dictionary] = []
	for mi in lod0_meshes:
		fila.append({"mi": mi, "eh_sec": false})
	for mi in lod_sec_meshes:
		fila.append({"mi": mi, "eh_sec": true})

	for entrada in fila:
		var mi := entrada["mi"] as MeshInstance3D
		var eh_sec := bool(entrada["eh_sec"])
		var base_nome := _nome_base_lod(String(mi.name))
		var surf_count := mi.mesh.get_surface_count() if mi.mesh != null else 0
		var ov_em_info: Dictionary = {}

		if mi.material_override != null:
			var ov_herdado: Dictionary = (
				_buscar_emissao_lod0(lod0_por_nome, lod0_ordem, base_nome, -1, surf_count)
				if eh_sec
				else {}
			)
			var ov_mat := _resolver_mat_superficie(mi.material_override, emissive_tex, ov_herdado, contagem)
			var ov_em: Texture2D = (
				null
				if (ov_mat is BaseMaterial3D and (ov_mat as BaseMaterial3D).emission_texture != null)
				else emissive_tex
			)
			mi.material_override = _processar_material(
				ov_mat, orm_tex, normal_tex, base_color_tex, usar_nearest, ov_em, sss_tex
			)
			ov_em_info = _extrair_emissao_base(mi.material_override)

		var surfs_em: Dictionary = {}
		if mi.mesh != null:
			for idx in range(surf_count):
				var override: Material = (
					mi.get_surface_override_material(idx)
					if idx < mi.get_surface_override_material_count()
					else null
				)
				var alvo_orig: Material = override if override != null else mi.mesh.surface_get_material(idx)
				var preservar_albedo := false
				if surf_count > 1 and idx > 0 and alvo_orig is BaseMaterial3D:
					var abm := alvo_orig as BaseMaterial3D
					preservar_albedo = (
						abm.albedo_texture != null
						or abm.transparency != BaseMaterial3D.TRANSPARENCY_DISABLED
						or abm.emission_enabled
						or abm.metallic > 0.05
					)
				var em_herdado: Dictionary = (
					_buscar_emissao_lod0(lod0_por_nome, lod0_ordem, base_nome, idx, surf_count)
					if eh_sec
					else {}
				)
				var alvo_mat := _resolver_mat_superficie(alvo_orig, emissive_tex, em_herdado, contagem)
				var s_bc: Texture2D = null if preservar_albedo else base_color_tex
				var s_em: Texture2D = (
					null
					if (alvo_mat is BaseMaterial3D and (alvo_mat as BaseMaterial3D).emission_texture != null)
					else emissive_tex
				)
				var s_sss: Texture2D = null if preservar_albedo else sss_tex
				var novo := _processar_material(alvo_mat, orm_tex, normal_tex, s_bc, usar_nearest, s_em, s_sss)
				if override != null:
					mi.set_surface_override_material(idx, novo)
				elif novo != null:
					mi.mesh.surface_set_material(idx, novo)
				if not eh_sec:
					var em_s := _extrair_emissao_base(novo)
					if not em_s.is_empty():
						surfs_em[idx] = em_s

		if not eh_sec:
			var reg := {"surf_count": surf_count, "surfaces": surfs_em, "override": ov_em_info}
			lod0_ordem.append(reg)
			if not lod0_por_nome.has(base_nome):
				lod0_por_nome[base_nome] = reg
