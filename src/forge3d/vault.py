"""Catalogo local curado de ativos 3D e texturas PBR CC0 com busca semantica — stdlib pura (D26).

Armazena metadados, hashes SHA256, licencas verificadas (I7/D18) e vetores de embedding
(``gemini-embedding-2-preview``) em SQLite sob ``paths.raiz_estado() / "vault"`` (D24, I12).
Quando a chave de API ou embeddings nao estao disponiveis, opera em fallback deterministico
offline via pontuacao lexical BM25 com expansao de sinonimos PT/EN.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .errors import ForgeError, erro_input_tampered, erro_recurso
from .vault_fixtures import (  # noqa: F401
    _anexar_casca_revolucao_uv_zona,
    _empacotar_glb_primitiva_unica,
    construir_fern_cards_glb,
    construir_obelisk_aa_manifold_glb,
    construir_runeblade_kitbash_glb,
    garantir_fixture_kitbash_showcase,
)
from .vault_licencas import (  # noqa: F401
    _MAPA_LICENCAS_CANONICAS,
    _RE_MNT_WINDOWS,
    _RE_TOKEN_NC,
    _SINONIMOS_KITBASH,
    _pontuar_bm25,
    LICENCAS_PERMITIDAS,
    ORIGENS_PERMITIDAS,
    PADROES_LICENCA_BLOQUEADOS,
    _agora_iso,
    _expandir_tokens_consulta,
    _tokenizar,
    _validar_caminho_ext4,
    dir_vault,
    normalizar_vetor_l2,
    sha256_arquivo,
    similaridade_cosseno,
    validar_licenca_cc0,
)

__all__ = [
    "LICENCAS_PERMITIDAS",
    "ORIGENS_PERMITIDAS",
    "PADROES_LICENCA_BLOQUEADOS",
    "VaultCC0",
    "dir_vault",
    "normalizar_vetor_l2",
    "sha256_arquivo",
    "similaridade_cosseno",
    "validar_licenca_cc0",
]


class VaultCC0:
    """Catalogo local SQLite de malhas 3D e texturas PBR sob licenca comercial limpa (CC0/MIT)."""

    def __init__(self, vault_dir: Path | str | None = None) -> None:
        self.vault_dir = dir_vault(vault_dir)
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.vault_dir / "vault.sqlite"
        self._inicializar_db()

    def _conectar(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=30000")
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        return con

    def _inicializar_db(self) -> None:
        con = self._conectar()
        try:
            with con:
                con.execute(
                    """
                    CREATE TABLE IF NOT EXISTS assets (
                        asset_id TEXT PRIMARY KEY,
                        nome TEXT NOT NULL,
                        tipo TEXT NOT NULL,
                        categoria TEXT NOT NULL,
                        caminho TEXT NOT NULL,
                        sha256 TEXT NOT NULL,
                        bytes INTEGER NOT NULL,
                        licenca TEXT NOT NULL,
                        origem TEXT NOT NULL,
                        modelo TEXT NOT NULL DEFAULT '',
                        tags_json TEXT NOT NULL DEFAULT '[]',
                        descricao TEXT NOT NULL DEFAULT '',
                        metadados_json TEXT NOT NULL DEFAULT '{}',
                        criado_em TEXT NOT NULL
                    )
                    """
                )
                con.execute(
                    """
                    CREATE TABLE IF NOT EXISTS embeddings (
                        asset_id TEXT PRIMARY KEY,
                        modelo TEXT NOT NULL,
                        dimensao INTEGER NOT NULL,
                        vetor_json TEXT NOT NULL,
                        atualizado_em TEXT NOT NULL,
                        FOREIGN KEY(asset_id) REFERENCES assets(asset_id) ON DELETE CASCADE
                    )
                    """
                )
        finally:
            con.close()

    @staticmethod
    def _row_para_dict(row: sqlite3.Row) -> dict[str, Any]:
        tags = json.loads(row["tags_json"] or "[]")
        metadados = json.loads(row["metadados_json"] or "{}")
        return {
            "asset_id": row["asset_id"],
            "nome": row["nome"],
            "tipo": row["tipo"],
            "categoria": row["categoria"],
            "caminho": row["caminho"],
            "sha256": row["sha256"],
            "bytes": int(row["bytes"]),
            "licenca": row["licenca"],
            "origem": row["origem"],
            "modelo": row["modelo"],
            "tags": tags if isinstance(tags, list) else [],
            "descricao": row["descricao"],
            "metadados": metadados if isinstance(metadados, dict) else {},
            "criado_em": row["criado_em"],
            "uso_comercial": True,
        }

    def registrar_ativo(
        self,
        *,
        asset_id: str,
        caminho: Path | str,
        tipo: str = "mesh",
        categoria: str = "prop",
        licenca: str = "CC0-1.0",
        origem: str = "local_cc0",
        nome: str = "",
        descricao: str = "",
        tags: list[str] | tuple[str, ...] | None = None,
        modelo: str = "",
        metadados: dict[str, Any] | None = None,
        embedding: list[float] | None = None,
        modelo_embedding: str = "gemini-embedding-2-preview",
    ) -> dict[str, Any]:
        """Registra ou atualiza um ativo CC0/MIT no Vault apos validar licenca e SHA256."""
        id_limpo = (asset_id or "").strip()
        if not id_limpo:
            raise ValueError("asset_id nao pode ser vazio")

        info_lic = validar_licenca_cc0(licenca, origem=origem, modelo=modelo)
        arq = _validar_caminho_ext4(Path(caminho), contexto=f"ativo '{id_limpo}'")
        if not arq.is_file():
            raise erro_recurso(f"arquivo do ativo ausente em disco: {arq}", asset_id=id_limpo, caminho=str(arq))

        digest = sha256_arquivo(arq)
        tamanho = int(arq.stat().st_size)
        nome_final = (nome or arq.stem).strip() or id_limpo
        tipo_final = (tipo or "mesh").strip().lower()
        cat_final = (categoria or "prop").strip().lower()
        lista_tags = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
        meta_dict = dict(metadados) if isinstance(metadados, dict) else {}
        criado_em = _agora_iso()

        con = self._conectar()
        try:
            with con:
                con.execute(
                    """
                    INSERT INTO assets (
                        asset_id, nome, tipo, categoria, caminho, sha256, bytes,
                        licenca, origem, modelo, tags_json, descricao, metadados_json, criado_em
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(asset_id) DO UPDATE SET
                        nome=excluded.nome,
                        tipo=excluded.tipo,
                        categoria=excluded.categoria,
                        caminho=excluded.caminho,
                        sha256=excluded.sha256,
                        bytes=excluded.bytes,
                        licenca=excluded.licenca,
                        origem=excluded.origem,
                        modelo=excluded.modelo,
                        tags_json=excluded.tags_json,
                        descricao=excluded.descricao,
                        metadados_json=excluded.metadados_json,
                        criado_em=excluded.criado_em
                    """,
                    (
                        id_limpo,
                        nome_final,
                        tipo_final,
                        cat_final,
                        str(arq),
                        digest,
                        tamanho,
                        info_lic["licenca"],
                        info_lic["origem"],
                        info_lic["modelo"],
                        json.dumps(lista_tags, ensure_ascii=False),
                        (descricao or "").strip(),
                        json.dumps(meta_dict, ensure_ascii=False),
                        criado_em,
                    ),
                )
        finally:
            con.close()

        if embedding is not None:
            self.registrar_embedding(id_limpo, embedding, modelo=modelo_embedding)

        ativo = self.obter_ativo(id_limpo)
        assert ativo is not None
        return ativo

    def obter_ativo(self, asset_id: str) -> dict[str, Any] | None:
        con = self._conectar()
        try:
            row = con.execute("SELECT * FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
            return self._row_para_dict(row) if row is not None else None
        finally:
            con.close()

    def listar_ativos(
        self,
        *,
        tipo: str | None = None,
        categoria: str | None = None,
        origem: str | None = None,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if tipo:
            clauses.append("tipo = ?")
            params.append(tipo.strip().lower())
        if categoria:
            clauses.append("categoria = ?")
            params.append(categoria.strip().lower())
        if origem:
            clauses.append("origem = ?")
            params.append(origem.strip().lower())

        sql = "SELECT * FROM assets"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY asset_id ASC"

        con = self._conectar()
        try:
            rows = con.execute(sql, params).fetchall()
            ativos = [self._row_para_dict(r) for r in rows]
        finally:
            con.close()

        if tag:
            tag_norm = tag.strip().lower()
            ativos = [a for a in ativos if tag_norm in a.get("tags", [])]
        return ativos

    def registrar_embedding(
        self,
        asset_id: str,
        vetor: list[float] | tuple[float, ...],
        *,
        modelo: str = "gemini-embedding-2-preview",
    ) -> dict[str, Any]:
        """Armazena vetor de embedding L2-normalizado para ``asset_id``."""
        if self.obter_ativo(asset_id) is None:
            raise erro_recurso(f"ativo '{asset_id}' nao encontrado no Vault para anexar embedding", asset_id=asset_id)
        vetor_norm = normalizar_vetor_l2(vetor)
        agora = _agora_iso()
        con = self._conectar()
        try:
            with con:
                con.execute(
                    """
                    INSERT INTO embeddings (asset_id, modelo, dimensao, vetor_json, atualizado_em)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(asset_id) DO UPDATE SET
                        modelo=excluded.modelo,
                        dimensao=excluded.dimensao,
                        vetor_json=excluded.vetor_json,
                        atualizado_em=excluded.atualizado_em
                    """,
                    (
                        asset_id,
                        (modelo or "gemini-embedding-2-preview").strip(),
                        len(vetor_norm),
                        json.dumps(vetor_norm),
                        agora,
                    ),
                )
        finally:
            con.close()
        return {
            "asset_id": asset_id,
            "modelo": (modelo or "gemini-embedding-2-preview").strip(),
            "dimensao": len(vetor_norm),
            "vetor": vetor_norm,
            "atualizado_em": agora,
        }

    def obter_embedding(self, asset_id: str) -> dict[str, Any] | None:
        con = self._conectar()
        try:
            row = con.execute("SELECT * FROM embeddings WHERE asset_id = ?", (asset_id,)).fetchone()
            if row is None:
                return None
            return {
                "asset_id": row["asset_id"],
                "modelo": row["modelo"],
                "dimensao": int(row["dimensao"]),
                "vetor": [float(x) for x in json.loads(row["vetor_json"])],
                "atualizado_em": row["atualizado_em"],
            }
        finally:
            con.close()

    def validar_integridade(
        self,
        asset_id: str | None = None,
        *,
        levantar: bool = False,
    ) -> dict[str, Any]:
        """Verifica SHA256 em disco e conformidade de licenca para um ou todos os ativos."""
        if asset_id is not None:
            alvo = self.obter_ativo(asset_id)
            if alvo is None:
                raise erro_recurso(f"ativo '{asset_id}' nao registrado no Vault", asset_id=asset_id)
            ativos = [alvo]
        else:
            ativos = self.listar_ativos()

        validos: list[str] = []
        ausentes: list[dict[str, str]] = []
        corrompidos: list[dict[str, str]] = []

        for ativo in ativos:
            aid = ativo["asset_id"]
            validar_licenca_cc0(ativo["licenca"], origem=ativo["origem"], modelo=ativo.get("modelo", ""))
            caminho = Path(ativo["caminho"])
            if not caminho.is_file():
                ausentes.append({"asset_id": aid, "caminho": str(caminho)})
                continue
            hash_atual = sha256_arquivo(caminho)
            if hash_atual != ativo["sha256"]:
                corrompidos.append(
                    {
                        "asset_id": aid,
                        "caminho": str(caminho),
                        "esperado": ativo["sha256"],
                        "atual": hash_atual,
                    }
                )
                continue
            validos.append(aid)

        ok = len(ausentes) == 0 and len(corrompidos) == 0
        if not ok and levantar:
            detalhe_msg = []
            if ausentes:
                detalhe_msg.append(f"ausentes={[a['asset_id'] for a in ausentes]}")
            if corrompidos:
                detalhe_msg.append(f"corrompidos={[c['asset_id'] for c in corrompidos]}")
            raise erro_input_tampered(
                f"falha de integridade SHA256 no Vault CC0: {'; '.join(detalhe_msg)}",
                ausentes=ausentes,
                corrompidos=corrompidos,
            )

        return {
            "ok": ok,
            "total": len(ativos),
            "validos": len(validos),
            "ativos_validos": validos,
            "ausentes": ausentes,
            "corrompidos": corrompidos,
        }

    _pontuar_bm25 = staticmethod(_pontuar_bm25)

    def buscar_semantico(
        self,
        query: str,
        *,
        top_k: int = 5,
        query_embedding: list[float] | None = None,
        tipo: str | None = None,
        categoria: str | None = None,
        usar_gemini_online: bool = False,
    ) -> list[dict[str, Any]]:
        """Busca ativos por similaridade de cosseno (Gemini Embedding-2) com fallback BM25 offline."""
        candidatos = self.listar_ativos(tipo=tipo, categoria=categoria)
        if not candidatos or top_k <= 0:
            return []

        vetor_q: list[float] | None = None
        aviso_embedding: str | None = None
        if query_embedding is not None and len(query_embedding) > 0:
            vetor_q = normalizar_vetor_l2(query_embedding)
        elif usar_gemini_online and (query or "").strip():
            try:
                from .providers import cloud_ai

                ok_gem, motivo_gem = cloud_ai.gemini_disponivel()
                if ok_gem:
                    vetor_q = cloud_ai.gerar_embedding_gemini(
                        query,
                        task_type="RETRIEVAL_QUERY",
                    )
                else:
                    aviso_embedding = f"gemini indisponivel ({motivo_gem}); fallback lexical_bm25"
            except (ForgeError, OSError, ValueError, TypeError, ImportError) as exc:
                vetor_q = None
                aviso_embedding = (
                    f"falha em gerar_embedding_gemini ({type(exc).__name__}: {exc}); "
                    "fallback lexical_bm25"
                )
                sys.stderr.write(f"[forge3d.vault] aviso: {aviso_embedding}\n")

        tokens_base = _tokenizar(query or "")
        tokens_exp = _expandir_tokens_consulta(tokens_base)
        scores_lex = self._pontuar_bm25(tokens_exp, candidatos)

        con = self._conectar()
        try:
            rows_emb = con.execute("SELECT asset_id, vetor_json FROM embeddings").fetchall()
            mapa_emb = {
                r["asset_id"]: [float(x) for x in json.loads(r["vetor_json"])]
                for r in rows_emb
            }
        finally:
            con.close()

        resultados: list[dict[str, Any]] = []
        for ativo in candidatos:
            aid = ativo["asset_id"]
            lex = float(scores_lex.get(aid, 0.0))
            emb_ativo = mapa_emb.get(aid)
            if vetor_q is not None and emb_ativo is not None and len(vetor_q) == len(emb_ativo):
                cos = similaridade_cosseno(vetor_q, emb_ativo)
                score_final = cos + (0.05 * lex)
                metodo = "embedding_cosine"
            else:
                cos = 0.0
                score_final = lex
                metodo = "lexical_bm25"

            item = dict(ativo)
            item["score"] = round(score_final, 6)
            item["score_cosseno"] = round(cos, 6)
            item["score_lexical"] = round(lex, 6)
            item["metodo_busca"] = metodo
            if aviso_embedding is not None:
                item["aviso_embedding"] = aviso_embedding
            resultados.append(item)

        resultados.sort(
            key=lambda r: (-r["score"], -r["score_cosseno"], -r["score_lexical"], r["asset_id"])
        )
        return resultados[: int(top_k)]
