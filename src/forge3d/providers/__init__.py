"""Registro de providers + allowlist de licenca (D18, I7).

Modelo fora da allowlist nao e instanciado, mesmo que esteja instalado. Licenca e gate de arquitetura,
nao aviso de rodape.
"""

from __future__ import annotations

from typing import Any

from .base import Provider, RawAsset

__all__ = ["LICENCAS", "Provider", "RawAsset", "licenca_de", "obter", "registrados"]

#: allowlist comercial. ``uso_comercial=False`` => provider bloqueado no publish.
LICENCAS: dict[str, dict] = {
    "procedural": {
        "modelo": "procedural (sem modelo de terceiro)",
        "uso_comercial": True,
        "notice": "Asset gerado proceduralmente por Forge3D; nenhum modelo generativo participou.",
    },
    "triposr": {
        "modelo": "TripoSR",
        "uso_comercial": True,
        "notice": "TripoSR (MIT). Ver docs/riscos-e-licencas.md.",
    },
    "mpfb2": {
        "modelo": "MPFB2 / MakeHuman Base Mesh",
        "uso_comercial": True,
        "notice": "Malha base e targets MPFB2 sob licenca CC0 1.0 Public Domain.",
    },
    "sf3d": {
        "modelo": "Stable Fast 3D",
        "uso_comercial": True,
        "notice": (
            "Stable Fast 3D sob Stability AI Community License: exige registro em "
            "stability.ai/community-license, arquivo NOTICE e atribuicao 'Powered by Stability AI'; "
            "a licenca termina acima de US$ 1M de receita anual."
        ),
    },
    "sd15": {
        "modelo": "Stable Diffusion 1.5",
        "uso_comercial": True,
        "notice": (
            "Stable Diffusion 1.5 sob CreativeML OpenRAIL-M: uso comercial permitido com as "
            "restricoes de uso da licenca; ver docs/riscos-e-licencas.md."
        ),
    },
    "sd15_openpose": {
        "modelo": "ControlNet OpenPose (SD 1.5)",
        "uso_comercial": True,
        "notice": (
            "ControlNet v1.1 OpenPose (SD 1.5) sob CreativeML OpenRAIL-M: uso comercial permitido "
            "com as restricoes de uso da licenca; ver docs/riscos-e-licencas.md."
        ),
    },
    "trellis": {
        "modelo": "Microsoft TRELLIS.2-4B (MIT local)",
        "uso_comercial": True,
        "notice": (
            "Malha 3D gerada localmente via Microsoft TRELLIS.2-4B (MIT) em subprocesso "
            "isolado (uso comercial permitido)."
        ),
    },
    "z_image_turbo": {
        "modelo": "Z-Image-Turbo (Apache-2.0 via sd.cpp)",
        "uso_comercial": True,
        "notice": (
            "Z-Image-Turbo (Apache-2.0) executado localmente via stable-diffusion.cpp (MIT) "
            "em subprocesso isolado (uso comercial permitido)."
        ),
    },
    "mediapipe_pose": {
        "modelo": "MediaPipe Pose Landmarker (Apache-2.0)",
        "uso_comercial": True,
        "notice": "MediaPipe Pose Landmarker (Apache-2.0) local inference.",
    },
}

#: rotas conhecidas e o provider que as atende nesta fase
_FABRICAS: dict[str, Any] = {}


def registrar(rota: str, fabrica) -> None:
    _FABRICAS[rota] = fabrica


def registrados() -> dict[str, object]:
    return {k: v["motivo"] for k, v in prontidao().items()}


def prontidao() -> dict[str, dict]:
    return {
        rota: _estado(rota)
        for rota in (
            "blocky",
            "import",
            "mesh",
            "i23d",
            "template",
            "procedural",
            "extrude_2d",
            "modular",
            "concept",
        )
    }


def _estado(rota: str) -> dict:
    fabrica = _FABRICAS.get(rota)
    if fabrica is None:
        return {"pronto": False, "motivo": "nao implementado"}
    try:
        ok, detalhe = fabrica().preflight()
        return {"pronto": bool(ok), "motivo": detalhe or ("pronto" if ok else "indisponivel")}
    except Exception as exc:  # noqa: BLE001 - doctor nunca derruba
        return {"pronto": False, "motivo": f"indisponivel: {exc}"}


def obter(rota: str) -> Provider:
    from ..errors import erro_provider

    fabrica = _FABRICAS.get(rota)
    if fabrica is None:
        fases = {"mesh": "P3", "modular": "P4"}
        raise erro_provider(
            f"rota '{rota}' ainda nao implementada"
            + (f" (prevista para {fases[rota]})" if rota in fases else ""),
            rota=rota,
        )
    return fabrica()


def licenca_de(chave: str) -> dict:
    from ..errors import erro_licenca

    if chave not in LICENCAS:
        raise erro_licenca(
            f"modelo '{chave}' fora da allowlist comercial (D18). "
            f"Permitidos: {', '.join(sorted(LICENCAS))}",
            modelo=chave,
        )
    return dict(LICENCAS[chave])


# registro das rotas implementadas (import tardio evita ciclo)
def _carregar() -> None:
    from .blocky import BlockyProvider
    from .concept import ConceptProvider
    from .importer import ImportProvider
    from .mesh import (
        Extrude2DProvider,
        I23DProvider,
        MeshProvider,
        ProceduralProvider,
        TemplateProvider,
    )
    from .modular import ModularProvider

    registrar("blocky", BlockyProvider)
    registrar("import", ImportProvider)
    registrar("mesh", MeshProvider)
    registrar("i23d", I23DProvider)
    registrar("template", TemplateProvider)
    registrar("procedural", ProceduralProvider)
    registrar("extrude_2d", Extrude2DProvider)
    registrar("modular", ModularProvider)
    # estagio interno do mesh; nao e rota valida de spec, mas aparece no doctor
    registrar("concept", ConceptProvider)


_carregar()
