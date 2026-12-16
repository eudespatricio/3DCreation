"""Bake pbr buffers."""

from __future__ import annotations

import importlib
from array import array
try:
    np = importlib.import_module("numpy")
except ImportError:  # pragma: no cover - fallback puro fora do Blender
    np = None  # type: ignore[assignment]


if __package__:
    from .bake_pbr_alpha import (
        _srgb_to_linear_val,
        _linear_to_srgb_val,
        _srgb_to_linear_np,
        _linear_to_srgb_np,
    )
else:
    from bake_pbr_alpha import (
        _srgb_to_linear_val,
        _linear_to_srgb_val,
        _srgb_to_linear_np,
        _linear_to_srgb_np,
    )


def _ler_mascara_hints_dieletrico(img_hints_valid, px: int):
    if img_hints_valid is None or not getattr(img_hints_valid, "size", None):
        return None, None
    hw, hh = int(img_hints_valid.size[0]), int(img_hints_valid.size[1])
    total_h = hw * hh * 4
    if hw <= 0 or hh <= 0 or len(getattr(img_hints_valid, "pixels", ())) != total_h:
        return None, None
    hbuf = array("f", [0.0]) * total_h
    img_hints_valid.pixels.foreach_get(hbuf)
    if np is not None:
        hb = np.frombuffer(hbuf, dtype=np.float32).reshape(hh, hw, 4)
        if (hw, hh) != (px, px):
            sy = (np.arange(px) * hh) // px
            sx = (np.arange(px) * hw) // px
            hb = hb[sy[:, None], sx[None, :], :]
        valid = hb[:, :, 2] >= 0.5
        return valid, valid & (hb[:, :, 0] < 0.35)
    if (hw, hh) == (px, px):
        valid = [hbuf[i + 2] >= 0.5 for i in range(0, total_h, 4)]
        diel = [valid[idx] and hbuf[idx * 4] < 0.35 for idx in range(px * px)]
        return valid, diel
    ys = [min(hh - 1, (y * hh) // px) for y in range(px)]
    xs = [min(hw - 1, (x * hw) // px) for x in range(px)]
    valid, diel = [], []
    for sy in ys:
        row = sy * hw
        for sx in xs:
            off = (row + sx) * 4
            v_ok = hbuf[off + 2] >= 0.5
            valid.append(v_ok)
            diel.append(v_ok and hbuf[off] < 0.35)
    return valid, diel


def _ler_mascara_hints_valid(img_hints_valid, px: int):
    return _ler_mascara_hints_dieletrico(img_hints_valid, px)[0]


def _mesclar_vista_buffers(
    bc_buf, vw_buf, w_buf, px: int, peso_max: float, valid_hints,
    *, gain_min: float = 0.80, gain_max: float = 1.25, diel_mask=None,
    ganho_por_canal: bool = False,
) -> tuple[float, int]:
    total_f = px * px * 4
    g_min, g_max = float(gain_min), float(gain_max)
    if np is not None:
        bc_arr = np.frombuffer(bc_buf, dtype=np.float32).reshape(px, px, 4)
        vw_arr = np.frombuffer(vw_buf, dtype=np.float32).reshape(px, px, 4)
        w_arr = np.frombuffer(w_buf, dtype=np.float32).reshape(px, px, 4)[:, :, 0]

        bc_lin = _srgb_to_linear_np(bc_arr[:, :, :3])
        vw_lin = _srgb_to_linear_np(vw_arr[:, :, :3])
        lum_nat = 0.2126 * bc_lin[:, :, 0] + 0.7152 * bc_lin[:, :, 1] + 0.0722 * bc_lin[:, :, 2]
        lum_vw = 0.2126 * vw_lin[:, :, 0] + 0.7152 * vw_lin[:, :, 1] + 0.0722 * vw_lin[:, :, 2]
        gain_mask = (w_arr >= 0.55) & (lum_nat > 0.01)
        if valid_hints is not None:
            gain_mask &= np.asarray(valid_hints, dtype=bool).reshape(px, px)
        if diel_mask is not None:
            diel_gain = gain_mask & np.asarray(diel_mask, dtype=bool).reshape(px, px)
            if int(np.count_nonzero(diel_gain)) >= 64:
                gain_mask = diel_gain
        cnt_ov = int(np.count_nonzero(gain_mask))
        gain_c = None
        if ganho_por_canal:
            if cnt_ov >= 64:
                soma_nat_c = np.sum(bc_lin[gain_mask], axis=0)
                soma_vw_c = np.maximum(np.sum(vw_lin[gain_mask], axis=0), 1e-4)
                gain_c = np.clip(soma_nat_c / soma_vw_c, g_min, g_max).astype(np.float32)
                gain = float(0.2126 * gain_c[0] + 0.7152 * gain_c[1] + 0.0722 * gain_c[2])
            else:
                gain_c = np.ones(3, dtype=np.float32)
                gain = 1.0
        else:
            soma_vw = float(np.sum(lum_vw[gain_mask])) if cnt_ov >= 16 else 0.0
            gain = max(g_min, min(g_max, float(np.sum(lum_nat[gain_mask])) / soma_vw)) if (cnt_ov >= 16 and soma_vw > 1e-4) else 1.0

        blend_mask = w_arr > 0.01
        n_blend = int(np.count_nonzero(blend_mask))
        if n_blend > 0:
            w_eff = np.minimum(w_arr[blend_mask], peso_max)[:, None]
            t_sh = np.clip((lum_vw[blend_mask] - 0.02) / 0.10, 0.0, 1.0)
            smooth_sh = (t_sh * t_sh * (3.0 - 2.0 * t_sh))[:, None]
            if gain_c is not None:
                gain_eff = np.where(gain_c[None, :] > 1.0, 1.0 + (gain_c[None, :] - 1.0) * smooth_sh, gain_c[None, :])
            elif gain > 1.0:
                gain_eff = 1.0 + (gain - 1.0) * smooth_sh
            else:
                gain_eff = gain
            vw_sc = np.clip(vw_lin[blend_mask] * gain_eff, 0.0, 1.0)
            out_lin = np.clip(bc_lin[blend_mask] * (1.0 - w_eff) + vw_sc * w_eff, 0.0, 1.0)
            bc_arr[blend_mask, :3] = _linear_to_srgb_np(out_lin)
        return gain, n_blend

    soma_nat = soma_vw = soma_nat_diel = soma_vw_diel = 0.0
    cnt_ov = cnt_diel = 0
    for p_idx, i in enumerate(range(0, total_f, 4)):
        if w_buf[i] < 0.55 or (valid_hints is not None and not valid_hints[p_idx]):
            continue
        r_l, g_l, b_l = _srgb_to_linear_val(bc_buf[i]), _srgb_to_linear_val(bc_buf[i + 1]), _srgb_to_linear_val(bc_buf[i + 2])
        lum_nat = 0.2126 * r_l + 0.7152 * g_l + 0.0722 * b_l
        if lum_nat <= 0.01:
            continue
        vr_l, vg_l, vb_l = _srgb_to_linear_val(vw_buf[i]), _srgb_to_linear_val(vw_buf[i + 1]), _srgb_to_linear_val(vw_buf[i + 2])
        lum_vw = 0.2126 * vr_l + 0.7152 * vg_l + 0.0722 * vb_l
        soma_nat += lum_nat
        soma_vw += lum_vw
        cnt_ov += 1
        if diel_mask is not None and diel_mask[p_idx]:
            soma_nat_diel += lum_nat
            soma_vw_diel += lum_vw
            cnt_diel += 1
    if diel_mask is not None and cnt_diel >= 64:
        soma_nat, soma_vw, cnt_ov = soma_nat_diel, soma_vw_diel, cnt_diel
    gain = max(g_min, min(g_max, soma_nat / soma_vw)) if (cnt_ov >= 16 and soma_vw > 1e-4) else 1.0

    n_blend = 0
    for i in range(0, total_f, 4):
        w = w_buf[i]
        if w <= 0.01:
            continue
        w_eff = peso_max if w > peso_max else w
        inv_w = 1.0 - w_eff
        v_lin_rgb = (_srgb_to_linear_val(vw_buf[i]), _srgb_to_linear_val(vw_buf[i + 1]), _srgb_to_linear_val(vw_buf[i + 2]))
        if gain > 1.0:
            lum_v = 0.2126 * v_lin_rgb[0] + 0.7152 * v_lin_rgb[1] + 0.0722 * v_lin_rgb[2]
            t_sh = max(0.0, min(1.0, (lum_v - 0.02) / 0.10))
            gain_eff = 1.0 + (gain - 1.0) * (t_sh * t_sh * (3.0 - 2.0 * t_sh))
        else:
            gain_eff = gain
        for c_k in range(3):
            b_lin = _srgb_to_linear_val(bc_buf[i + c_k])
            v_lin = min(1.0, v_lin_rgb[c_k] * gain_eff)
            bc_buf[i + c_k] = _linear_to_srgb_val(min(1.0, max(0.0, b_lin * inv_w + v_lin * w_eff)))
        n_blend += 1
    return gain, n_blend
