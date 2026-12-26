"""Modelos do pedido e calculos comerciais."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from src.catalogo import Catalogo

CENTAVO = Decimal("0.01")


@dataclass
class ItemPedido:
    produto_id: str
    quantidade: int = 1
    possui_vasilhame: bool | None = None

    def __post_init__(self) -> None:
        if self.quantidade <= 0:
            raise ValueError("A quantidade deve ser maior que zero.")

    def calcular_subtotal(self, catalogo: Catalogo) -> Decimal:
        produto = catalogo.obter_produto(self.produto_id)
        valor_unitario = produto.preco_refil
        if produto.categoria == "gas" and self.possui_vasilhame is False:
            if produto.preco_vasilhame is None:
                raise ValueError(
                    f"O produto {produto.id} nao tem preco de vasilhame cadastrado."
                )
            valor_unitario += produto.preco_vasilhame
        return valor_unitario * self.quantidade


@dataclass
class Pedido:
    itens: list[ItemPedido] = field(default_factory=list)
    endereco: str | None = None
    forma_pagamento: str | None = None
    troco_para: Decimal | None = None
    troco_definido: bool = False
    status: str = "em_andamento"

    def calcular_subtotal(self, catalogo: Catalogo) -> Decimal:
        return sum(
            (item.calcular_subtotal(catalogo) for item in self.itens),
            start=Decimal("0.00"),
        )

    def possui_combo_gas_agua(self, catalogo: Catalogo) -> bool:
        categorias = {
            catalogo.obter_produto(item.produto_id).categoria for item in self.itens
        }
        return {"gas", "agua"}.issubset(categorias)

    def calcular_desconto(self, catalogo: Catalogo) -> Decimal:
        if not self.possui_combo_gas_agua(catalogo):
            return Decimal("0.00")
        desconto = (
            self.calcular_subtotal(catalogo)
            * catalogo.desconto_combo_percentual
            / Decimal("100")
        )
        return desconto.quantize(CENTAVO, rounding=ROUND_HALF_UP)

    def calcular_total(self, catalogo: Catalogo) -> Decimal:
        if not self.itens:
            return Decimal("0.00")
        return (
            self.calcular_subtotal(catalogo)
            - self.calcular_desconto(catalogo)
            + catalogo.taxa_entrega_padrao
        ).quantize(CENTAVO, rounding=ROUND_HALF_UP)
