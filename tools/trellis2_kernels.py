"""Trellis2 kernels."""

from __future__ import annotations

import contextlib
import importlib
import itertools
import sys
from typing import Any
from trellis2_step_cache import _capturar_attr_original, _fazer_ref, _invocar_attr_capturado, _restaurar_attr_capturado


def aplicar_attn_backend(backend: str) -> dict[str, Any]:
    """Configura backend de atencao em runtime (incluindo ``sageattn`` via ``sageattention``)."""
    norm = str(backend or "flash_attn").strip()
    if norm == "sageattn":
        try:
            import sageattention  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("ATTN_BACKEND='sageattn' exige pacote sageattention instalado na venv") from exc
        sage_fn = getattr(sageattention, "sageattn", None)
        if not callable(sage_fn):
            raise RuntimeError("pacote sageattention sem funcao sageattn")
        _patchear_sage_trellis2(sage_fn)
        return {"backend": "sageattn", "sageattention_patched": True}

    if "trellis2_gguf.modules.attention.config" in sys.modules:
        attn_cfg = sys.modules["trellis2_gguf.modules.attention.config"]
        attn_cfg.BACKEND = norm
    # Nota: windowed_attn nao implementa 'sdpa'; mantemos sparse ATTN seguro em flash_attn fora de full_attn
    if norm == "sdpa" and "trellis2_gguf.modules.sparse.attention.full_attn" in sys.modules:
        _patchear_sparse_sdpa()
    return {"backend": norm, "sageattention_patched": False}


def _patchear_sparse_sdpa() -> None:
    mod_sp = sys.modules.get("trellis2_gguf.modules.sparse.attention.full_attn")
    cfg_sp = sys.modules.get("trellis2_gguf.modules.sparse.config")
    if mod_sp is None or cfg_sp is None:
        return
    orig_fn = getattr(mod_sp, "sparse_scaled_dot_product_attention", None)
    if not callable(orig_fn) or getattr(orig_fn, "_forge3d_sdpa_wrap", False):
        return

    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        prev = cfg_sp.ATTN
        cfg_sp.ATTN = "sdpa"
        try:
            return orig_fn(*args, **kwargs)
        finally:
            cfg_sp.ATTN = prev

    _wrapped._forge3d_sdpa_wrap = True  # type: ignore[attr-defined]
    mod_sp.sparse_scaled_dot_product_attention = _wrapped


def _patchear_sage_trellis2(sage_fn: Any) -> None:
    dense_mod = sys.modules.get("trellis2_gguf.modules.attention.full_attn")
    if dense_mod is not None and not getattr(dense_mod.scaled_dot_product_attention, "_forge3d_sage", False):
        orig_dense = dense_mod.scaled_dot_product_attention

        def _sage_dense(*args: Any, **kwargs: Any) -> Any:
            if len(args) + len(kwargs) == 1:
                qkv = args[0] if args else kwargs["qkv"]
                q, k, v = qkv.unbind(dim=2)
            elif len(args) + len(kwargs) == 2:
                q = args[0] if args else kwargs["q"]
                kv = args[1] if len(args) > 1 else kwargs["kv"]
                k, v = kv.unbind(dim=2)
            else:
                q = args[0] if args else kwargs["q"]
                k = args[1] if len(args) > 1 else kwargs["k"]
                v = args[2] if len(args) > 2 else kwargs["v"]
            if q.shape[-1] in (64, 96, 128) and q.shape[-1] == k.shape[-1] == v.shape[-1]:
                return sage_fn(q, k, v, tensor_layout="NHD", is_causal=False)
            return orig_dense(*args, **kwargs)

        _sage_dense._forge3d_sage = True  # type: ignore[attr-defined]
        dense_mod.scaled_dot_product_attention = _sage_dense

    sp_mod = sys.modules.get("trellis2_gguf.modules.sparse.attention.full_attn")
    if sp_mod is not None and not getattr(sp_mod.sparse_scaled_dot_product_attention, "_forge3d_sage", False):
        orig_sp = sp_mod.sparse_scaled_dot_product_attention

        def _sage_sparse(*args: Any, **kwargs: Any) -> Any:
            n_args = len(args) + len(kwargs)
            s_ref = None
            n_batch = 0
            if n_args == 1:
                qkv = args[0] if args else kwargs["qkv"]
                s_ref, n_batch = qkv, qkv.shape[0]
                if n_batch == 1 and qkv.feats.shape[-1] in (64, 96, 128):
                    q, k, v = qkv.feats.unbind(dim=1)
                    out = sage_fn(q.unsqueeze(0), k.unsqueeze(0), v.unsqueeze(0), tensor_layout="NHD", is_causal=False)[0]
                    return s_ref.replace(out)
            elif n_args == 2:
                q = args[0] if args else kwargs["q"]
                kv = args[1] if len(args) > 1 else kwargs["kv"]
                n_batch = q.shape[0]
                q_t = q.feats.unsqueeze(0) if sp_mod._is_varlen(q) else q
                k_raw, v_raw = (kv.feats.unbind(dim=1) if sp_mod._is_varlen(kv) else kv.unbind(dim=2))
                k_t = k_raw.unsqueeze(0) if sp_mod._is_varlen(kv) else k_raw
                v_t = v_raw.unsqueeze(0) if sp_mod._is_varlen(kv) else v_raw
                if n_batch == 1 and q_t.shape[-1] in (64, 96, 128):
                    out = sage_fn(q_t, k_t, v_t, tensor_layout="NHD", is_causal=False)
                    return q.replace(out[0]) if sp_mod._is_varlen(q) else out
            return orig_sp(*args, **kwargs)

        _sage_sparse._forge3d_sage = True  # type: ignore[attr-defined]
        sp_mod.sparse_scaled_dot_product_attention = _sage_sparse


