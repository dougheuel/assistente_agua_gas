import unittest
from decimal import Decimal

from src.catalogo import (
    Catalogo,
    DadosCatalogo,
    FonteCatalogoPostgreSQL,
    Produto,
)


class LeitorCatalogoFake:
    def carregar_catalogo(self) -> DadosCatalogo:
        produto = Produto(
            id="agua_teste",
            nome="Agua de teste",
            categoria="agua",
            preco_refil=Decimal("10.00"),
            preco_vasilhame=None,
        )
        return DadosCatalogo(
            produtos={produto.id: produto},
            taxa_entrega_padrao=Decimal("4.00"),
            desconto_combo_percentual=Decimal("3"),
        )


class FonteCatalogoTests(unittest.TestCase):
    def test_catalogo_aceita_fonte_postgresql_sem_mudar_a_regra_de_uso(self) -> None:
        catalogo = Catalogo(FonteCatalogoPostgreSQL(LeitorCatalogoFake()))

        self.assertEqual(
            catalogo.obter_produto("agua_teste").preco_refil, Decimal("10.00")
        )
        self.assertEqual(catalogo.taxa_entrega_padrao, Decimal("4.00"))


if __name__ == "__main__":
    unittest.main()
