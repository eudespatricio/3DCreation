"""I23d alpha."""

from __future__ import annotations

from typing import Any


def _limpar_ruido_alfa(imagem, alfa_minimo: int = 24):
    """Zera pixels quase transparentes (< ``alfa_minimo``) sem alterar RGB restante."""
    from PIL import Image

    rgba = imagem.convert("RGBA")
    raw = bytearray(rgba.tobytes())
    for i in range(0, len(raw), 4):
        if raw[i + 3] < alfa_minimo:
            raw[i] = 0
            raw[i + 1] = 0
            raw[i + 2] = 0
            raw[i + 3] = 0
    return Image.frombytes("RGBA", rgba.size, bytes(raw))


def _desmultiplicar_alfa(imagem, alfa_minimo: int = 24):
    """Desfaz pre-multiplicacao do rembg (Image.composite) e zera ruido < ``alfa_minimo``."""
    from PIL import Image

    rgba = imagem.convert("RGBA")
    raw = bytearray(rgba.tobytes())
    for i in range(0, len(raw), 4):
        a = raw[i + 3]
        if a < alfa_minimo:
            raw[i] = 0
            raw[i + 1] = 0
            raw[i + 2] = 0
            raw[i + 3] = 0
        elif a < 255:
            # rembg.naive_cutout usa Image.composite(..., 0, mask), que multiplica RGB por alpha.
            raw[i] = min(255, round(raw[i] * 255 / a))
            raw[i + 1] = min(255, round(raw[i + 1] * 255 / a))
            raw[i + 2] = min(255, round(raw[i + 2] * 255 / a))
    return Image.frombytes("RGBA", rgba.size, bytes(raw))


def _erodir_alfa_seguro(
    rgba,
    alfa_minimo: int = 24,
    razao_opaca_minima: float = 0.08,
):
    """Erode 1px na mascara alfa apenas se a area opaca restante ficar >= ``razao_opaca_minima``."""
    from PIL import ImageFilter

    alfa = rgba.getchannel("A")
    alfa_erodido = alfa.filter(ImageFilter.MinFilter(3))
    dados = alfa_erodido.tobytes()
    total = max(len(dados), 1)
    opacos = sum(1 for val in dados if val >= alfa_minimo)
    if opacos / total < razao_opaca_minima:
        return rgba
    resultado = rgba.copy()
    resultado.putalpha(alfa_erodido)
    return resultado


def _bleed_rgb_borda_transparente(rgba, raio: int = 6):
    """Preenche pixels alpha==0 com a cor da borda mais proxima (sem blur no interior opaco)."""
    from PIL import Image, ImageFilter

    img = rgba.convert("RGBA")
    r_ch, g_ch, b_ch, a_ch = img.split()
    if a_ch.getextrema()[0] == 255 or a_ch.getextrema()[1] == 0:
        return img

    mask_bin = a_ch.point(lambda a: 255 if a >= 128 else 0)
    m_bytes = mask_bin.tobytes()
    mask_f = mask_bin.filter(ImageFilter.BoxBlur(raio)).tobytes()
    a_bytes = a_ch.tobytes()

    canais_out: list[Any] = []
    for canal in (r_ch, g_ch, b_ch):
        orig = canal.tobytes()
        zerado = Image.frombytes(
            "L",
            img.size,
            bytes(v if m else 0 for v, m in zip(orig, m_bytes)),
        )
        borrado = zerado.filter(ImageFilter.BoxBlur(raio)).tobytes()
        ajustado = bytes(
            orig[i]
            if a_bytes[i] >= 128
            else (min(255, round(borrado[i] * 255.0 / mask_f[i])) if mask_f[i] > 0 else orig[i])
            for i in range(len(orig))
        )
        canais_out.append(Image.frombytes("L", img.size, ajustado))
    return Image.merge("RGBA", (*canais_out, a_ch))


def _gerar_cutout_para_textura(
    imagem,
    *,
    desmultiplicar: bool,
    alfa_minimo: int = 160,
    razao_opaca_minima: float = 0.08,
):
    """Prepara RGBA alinhado com borda limpa e bleed de cor para projecao UV sem halo."""
    from PIL import Image

    rgba = imagem.convert("RGBA")
    if desmultiplicar:
        rgba = _desmultiplicar_alfa(rgba, alfa_minimo=alfa_minimo)
    # Mantem nucleo opaco sem comer a silhueta dos membros; borda alpha<160 vira 0 + RGB bleed.
    raw = bytearray(rgba.tobytes())
    for i in range(0, len(raw), 4):
        if raw[i + 3] < alfa_minimo:
            raw[i + 3] = 0
        else:
            raw[i + 3] = 255
    rgba = Image.frombytes("RGBA", rgba.size, bytes(raw))
    if desmultiplicar:
        rgba = _erodir_alfa_seguro(
            rgba,
            alfa_minimo=200,
            razao_opaca_minima=razao_opaca_minima,
        )
    return _bleed_rgb_borda_transparente(rgba, raio=6)


def _compor_cutout_neutro(
    imagem,
    *,
    desmultiplicar: bool,
    alfa_minimo: int = 24,
    razao_opaca_minima: float = 0.08,
):
    """Compoe recorte RGBA sobre cinza neutro (128, 128, 128) sem halo escuro."""
    from PIL import Image

    rgba = imagem.convert("RGBA")
    if desmultiplicar:
        rgba = _desmultiplicar_alfa(rgba, alfa_minimo=alfa_minimo)
        rgba = _erodir_alfa_seguro(
            rgba,
            alfa_minimo=alfa_minimo,
            razao_opaca_minima=razao_opaca_minima,
        )
    fundo = Image.new("RGBA", rgba.size, (128, 128, 128, 255))
    return Image.alpha_composite(fundo, rgba).convert("RGB")