def _importar_mod_opcional(nome: str) -> Any:
    mod = sys.modules.get(nome)
    if mod is not None:
        return mod
    try:
        return importlib.import_module(nome)
    except ImportError:
        return None


def aplicar_flex_gemm_algo(pipeline_type: str = "512") -> str:
    """Define ``FLEX_GEMM_ALGO`` ideal: ``masked_implicit_gemm_splitk`` em 512, ``implicit_gemm`` em 1024."""
    pt = str(pipeline_type or "512").strip().lower()
    algo = "implicit_gemm" if pt in ("1024", "1024_cascade", "1536_cascade") else "masked_implicit_gemm_splitk"
    spconv_cfg = _importar_mod_opcional("trellis2_gguf.modules.sparse.conv.config")
    if spconv_cfg is not None:
        spconv_cfg.FLEX_GEMM_ALGO = algo
    return algo


def instalar_defer_ss_load(pipe_cls: Any = None) -> bool:
    """Adia idempotentemente a 1a carga de ``sparse_structure_flow_model`` em ``run`` para apos DINOv3 (FP32)."""
    cls = pipe_cls
    if cls is None:
        mod_p = _importar_mod_opcional("trellis2_gguf.pipelines.trellis2_image_to_3d") or _importar_mod_opcional(
            "trellis2_gguf.pipelines"
        )
        cls = getattr(mod_p, "Trellis2ImageTo3DPipeline", None) if mod_p is not None else None
    orig_run = getattr(cls, "run", None) if cls is not None else None
    if cls is None or not callable(orig_run):
        sys.stderr.write("[trellis2_optim] aviso Trellis2ImageTo3DPipeline.run indisponivel para defer_ss\n")
        return False
    if getattr(orig_run, "_forge3d_defer_ss_load", False):
        return True

    def _wrapped_run(self: Any, *args: Any, **kwargs: Any) -> Any:
        if getattr(self, "isPixal3D", False) or not callable(getattr(self, "load_sparse_structure_model", None)):
            return orig_run(self, *args, **kwargs)
        orig_spec = _capturar_attr_original(self, "load_sparse_structure_model")
        _, modo_l, alvo_l = orig_spec
        self_ref = _fazer_ref(self)
        skipped_first = [False]

        def _lazy_ss(*l_args: Any, **l_kwargs: Any) -> Any:
            p = self_ref()
            if p is None:
                raise ReferenceError("pipeline ja coletado durante defer_ss")
            if not skipped_first[0]:
                skipped_first[0] = True
                ms = getattr(p, "models", None)
                if isinstance(ms, dict):
                    ms.setdefault("sparse_structure_flow_model", None)
                return None
            _restaurar_attr_capturado(p, "load_sparse_structure_model", orig_spec, _lazy_ss)
            return _invocar_attr_capturado(p, modo_l, alvo_l, l_args, l_kwargs)

        self.load_sparse_structure_model = _lazy_ss
        try:
            return orig_run(self, *args, **kwargs)
        finally:
            _restaurar_attr_capturado(self, "load_sparse_structure_model", orig_spec, _lazy_ss)

    _wrapped_run._forge3d_defer_ss_load = True  # type: ignore[attr-defined]
    cls._forge3d_orig_run_defer_ss = orig_run
    cls.run = _wrapped_run
    return True


