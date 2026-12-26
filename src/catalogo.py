"""Carregamento de produtos e regras comerciais."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Produto:
    id: str
    nome: str
    categoria: str
    preco_refil: Decimal
    preco_vasilhame: Decimal | None


@dataclass(frozen=True)
class DadosCatalogo:
    produtos: dict[str, Produto]
    taxa_entrega_padrao: Decimal
    desconto_combo_percentual: Decimal


class FonteCatalogo(Protocol):
    """Contrato para trocar a origem local por um repositorio PostgreSQL."""

    def carregar(self) -> DadosCatalogo:
        """Retorna produtos e regras comerciais."""


class FonteCatalogoJSON:
    def __init__(self, caminho: Path | None = None) -> None:
        self.caminho = caminho or (
            Path(__file__).resolve().parent.parent / "data" / "catalogo.json"
        )

    def carregar(self) -> DadosCatalogo:
        with self.caminho.open(encoding="utf-8") as arquivo:
            conteudo = json.load(arquivo)

        produtos = {
            dados["id"]: Produto(
                id=dados["id"],
                nome=dados["nome"],
                categoria=dados["categoria"],
                preco_refil=Decimal(str(dados["preco_refil"])),
                preco_vasilhame=(
                    Decimal(str(dados["preco_vasilhame"]))
                    if dados["preco_vasilhame"] is not None
                    else None
                ),
            )
            for dados in conteudo["produtos"]
        }
        return DadosCatalogo(
            produtos=produtos,
            taxa_entrega_padrao=Decimal(str(conteudo["taxa_entrega_padrao"])),
            desconto_combo_percentual=Decimal(
                str(conteudo["desconto_combo_percentual"])
            ),
        )


class LeitorCatalogoPostgreSQL(Protocol):
    def carregar_catalogo(self) -> DadosCatalogo:
        """Le os produtos e as regras comerciais persistidos."""


class FonteCatalogoPostgreSQL:
    def __init__(self, leitor: LeitorCatalogoPostgreSQL) -> None:
        self.leitor = leitor

    def carregar(self) -> DadosCatalogo:
        return self.leitor.carregar_catalogo()


class Catalogo:
    def __init__(self, fonte: FonteCatalogo | None = None) -> None:
        dados = (fonte or FonteCatalogoJSON()).carregar()
        self.produtos = dados.produtos
        self.taxa_entrega_padrao = dados.taxa_entrega_padrao
        self.desconto_combo_percentual = dados.desconto_combo_percentual

    def obter_produto(self, produto_id: str) -> Produto:
        try:
            return self.produtos[produto_id]
        except KeyError as erro:
            raise ValueError(f"Produto desconhecido: {produto_id}") from erro

    def listar_produtos(self) -> list[Produto]:
        return list(self.produtos.values())
