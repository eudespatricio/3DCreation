"""Extrude mascara."""

from __future__ import annotations

from array import array


_MOORE_DIRS = (
    (-1, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, -1),
)


def _prox_pot(n: int, minimo: int = 64, maximo: int = 1024) -> int:
    """Retorna potencia de 2 valida mais proxima/teto dentro de ``[minimo, maximo]``."""
    v = max(minimo, min(maximo, int(n)))
    if (v & (v - 1)) == 0:
        return v
    p = 1
    while p < v and p < maximo:
        p <<= 1
    return max(minimo, min(maximo, p))


def _amostrar_mascara(
    buf: array, w: int, h: int, max_dim: int = 128
) -> tuple[list[list[bool]], int, int, bool]:
    """Reduz a imagem para grade binaria ``[gh][gw]`` preservando proporcao."""
    escala = min(1.0, float(max_dim) / float(max(w, h)))
    gw = max(8, min(w, int(round(w * escala))))
    gh = max(8, min(h, int(round(h * escala))))

    passo_alfa = max(1, (w * h) // 65536)
    min_alpha = 1.0
    for idx in range(3, len(buf), 4 * passo_alfa):
        a = buf[idx]
        if a < min_alpha:
            min_alpha = a
            if min_alpha < 0.99:
                break
    usa_alfa = min_alpha < 0.99

    grade_rgb: list[list[tuple[float, float, float]]] = []
    grade_a: list[list[float]] = []

    for gy in range(gh):
        y0 = int(gy * h / gh)
        y1 = max(y0 + 1, int((gy + 1) * h / gh))
        sy = max(1, (y1 - y0) // 3)
        linha_rgb: list[tuple[float, float, float]] = []
        linha_a: list[float] = []
        for gx in range(gw):
            x0 = int(gx * w / gw)
            x1 = max(x0 + 1, int((gx + 1) * w / gw))
            sx = max(1, (x1 - x0) // 3)
            sr = sg = sb = sa = 0.0
            max_a = 0.0
            n = 0
            for py in range(y0, y1, sy):
                base_row = py * w * 4
                for px in range(x0, x1, sx):
                    idx = base_row + px * 4
                    sr += buf[idx]
                    sg += buf[idx + 1]
                    sb += buf[idx + 2]
                    a = buf[idx + 3]
                    sa += a
                    if a > max_a:
                        max_a = a
                    n += 1
            inv = 1.0 / max(n, 1)
            linha_rgb.append((sr * inv, sg * inv, sb * inv))
            linha_a.append(max(sa * inv, max_a * 0.85))
        grade_rgb.append(linha_rgb)
        grade_a.append(linha_a)

    mask = [[False] * gw for _ in range(gh)]
    if usa_alfa:
        for gy in range(gh):
            for gx in range(gw):
                mask[gy][gx] = grade_a[gy][gx] >= 0.45
    else:
        cantos = [
            grade_rgb[0][0],
            grade_rgb[0][gw - 1],
            grade_rgb[gh - 1][0],
            grade_rgb[gh - 1][gw - 1],
        ]
        bg = tuple((sorted(c[k] for c in cantos)[1] + sorted(c[k] for c in cantos)[2]) * 0.5 for k in range(3))
        limiar_sq = 0.12 * 0.12
        for gy in range(gh):
            for gx in range(gw):
                r, g, b = grade_rgb[gy][gx]
                dr = r - bg[0]
                dg = g - bg[1]
                db = b - bg[2]
                mask[gy][gx] = (dr * dr + dg * dg + db * db) > limiar_sq

    return mask, gw, gh, usa_alfa


def _maior_componente_8(mask: list[list[bool]], gw: int, gh: int) -> list[tuple[int, int]]:
    """Seleciona a maior componente 8-conexa de pixels ativos."""
    vistos = [[False] * gw for _ in range(gh)]
    melhor: list[tuple[int, int]] = []
    for sy in range(gh):
        for sx in range(gw):
            if not mask[sy][sx] or vistos[sy][sx]:
                continue
            pilha = [(sx, sy)]
            vistos[sy][sx] = True
            comp: list[tuple[int, int]] = []
            while pilha:
                cx, cy = pilha.pop()
                comp.append((cx, cy))
                for dx, dy in _MOORE_DIRS:
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < gw and 0 <= ny < gh and mask[ny][nx] and not vistos[ny][nx]:
                        vistos[ny][nx] = True
                        pilha.append((nx, ny))
            if len(comp) > len(melhor):
                melhor = comp
    return melhor


def _filtrar_buracos_pequenos(
    grade: list[list[bool]], pw: int, ph: int, min_pixels: int | None = None
) -> list[list[tuple[int, int]]]:
    """Preenche micro-ruidos internos e extrai contornos de recortes reais >= min_pixels."""
    if min_pixels is None:
        min_pixels = max(12, int(pw * ph * 0.0012))
    ext = [[False] * pw for _ in range(ph)]
    pilha = [(0, 0)]
    ext[0][0] = True
    while pilha:
        cx, cy = pilha.pop()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < pw and 0 <= ny < ph and not ext[ny][nx] and not grade[ny][nx]:
                ext[ny][nx] = True
                pilha.append((nx, ny))

    visitado = [[False] * pw for _ in range(ph)]
    buracos_reais: list[list[tuple[int, int]]] = []
    for y in range(ph):
        for x in range(pw):
            if grade[y][x] or ext[y][x] or visitado[y][x]:
                continue
            comp: list[tuple[int, int]] = []
            q = [(x, y)]
            visitado[y][x] = True
            while q:
                px, py = q.pop()
                comp.append((px, py))
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = px + dx, py + dy
                    if (
                        0 <= nx < pw
                        and 0 <= ny < ph
                        and not visitado[ny][nx]
                        and not grade[ny][nx]
                        and not ext[ny][nx]
                    ):
                        visitado[ny][nx] = True
                        q.append((nx, ny))
            if len(comp) >= min_pixels:
                buraco_grade = [[False] * pw for _ in range(ph)]
                for hx, hy in comp:
                    buraco_grade[hy][hx] = True
                exp_b = _expandir_2x2(buraco_grade, pw, ph)
                contorno_b = _tracar_moore(exp_b, pw + 1, ph + 1)
                if len(contorno_b) >= 4:
                    buracos_reais.append(contorno_b)
            # Preenche o buraco na grade externa para tracado limpo do perimetro exterior
            for hx, hy in comp:
                grade[hy][hx] = True
    return buracos_reais


def _expandir_2x2(grade: list[list[bool]], pw: int, ph: int) -> list[list[bool]]:
    """Garante espessura minima de 2 celulas (evita espinhos de 1px no Moore-Neighbor)."""
    out = [[False] * (pw + 1) for _ in range(ph + 1)]
    for y in range(ph):
        for x in range(pw):
            if grade[y][x]:
                out[y][x] = True
                out[y][x + 1] = True
                out[y + 1][x] = True
                out[y + 1][x + 1] = True
    return out


def _tracar_moore(grade: list[list[bool]], pw: int, ph: int) -> list[tuple[int, int]]:
    """Extrai contorno externo usando Moore-Neighbor (criterio de parada por transicao)."""
    sx = sy = -1
    for y in range(ph):
        for x in range(pw):
            if grade[y][x]:
                sx, sy = x, y
                break
        if sx >= 0:
            break
    if sx < 0:
        return []

    contorno: list[tuple[int, int]] = [(sx, sy)]
    cx, cy = sx, sy
    back_dir = 0  # W=(sx-1, sy) e garantidamente fundo
    primeiro_passo: tuple[int, int, int] | None = None
    vistos: set[tuple[int, int, int]] = {(sx, sy, 0)}
    max_passos = pw * ph * 4 + 16

    for _ in range(max_passos):
        achou = False
        prev_bg_dir = back_dir
        for offset in range(1, 9):
            d = (back_dir + offset) % 8
            dx, dy = _MOORE_DIRS[d]
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < pw and 0 <= ny < ph and grade[ny][nx]:
                bx = (cx + _MOORE_DIRS[prev_bg_dir][0]) - nx
                by = (cy + _MOORE_DIRS[prev_bg_dir][1]) - ny
                novo_back = 0
                for idx_d, (ddx, ddy) in enumerate(_MOORE_DIRS):
                    if ddx == bx and ddy == by:
                        novo_back = idx_d
                        break
                estado = (nx, ny, novo_back)
                if primeiro_passo is None:
                    primeiro_passo = estado
                elif estado == primeiro_passo or estado in vistos:
                    if len(contorno) > 1 and contorno[-1] == (sx, sy):
                        contorno.pop()
                    return contorno
                vistos.add(estado)
                cx, cy = nx, ny
                back_dir = novo_back
                achou = True
                if (cx, cy) != contorno[-1]:
                    contorno.append((cx, cy))
                break
            prev_bg_dir = d
        if not achou:
            break
    return contorno