def instalar_cu_seqlens_cache(max_entries: int = 64) -> dict[str, Any]:
    """Cacheia ``cu_seqlens`` por ``(tuple(seqlen), str(device))`` em ``sparse_scaled_dot_product_attention``."""
    limite = max(1, int(max_entries))
    fa_mod = _importar_mod_opcional("trellis2_gguf.modules.sparse.attention.full_attn")
    orig_fn = getattr(fa_mod, "sparse_scaled_dot_product_attention", None) if fa_mod is not None else None
    if fa_mod is None or not callable(orig_fn):
        sys.stderr.write("[trellis2_optim] aviso full_attn indisponivel para cu_seqlens_cache\n")
        return {"ativo": False, "max_entries": limite, "hits": 0, "misses": 0, "cache": {}}

    if getattr(orig_fn, "_forge3d_cu_cache_wrap", False):
        state_prev: dict[str, Any] = orig_fn._forge3d_cu_state
        state_prev["max_entries"] = limite
        c_dict = state_prev["cache"]
        while len(c_dict) > limite:
            c_dict.pop(next(iter(c_dict)))
        return state_prev

    cu_cache: dict[tuple[tuple[int, ...], str], Any] = {}
    state: dict[str, Any] = {"ativo": True, "max_entries": limite, "hits": 0, "misses": 0, "cache": cu_cache}

    def _get_cu(seqlen: list[int], device: Any, tm: Any) -> Any:
        key = (tuple(int(x) for x in seqlen), str(device))
        if key in cu_cache:
            val = cu_cache.pop(key)
            cu_cache[key] = val
            state["hits"] += 1
            return val
        state["misses"] += 1
        prefix = [0, *itertools.accumulate(int(x) for x in seqlen)]
        t = tm.tensor(prefix, dtype=getattr(tm, "int32", "int32"), device=device)
        if callable(getattr(t, "int", None)) and callable(getattr(t, "to", None)):
            t = t.int().to(device)
        cap = max(1, int(state["max_entries"]))
        while len(cu_cache) >= cap:
            cu_cache.pop(next(iter(cu_cache)))
        cu_cache[key] = t
        return t

    def _garantir_cum(obj: Any, seq: list[int], dev: Any, tm: Any) -> Any:
        cum = getattr(obj, "cum_seqlen", None)
        if cum is not None:
            return cum.int() if callable(getattr(cum, "int", None)) else cum
        cu = _get_cu(seq, dev, tm)
        with contextlib.suppress(AttributeError, TypeError):
            obj.cum_seqlen = cu
        return cu

    def _fast_sparse_attn(*args: Any, **kwargs: Any) -> Any:
        sp_cfg = sys.modules.get("trellis2_gguf.modules.sparse.config") or getattr(fa_mod, "config", None)
        if getattr(sp_cfg, "ATTN", None) != "flash_attn":
            return orig_fn(*args, **kwargs)
        tm = getattr(fa_mod, "torch", None) or _importar_mod_opcional("torch")
        if tm is None:
            return orig_fn(*args, **kwargs)
        fa_pkg = getattr(fa_mod, "flash_attn", None) or _importar_mod_opcional("flash_attn")
        if fa_pkg is not None:
            fa_mod.flash_attn = fa_pkg
        is_vl = getattr(
            fa_mod,
            "_is_varlen",
            lambda x: getattr(x, "layout", None) is not None and (hasattr(x, "feats") or hasattr(x, "cum_seqlen")),
        )
        n_args = len(args) + len(kwargs)
        if n_args == 1:
            qkv = args[0] if args else kwargs["qkv"]
            if is_vl(qkv):
                n_b = qkv.shape[0] if getattr(qkv, "shape", None) is not None else len(qkv.layout)
                q_seq = [qkv.layout[i].stop - qkv.layout[i].start for i in range(n_b)]
                cu_q = _garantir_cum(qkv, q_seq, qkv.device, tm)
                if fa_pkg is not None and hasattr(qkv, "feats"):
                    return qkv.replace(fa_pkg.flash_attn_varlen_qkvpacked_func(qkv.feats, cu_q, max(q_seq)))
        elif n_args == 2:
            q = args[0] if args else kwargs["q"]
            kv = args[1] if len(args) > 1 else kwargs["kv"]
            if is_vl(q):
                n_b = q.shape[0] if getattr(q, "shape", None) is not None else len(q.layout)
                q_seq = [q.layout[i].stop - q.layout[i].start for i in range(n_b)]
                cu_q = _garantir_cum(q, q_seq, q.device, tm)
                if is_vl(kv):
                    n_kv = kv.shape[0] if getattr(kv, "shape", None) is not None else len(kv.layout)
                    kv_seq = [kv.layout[i].stop - kv.layout[i].start for i in range(n_kv)]
                    cu_kv = _garantir_cum(kv, kv_seq, q.device, tm)
                    kv_f = getattr(kv, "feats", None)
                else:
                    n, l_kv, _, h, c = kv.shape
                    kv_seq = [l_kv] * n
                    cu_kv = _get_cu(kv_seq, q.device, tm)
                    kv_f = kv.reshape(n * l_kv, 2, h, c)
                if fa_pkg is not None and hasattr(q, "feats") and kv_f is not None:
                    return q.replace(
                        fa_pkg.flash_attn_varlen_kvpacked_func(q.feats, kv_f, cu_q, cu_kv, max(q_seq), max(kv_seq))
                    )
        elif n_args == 3:
            q = args[0] if args else kwargs["q"]
            k = args[1] if len(args) > 1 else kwargs["k"]
            v = args[2] if len(args) > 2 else kwargs["v"]
            if is_vl(q):
                n_b = q.shape[0] if getattr(q, "shape", None) is not None else len(q.layout)
                q_seq = [q.layout[i].stop - q.layout[i].start for i in range(n_b)]
                cu_q = _garantir_cum(q, q_seq, q.device, tm)
                if is_vl(k):
                    n_kv = k.shape[0] if getattr(k, "shape", None) is not None else len(k.layout)
                    kv_seq = [k.layout[i].stop - k.layout[i].start for i in range(n_kv)]
                    cu_kv = _garantir_cum(k, kv_seq, q.device, tm)
                    k_f, v_f = getattr(k, "feats", None), getattr(v, "feats", None)
                else:
                    n, l_kv, h, ci = k.shape
                    kv_seq = [l_kv] * n
                    cu_kv = _get_cu(kv_seq, q.device, tm)
                    k_f, v_f = k.reshape(n * l_kv, h, ci), v.reshape(n * l_kv, h, v.shape[-1])
                if fa_pkg is not None and hasattr(q, "feats") and k_f is not None and v_f is not None:
                    return q.replace(
                        fa_pkg.flash_attn_varlen_func(q.feats, k_f, v_f, cu_q, cu_kv, max(q_seq), max(kv_seq))
                    )
        return orig_fn(*args, **kwargs)

    _fast_sparse_attn._forge3d_cu_cache_wrap = True  # type: ignore[attr-defined]
    _fast_sparse_attn._forge3d_cu_state = state  # type: ignore[attr-defined]
    fa_mod._forge3d_orig_sparse_sdpa = orig_fn
    fa_mod.sparse_scaled_dot_product_attention = _fast_sparse_attn
    return state
