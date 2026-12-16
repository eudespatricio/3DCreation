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
