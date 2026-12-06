#!/usr/bin/env python3
"""Single-load precision-preserving BF16 e SDNQ hibrido (int8+SVD32) para TRELLIS.2-4B (MIT, I9)."""

from __future__ import annotations

import contextlib, importlib, importlib.util, inspect, json, os, sys, types  # noqa: E401
from pathlib import Path
from typing import Any

SDNQ_HYBRID_DITS: frozenset[str] = frozenset({"slat_flow_img2shape_dit_1_3B_512_bf16", "slat_flow_imgshape2tex_dit_1_3B_512_bf16"})
SDNQ_MODOS_VALIDOS: tuple[str, ...] = ("auto", "hybrid", "off")


def _importar_ou_sys(nome: str) -> Any:
    mod = sys.modules.get(nome)
    return mod if mod is not None else importlib.import_module(nome)


def _importar_ou_sys_opcional(nome: str) -> Any:
    mod = sys.modules.get(nome)
    if mod is not None:
        return mod
    try:
        return importlib.import_module(nome)
    except ImportError:
        return None


def resolver_modo_sdnq(raw: str | None = None) -> str:
    """Valida e normaliza ``FORGE3D_TRELLIS2_SDNQ`` (``auto`` | ``hybrid`` | ``off``)."""
    bruto = os.environ.get("FORGE3D_TRELLIS2_SDNQ", "auto") if raw is None else raw
    val = str(bruto or "auto").strip().lower() or "auto"
    if val not in SDNQ_MODOS_VALIDOS:
        raise ValueError(f"FORGE3D_TRELLIS2_SDNQ invalido: {val!r} (aceitos: {', '.join(SDNQ_MODOS_VALIDOS)})")
    return val


def resolver_sdnq_dir(models_dir: Path) -> Path:
    """Resolve diretorio de checkpoints SDNQ hibridos (env ``FORGE3D_TRELLIS2_SDNQ_DIR`` ou padrao)."""
    env = os.environ.get("FORGE3D_TRELLIS2_SDNQ_DIR", "").strip()
    return Path(env).expanduser() if env else Path(models_dir) / "Trellis2" / "sdnq_int8_svd32"


def sdnq_ckpts_prontos(sdnq_dir: Path, dits: frozenset[str] = SDNQ_HYBRID_DITS) -> bool:
    """Confere presenca de ``.json``, ``.safetensors`` e ``_quantization_config.json`` para os DiTs."""
    raiz = Path(sdnq_dir)
    if not raiz.is_dir() or not dits:
        return False
    sufixos = (".json", ".safetensors", "_quantization_config.json")
    return all((raiz / f"{base}{suf}").is_file() for base in dits for suf in sufixos)


def instalar_shim_triton_351() -> bool:
    """Restaura idempotentemente ``triton.language.{mul,add,sub}`` a partir de ``triton.language.core``."""
    try:
        tl = _importar_ou_sys("triton.language")
        tlc = sys.modules.get("triton.language.core") or getattr(tl, "core", None) or importlib.import_module("triton.language.core")
    except ImportError as exc:
        sys.stderr.write(f"[trellis2_sdnq] aviso triton indisponivel para shim 3.5.1: {exc}\n")
        return False
    for op in ("mul", "add", "sub"):
        if not hasattr(tl, op) and hasattr(tlc, op):
            setattr(tl, op, getattr(tlc, op))
    return all(hasattr(tl, op) for op in ("mul", "add", "sub"))


def _eh_dtype_float(dt: Any) -> bool:
    if hasattr(dt, "is_floating_point"):
        fp = dt.is_floating_point
        return bool(fp() if callable(fp) else fp)
    return any(t in str(dt).lower() for t in ("float", "bfloat16", "fp16", "fp32", "bf16", "half", "double"))


def _converter_dtype_tensor(tensor: Any, target_dt: Any) -> Any:
    try:
        return tensor.to(dtype=target_dt)
    except TypeError:
        return tensor.to(target_dt)


def _eh_tensor(val: Any, torch_mod: Any) -> bool:
    is_t = getattr(torch_mod, "is_tensor", None)
    return bool(is_t(val)) if callable(is_t) else (hasattr(val, "is_meta") and hasattr(val, "dtype"))


