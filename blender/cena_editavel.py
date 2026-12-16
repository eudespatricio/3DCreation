"""Fonte da mesma cena de produção. Não entra nos arquivos publicáveis."""

from pathlib import Path


def guardar(obj, rig, saida_dir, clipes):
    import bpy

    pasta = Path(saida_dir)
    arquivo = pasta / "producao.blend"
    if not pasta.is_absolute() or arquivo.exists() or arquivo.is_symlink():
        raise ValueError("destino de produção precisa ser novo e absoluto")
    if not rig or obj.find_armature() != rig or not clipes:
        raise ValueError("cena editável exige personagem animado")
    acoes = [bpy.data.actions[c["nome"]] for c in clipes]
    if not all(a.slots and a.layers for a in acoes):
        raise ValueError("ação de produção sem canais")
    for acao in acoes:
        acao.use_fake_user = True
    cena = bpy.data.scenes.new("Produção")
    cena.render.fps = bpy.context.scene.render.fps
    cena.render.fps_base = bpy.context.scene.render.fps_base
    cena.frame_end = max(round(a.frame_range[1]) for a in acoes)
    for nome, parte in [("01 Corpo", obj), ("02 Esqueleto", rig)]:
        grupo = bpy.data.collections.new(nome)
        cena.collection.children.link(grupo)
        grupo.objects.link(parte)
    usadas = {
        node.image for mat in obj.data.materials if mat and mat.node_tree
        for node in mat.node_tree.nodes if node.type == "TEX_IMAGE" and node.image
    }
    if not usadas:
        raise ValueError("cena sem mapas")
    for img in usadas:
        origem = Path(bpy.path.abspath(img.filepath))
        if origem.suffix.lower() != ".png" or origem.resolve().parent != pasta.resolve() or origem.is_symlink():
            raise ValueError("mapa externo ao staging")
        data = origem.read_bytes()
        # Encurtar filepath_raw deixa parte da origem após o NUL do campo C.
        # Um bloco novo nunca recebe o caminho absoluto do arquivo de trabalho.
        copia = bpy.data.images.new(origem.name, width=img.size[0], height=img.size[1])
        copia.source = "FILE"
        copia.filepath_raw = "//" + origem.name
        copia.colorspace_settings.name = img.colorspace_settings.name
        copia.alpha_mode = img.alpha_mode
        copia.pack(data=data, data_len=len(data))
        if not copia.packed_file or copia.packed_file.data != data:
            raise ValueError("imagem não incorporada")
        for mat in obj.data.materials:
            if mat and mat.node_tree:
                for node in mat.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and node.image == img:
                        node.image = copia
    bpy.data.libraries.write(str(arquivo), {cena, *acoes}, path_remap="NONE", fake_user=True, compress=False)
