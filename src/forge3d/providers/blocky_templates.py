"""Blocky templates."""

from __future__ import annotations



# ---------------------------------------------------------------- templates


def _template_humanoide(cores: dict) -> list[dict]:
    """Androide humanoide em peças: 26 caixas, uma por segmento visível."""

    def caixa(nome, osso, x0, y0, z0, x1, y1, z1, cor, padrao) -> dict:
        return {
            "nome": nome,
            "osso": osso,
            "min": [min(x0, x1), min(y0, y1), min(z0, z1)],
            "max": [max(x0, x1), max(y0, y1), max(z0, z1)],
            "cor": cor,
            "padrao": padrao,
        }

    pecas = [
        caixa("pelve", "Hips", -0.11, -0.075, 0.44, 0.11, 0.075, 0.50, cores["junta"], "junta"),
        caixa(
            "abdomen", "Spine", -0.095, -0.07, 0.50, 0.095, 0.07, 0.555,
            cores["chassi_escuro"], "junta",
        ),
        caixa("peito", "Chest", -0.135, -0.085, 0.555, 0.135, 0.085, 0.78, cores["chassi"], "chapa"),
        caixa(
            "nucleo", "Chest", -0.035, 0.085, 0.63, 0.035, 0.098, 0.71,
            cores["accent"], "accent",
        ),
        caixa("pescoco", "Neck", -0.045, -0.05, 0.78, 0.045, 0.05, 0.845, cores["junta"], "junta"),
        caixa("cabeca", "Head", -0.085, -0.085, 0.815, 0.085, 0.085, 1.00, cores["chassi"], "chapa"),
        caixa("visor", "Head", -0.065, 0.085, 0.90, 0.065, 0.096, 0.935, cores["visor"], "visor"),
    ]

    for lado, sinal in (("L", -1.0), ("R", 1.0)):
        pecas += [
            caixa(
                f"ombro_{lado}", f"Shoulder.{lado}", 0.135 * sinal, -0.085, 0.72,
                0.205 * sinal, 0.085, 0.80, cores["chassi_escuro"], "chapa",
            ),
            caixa(
                f"braco_{lado}", f"UpperArm.{lado}", 0.148 * sinal, -0.06, 0.555,
                0.192 * sinal, 0.06, 0.735, cores["chassi"], "chapa",
            ),
            caixa(
                f"cotovelo_{lado}", f"UpperArm.{lado}", 0.150 * sinal, -0.062, 0.525,
                0.192 * sinal, 0.062, 0.56, cores["junta"], "junta",
            ),
            caixa(
                f"antebraco_{lado}", f"LowerArm.{lado}", 0.148 * sinal, -0.065, 0.395,
                0.196 * sinal, 0.065, 0.530, cores["chassi"], "chapa",
            ),
            caixa(
                f"mao_{lado}", f"Hand.{lado}", 0.148 * sinal, -0.068, 0.335,
                0.196 * sinal, 0.068, 0.40, cores["chassi_escuro"], "junta",
            ),
            caixa(
                # menor que a pelve e sobreposta a ela: sem canto exato e sem fenda ao girar
                f"coxa_{lado}", f"UpperLeg.{lado}", 0.018 * sinal, -0.072, 0.210,
                0.105 * sinal, 0.072, 0.455, cores["chassi"], "chapa",
            ),
            caixa(
                f"joelho_{lado}", f"UpperLeg.{lado}", 0.025 * sinal, -0.078, 0.195,
                0.108 * sinal, 0.078, 0.235, cores["junta"], "junta",
            ),
            caixa(
                f"canela_{lado}", f"LowerLeg.{lado}", 0.025 * sinal, -0.08, 0.045,
                0.105 * sinal, 0.08, 0.215, cores["chassi_escuro"], "chapa",
            ),
            caixa(
                f"pe_{lado}", f"Foot.{lado}", 0.018 * sinal, -0.02, 0.0,
                0.112 * sinal, 0.145, 0.065, cores["chassi_escuro"], "chapa",
            ),
        ]
    return pecas