def _desativar_grad(model: Any) -> None:
    if callable(getattr(model, "requires_grad_", None)):
        model.requires_grad_(False)
    if callable(getattr(model, "parameters", None)):
        for p in model.parameters():
            if callable(getattr(p, "requires_grad_", None)):
                p.requires_grad_(False)
            elif hasattr(p, "requires_grad"):
                with contextlib.suppress(AttributeError, TypeError):
                    p.requires_grad = False


def _materializar_rope_e_validar_zero_meta(model: Any, dev: Any, torch_mod: Any, nome: str) -> int:
    mat_cnt = 0
    rp = getattr(model, "rope_phases", None)
    if rp is not None and bool(getattr(rp, "is_meta", False)):
        rope_mod = _importar_ou_sys_opcional("trellis2_gguf.modules.attention.rope")
        rope_cls = getattr(rope_mod, "RotaryPositionEmbedder", None) if rope_mod is not None else None
        if callable(rope_cls) and all(hasattr(model, a) for a in ("model_channels", "num_heads", "resolution")):
            pos_emb = rope_cls(int(model.model_channels) // int(model.num_heads), 3)
            res = int(model.resolution)
            if callable(getattr(torch_mod, "meshgrid", None)) and callable(getattr(torch_mod, "stack", None)):
                grids = torch_mod.meshgrid(*[torch_mod.arange(res, device="cpu") for _ in range(3)], indexing="ij")
                coords = torch_mod.stack(grids, dim=-1).reshape(-1, 3)
            else:
                coords = torch_mod.tensor([[i, j, k] for i in range(res) for j in range(res) for k in range(res)], device="cpu")
            phases = pos_emb(coords).to(dev)
        else:
            dt_rp = getattr(rp, "dtype", getattr(torch_mod, "float32", "float32"))
            phases = torch_mod.zeros(getattr(rp, "shape", (1,)), dtype=dt_rp, device="cpu").to(dev)
        if callable(getattr(model, "register_buffer", None)):
            model.register_buffer("rope_phases", phases)
        else:
            model.rope_phases = phases
        mat_cnt += 1

    for mod in (list(model.modules()) if callable(getattr(model, "modules", None)) else [model]):
        fr = getattr(mod, "freqs", None)
        if fr is not None and _eh_tensor(fr, torch_mod) and bool(getattr(fr, "is_meta", False)):
            numel_fn = getattr(fr, "numel", None)
            def_dim = int(numel_fn()) if callable(numel_fn) else int(getattr(fr, "shape", (8,))[0])
            freq_dim = max(1, int(getattr(mod, "freq_dim", def_dim)))
            rope_freq = getattr(mod, "rope_freq", (1.0, 10000.0))
            fp32_dt = getattr(torch_mod, "float32", "float32")
            if callable(getattr(torch_mod, "arange", None)):
                freqs_cpu = rope_freq[0] / (rope_freq[1] ** (torch_mod.arange(freq_dim, dtype=fp32_dt, device="cpu") / freq_dim))
            else:
                freqs_cpu = torch_mod.tensor([rope_freq[0] / (rope_freq[1] ** (i / freq_dim)) for i in range(freq_dim)], dtype=fp32_dt, device="cpu")
            freqs_dev = freqs_cpu.to(dev)
            if isinstance(getattr(mod, "_buffers", None), dict) and "freqs" in mod._buffers:
                mod._buffers["freqs"] = freqs_dev
            else:
                mod.freqs = freqs_dev
            mat_cnt += 1

    for mod_name, mod in (list(model.named_modules()) if callable(getattr(model, "named_modules", None)) else [("", model)]):
        for attr_name, val in list((vars(mod) if hasattr(mod, "__dict__") else {}).items()):
            if _eh_tensor(val, torch_mod) and bool(getattr(val, "is_meta", False)):
                raise RuntimeError(f"tensor meta residual {mod_name}.{attr_name} em {nome}")
    for fn_n, label in (("named_parameters", "parametro"), ("named_buffers", "buffer")):
        if callable(getattr(model, fn_n, None)):
            for t_name, t_val in getattr(model, fn_n)():
                if bool(getattr(t_val, "is_meta", False)):
                    raise RuntimeError(f"{label} meta residual {t_name} em {nome}")
    return mat_cnt


def _construir_modelo_meta(model_cls: Any, merged_args: dict[str, Any], torch_mod: Any, post_meta_fn: Any = None) -> Any:
    orig_iw = getattr(model_cls, "initialize_weights", None)
    if callable(orig_iw):
        model_cls.initialize_weights = lambda _self: None
    init = getattr(getattr(torch_mod, "nn", None), "init", None)
    init_names = ("normal_", "kaiming_uniform_", "uniform_", "zeros_", "ones_", "kaiming_normal_", "xavier_uniform_", "xavier_normal_", "constant_")
    orig_inits = {n: getattr(init, n) for n in init_names if init is not None and hasattr(init, n)}
    for n in orig_inits:
        setattr(init, n, lambda tensor, *_a, **_kw: tensor)
    try:
        sig = inspect.signature(model_cls.__init__)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        final_args = {k: v for k, v in merged_args.items() if has_varkw or k in sig.parameters}
        dev_fn = getattr(torch_mod, "device", None)
        dev_ctx = dev_fn("meta") if callable(dev_fn) else contextlib.nullcontext()
        if not hasattr(dev_ctx, "__enter__"):
            dev_ctx = contextlib.nullcontext()
        with dev_ctx:
            modelo = model_cls(**final_args)
            return post_meta_fn(modelo) if post_meta_fn is not None else modelo
    finally:
        if init is not None:
            for n, fn in orig_inits.items():
                setattr(init, n, fn)
        if callable(orig_iw):
            model_cls.initialize_weights = orig_iw


def _atribuir_state_dict(model: Any, sd: dict[str, Any], torch_mod: Any) -> None:
    expected_dts: dict[str, Any] = {}
    for fn_n in ("named_parameters", "named_buffers"):
        if callable(getattr(model, fn_n, None)):
            for k, t_val in getattr(model, fn_n)():
                expected_dts[k] = t_val.dtype
    for k, dt in expected_dts.items():
        if k in sd and sd[k].dtype != dt and _eh_dtype_float(dt) and _eh_dtype_float(sd[k].dtype):
            sd[k] = _converter_dtype_tensor(sd[k], dt)
    try:
        model.load_state_dict(sd, strict=False, assign=True)
    except TypeError:
        model.load_state_dict(sd)


def _carregar_ckpt_sdnq(basename: str, sdnq_dir: Path, dev: Any, torch_mod: Any, m_mod: Any) -> Any:
    st_mod = _importar_ou_sys("safetensors.torch")
    sdnq_pkg, sdnq_layers, sdnq_loader = _importar_ou_sys("sdnq"), _importar_ou_sys("sdnq.layers"), _importar_ou_sys("sdnq.loader")
    sdnq_utils = _importar_ou_sys("trellis2_gguf.utils.sdnq_utils")

    model_cfg = json.loads((sdnq_dir / f"{basename}.json").read_text(encoding="utf-8"))
    qcfg = sdnq_pkg.SDNQConfig.from_dict(json.loads((sdnq_dir / f"{basename}_quantization_config.json").read_text(encoding="utf-8")))
    sdnq_utils.apply_sparse_linear_patch("trellis2_gguf")
    sdnq_utils.alias_trellis_package("trellis2_gguf")
    bf16_dt = getattr(torch_mod, "bfloat16", "bfloat16")
    model = _construir_modelo_meta(
        getattr(m_mod, model_cfg["name"]),
        dict(model_cfg.get("args") or {}),
        torch_mod,
        post_meta_fn=lambda m: sdnq_pkg.sdnq_post_load_quant(
            m, torch_dtype=bf16_dt, pre_quantized=True, **sdnq_loader.get_quant_args_from_config(qcfg)
        ),
    )
    sd = st_mod.load_file(str(sdnq_dir / f"{basename}.safetensors"), device=str(dev))
    _atribuir_state_dict(model, sd, torch_mod)
    del sd
    _materializar_rope_e_validar_zero_meta(model, dev, torch_mod, basename)
    model.quantization_config = qcfg
    model = sdnq_loader.post_process_model(model)
    fp32_dt = getattr(torch_mod, "float32", "float32")
    for mod_name, mod in list(model.named_modules()):
        if isinstance(mod, sdnq_layers.SDNQLinear) and not mod_name.startswith("blocks."):
            mod.dequantize()
            _converter_dtype_tensor(mod, fp32_dt)
            _desativar_grad(mod)
    sdnq_utils.wrap_sparse_linear_sdnq_layers(model, "trellis2_gguf")
    if callable(getattr(model, "eval", None)):
        model.eval()
    _desativar_grad(model)
    return model


def _resolver_model_manager(m_mod: Any, models_dir: Path) -> Any:
    if "folder_paths" not in sys.modules:
        sys.modules["folder_paths"] = types.SimpleNamespace(models_dir=str(models_dir))
    mm = sys.modules.get("trellis2_model_manager") or sys.modules.get("trellis2_gguf.trellis2_model_manager")
    if mm is not None:
        return mm
    m_file = getattr(m_mod, "__file__", None)
    mm_path = Path(m_file).resolve().parents[2] / "model_manager.py" if m_file else None
    if mm_path is None or not mm_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("trellis2_model_manager", str(mm_path))
    if spec is None or spec.loader is None:
        return None
    mm_mod = importlib.util.module_from_spec(spec)
    sys.modules["trellis2_model_manager"] = mm_mod
    spec.loader.exec_module(mm_mod)
    return mm_mod


def instalar_single_load_fixed(
    torch_mod: Any, models_dir: Path, *, sdnq_hybrid: bool = False, sdnq_dir: Path | None = None
) -> dict[str, Any]:
    """Envolve idempotentemente ``trellis2_gguf.models.from_pretrained`` (single-load + SDNQ hibrido)."""
    m_mod = _importar_ou_sys("trellis2_gguf.models")
    eff_models_dir = Path(models_dir)
    eff_sdnq_dir = Path(sdnq_dir).expanduser() if sdnq_dir is not None else resolver_sdnq_dir(eff_models_dir)
    ckpts_ok = bool(sdnq_hybrid and sdnq_ckpts_prontos(eff_sdnq_dir))
    stats: dict[str, Any] = {
        "ativo": True, "sdnq_hybrid_solicitado": bool(sdnq_hybrid), "sdnq_hybrid_ativo": ckpts_ok,
        "sdnq_fallback": bool(sdnq_hybrid and not ckpts_ok), "sdnq_dir": str(eff_sdnq_dir),
        "modelos_single_load": [], "modelos_sdnq": [],
    }
    if sdnq_hybrid and not ckpts_ok:
        sys.stderr.write(f"[trellis2_sdnq] aviso checkpoints SDNQ ausentes em {eff_sdnq_dir}; fallback para BF16\n")
    elif ckpts_ok:
        os.environ["SDNQ_USE_TORCH_COMPILE"] = "0"
        instalar_shim_triton_351()

    cur_fp = getattr(m_mod, "from_pretrained", None)
    if getattr(cur_fp, "_forge3d_single_load_wrapped", False):
        cur_fp._forge3d_cfg_box.update({
            "torch_mod": torch_mod, "models_dir": eff_models_dir,
            "sdnq_hybrid": bool(sdnq_hybrid), "sdnq_dir": eff_sdnq_dir, "stats": stats,
        })
        return stats

    orig_fp = cur_fp
    m_mod._forge3d_orig_from_pretrained = orig_fp
    cfg_box = {
        "torch_mod": torch_mod, "models_dir": eff_models_dir,
        "sdnq_hybrid": bool(sdnq_hybrid), "sdnq_dir": eff_sdnq_dir, "stats": stats,
    }

    def _call_orig(*a: Any, **kw: Any) -> Any:
        tm = cfg_box["torch_mod"]
        get_rng, set_rng = getattr(tm, "get_rng_state", None), getattr(tm, "set_rng_state", None)
        rng = get_rng() if callable(get_rng) else None
        if rng is not None and callable(getattr(rng, "clone", None)):
            rng = rng.clone()
        try:
            out = orig_fp(*a, **kw)
            _desativar_grad(out)
            return out
        finally:
            if rng is not None and callable(set_rng):
                set_rng(rng)

    def _patched_fp(path: str, *args: Any, **kwargs: Any) -> Any:
        tm, st_cur, s_dir, m_dir = cfg_box["torch_mod"], cfg_box["stats"], cfg_box["sdnq_dir"], cfg_box["models_dir"]
        enable_gguf = bool(args[0]) if len(args) >= 1 else bool(kwargs.get("enable_gguf", False))
        gguf_quant = str(args[1]) if len(args) >= 2 else str(kwargs.get("gguf_quant", "Q8_0"))
        enable_sdnq = bool(args[2]) if len(args) >= 3 else bool(kwargs.get("enable_sdnq", False))
        base = os.path.basename(str(path))
        cuda_mod = getattr(tm, "cuda", None)
        cuda_ok = bool(callable(getattr(cuda_mod, "is_available", None)) and cuda_mod.is_available())
        dev = kwargs.get("device", "cuda:0" if cuda_ok else "cpu")

        if cfg_box["sdnq_hybrid"] and base in SDNQ_HYBRID_DITS and not enable_gguf:
            if sdnq_ckpts_prontos(s_dir):
                os.environ["SDNQ_USE_TORCH_COMPILE"] = "0"
                instalar_shim_triton_351()
                try:
                    mod_sdnq = _carregar_ckpt_sdnq(base, s_dir, dev, tm, m_mod)
                    st_cur["modelos_sdnq"].append(base)
                    st_cur["sdnq_hybrid_ativo"] = True
                    return mod_sdnq
                except ImportError as exc:
                    st_cur["sdnq_fallback"], st_cur["sdnq_hybrid_ativo"] = True, False
                    sys.stderr.write(f"[trellis2_sdnq] aviso pacote sdnq ausente ({exc}); fallback BF16\n")
            else:
                st_cur["sdnq_fallback"], st_cur["sdnq_hybrid_ativo"] = True, False
                sys.stderr.write(f"[trellis2_sdnq] aviso SDNQ ausente para {base} em {s_dir}; fallback BF16\n")

        if enable_gguf or enable_sdnq:
            return _call_orig(path, *args, **kwargs)

        kw_clean = dict(kwargs)
        precision, is_pixal3d = kw_clean.pop("precision", None), bool(kw_clean.pop("isPixal3D", False))
        for k_skip in ("device", "enable_gguf", "gguf_quant", "enable_sdnq"):
            kw_clean.pop(k_skip, None)

        model_file, config_file = f"{path}.safetensors", f"{path}.json"
        if not (os.path.exists(model_file) and os.path.exists(config_file)):
            mm = _resolver_model_manager(m_mod, m_dir)
            if mm is None or not callable(getattr(mm, "resolve_local_path", None)):
                return _call_orig(path, *args, **kwargs)
            mm.CURRENT_MODELNAME = "Pixal3D-GGUF" if is_pixal3d else "Trellis2"
            try:
                try:
                    res_mm = mm.resolve_local_path(base, enable_gguf=False, gguf_quant=gguf_quant, precision=precision)
                except TypeError:
                    res_mm = mm.resolve_local_path(path)
            except FileNotFoundError:
                return _call_orig(path, *args, **kwargs)
            if isinstance(res_mm, tuple):
                config_file, model_file, is_gguf = res_mm
            else:
                r_s = str(res_mm)
                config_file, model_file, is_gguf = f"{r_s}.json", f"{r_s}.safetensors", r_s.endswith(".gguf")
            if is_gguf or not (os.path.exists(model_file) and os.path.exists(config_file)):
                return _call_orig(path, *args, **kwargs)

        st_mod = _importar_ou_sys_opcional("safetensors.torch")
        if st_mod is None or not callable(getattr(st_mod, "load_file", None)):
            return _call_orig(path, *args, **kwargs)

        config = json.loads(Path(config_file).read_text(encoding="utf-8"))
        model = _construir_modelo_meta(getattr(m_mod, config["name"]), {**(config.get("args") or {}), **kw_clean}, tm)
        sd = st_mod.load_file(str(model_file), device=str(dev))
        _atribuir_state_dict(model, sd, tm)
        del sd
        _materializar_rope_e_validar_zero_meta(model, dev, tm, base)
        if callable(getattr(model, "eval", None)):
            model.eval()
        _desativar_grad(model)
        st_cur["modelos_single_load"].append(base)
        return model

    _patched_fp._forge3d_single_load_wrapped = True  # type: ignore[attr-defined]
    _patched_fp._forge3d_cfg_box = cfg_box  # type: ignore[attr-defined]
    m_mod.from_pretrained = _patched_fp
    return stats
