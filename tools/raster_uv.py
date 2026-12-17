"""Atlas em ordem de linhas V crescente. Inverter V só na fronteira glTF.

Centro (x+.5,y+.5), produtos orientados float64, interpolação para float32.
Aresta inclusiva se sobe ou aponta à esquerda em CCW. Primeira face vence.
"""
import time

try:
    import numpy as np
    from numba import njit
except ImportError as exc:
    raise RuntimeError("backend UV requer NumPy e Numba na venv tecnica") from exc


@njit(inline="always")
def _lado(a, b, x, y):
    inverter = a[1] > b[1] or (a[1] == b[1] and a[0] < b[0])
    if inverter:
        a, b = b, a
    dx, dy = b[0]-a[0], b[1]-a[1]
    val = dx*(y-a[1]) - dy*(x-a[0])
    if inverter:
        return -val, val < 0
    return val, val >= 0


@njit
def _projetar(uv, vertices, faces, n, guardar):
    mask = np.zeros((n,n), np.bool_)
    xyz = np.zeros((n,n,3), np.float32)
    ids = np.full((n,n) if guardar else (0,0), -1, np.int32)
    for i in range(len(faces)):
        ia, ib, ic = faces[i]
        a, b, c = uv[ia], uv[ib], uv[ic]
        area = _lado(a,b,c[0],c[1])[0]
        if area == 0:
            continue
        if area < 0:
            b, c = c, b
            ib, ic = ic, ib
            area = -area
        x0 = max(0,int(np.ceil(min(a[0],b[0],c[0])-.5)))
        x1 = min(n,int(np.floor(max(a[0],b[0],c[0])-.5))+1)
        y0 = max(0,int(np.ceil(min(a[1],b[1],c[1])-.5)))
        y1 = min(n,int(np.floor(max(a[1],b[1],c[1])-.5))+1)
        for y in range(y0,y1):
            for x in range(x0,x1):
                if mask[y,x]:
                    continue
                wa, pa = _lado(b,c,x+.5,y+.5)
                wb, pb = _lado(c,a,x+.5,y+.5)
                wc, pc = _lado(a,b,x+.5,y+.5)
                if pa and pb and pc:
                    mask[y,x] = True
                    if guardar:
                        ids[y,x] = i
                    for j in range(3):
                        xyz[y,x,j] = (wa*vertices[ia,j]+wb*vertices[ib,j]+wc*vertices[ic,j])/area
    return mask, xyz, ids


def rasterizar(uv, vertices, faces, n, donos=False):
    if not 1 <= n <= 4096:
        raise ValueError("atlas fora de 1..4096")
    u, v = [np.ascontiguousarray(a, dtype=np.float64) for a in (uv,vertices)]
    f = np.asarray(faces)
    if (u.shape != (len(v),2) or v.shape != (len(v),3) or f.ndim != 2 or f.shape[1] != 3
            or f.dtype.kind not in "iu" or (f.size and (f.min() < 0 or f.max() >= len(v)))
            or not np.isfinite(u).all() or not np.isfinite(v).all()):
        raise ValueError("malha UV invalida")
    m, p, ids = _projetar(u*n, v, np.ascontiguousarray(f, dtype=np.int64), n, donos)
    if not np.isfinite(p).all():
        raise ValueError("XYZ nao finito")
    return (m,p,ids) if donos else (m,p)


def tensores(uv, vertices, faces, n):
    import torch
    inicio = time.monotonic()
    m, p = rasterizar(*(a.detach().cpu().numpy() for a in (uv, vertices, faces)), n)
    if not m.any():
        raise ValueError("atlas sem cobertura")
    print("UV_CPU", n, int(m.sum()), round(time.monotonic()-inicio, 4), flush=True)
    return torch.from_numpy(m).to(vertices.device), torch.from_numpy(p).to(vertices.device)