def _template_arma(cores: dict) -> list[dict]:
    return [
        {
            "nome": "cabo",
            "osso": None,
            "min": [-0.022, -0.022, 0.00],
            "max": [0.022, 0.022, 0.20],
            "cor": cores["cabo"],
            "padrao": "junta",
        },
        {
            "nome": "guarda",
            "osso": None,
            "min": [-0.110, -0.035, 0.20],
            "max": [0.110, 0.035, 0.24],
            "cor": cores["guarda"],
            "padrao": "chapa",
        },
        {
            "nome": "lamina",
            "osso": None,
            "min": [-0.045, -0.014, 0.24],
            "max": [0.045, 0.014, 1.00],
            "cor": cores["aco"],
            "padrao": "chapa",
        },
    ]


def _template_capa(cores: dict) -> list[dict]:
    """Capa longa atras do corpo. Peca estatica: no Godot e filha do osso Chest."""

    def caixa(nome, osso, x0, y0, z0, x1, y1, z1, cor, padrao) -> dict:
        return {
            "nome": nome,
            "osso": osso,
            "min": [min(x0, x1), min(y0, y1), min(z0, z1)],
            "max": [max(x0, x1), max(y0, y1), max(z0, z1)],
            "cor": cor,
            "padrao": padrao,
        }

    return [
        caixa(
            "gola", "Chest", -0.13, -0.16, 0.76, 0.13, -0.075, 0.82,
            cores["chassi_escuro"], "chapa",
        ),
        caixa(
            "capa_superior", "Chest", -0.17, -0.18, 0.60, 0.17, -0.075, 0.78,
            cores["chassi"], "chapa",
        ),
        caixa(
            "capa_meio", "Spine1", -0.20, -0.19, 0.40, 0.20, -0.075, 0.62,
            cores["chassi"], "chapa",
        ),
        caixa(
            "capa_inferior", "Spine", -0.23, -0.20, 0.18, 0.23, -0.075, 0.42,
            cores["chassi_escuro"], "chapa",
        ),
        caixa(
            "capa_ponta", "Hips", -0.20, -0.19, 0.02, 0.20, -0.075, 0.20,
            cores["accent"], "accent",
        ),
    ]


def _template_frasco(cores: dict) -> list[dict]:
    return [
        {
            "nome": "corpo",
            "osso": None,
            "min": [-0.30, -0.30, 0.00],
            "max": [0.30, 0.30, 0.62],
            "cor": cores["corpo"],
            "padrao": "chapa",
        },
        {
            "nome": "rotulo",
            "osso": None,
            "min": [-0.24, -0.32, 0.22],
            "max": [0.24, 0.32, 0.40],
            "cor": cores["rotulo"],
            "padrao": "accent",
        },
        {
            "nome": "gargalo",
            "osso": None,
            "min": [-0.12, -0.12, 0.62],
            "max": [0.12, 0.12, 0.78],
            "cor": cores["tampa"],
            "padrao": "junta",
        },
        {
            "nome": "tampa",
            "osso": None,
            "min": [-0.15, -0.15, 0.78],
            "max": [0.15, 0.15, 1.00],
            "cor": cores["chassi"] if "chassi" in cores else cores["tampa"],
            "padrao": "chapa",
        },
    ]


def _template_bloco(cores: dict) -> list[dict]:
    return [
        {
            "nome": "piso",
            "osso": None,
            "min": [-0.50, -0.50, 0.00],
            "max": [0.50, 0.50, 0.10],
            "cor": cores["junta"],
            "padrao": "junta",
        },
        {
            "nome": "bloco",
            "osso": None,
            "min": [-0.35, -0.35, 0.10],
            "max": [0.35, 0.35, 1.00],
            "cor": cores["chassi"],
            "padrao": "chapa",
        },
    ]
