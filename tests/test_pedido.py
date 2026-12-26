import unittest
from decimal import Decimal

from src.catalogo import Catalogo
from src.pedido import ItemPedido, Pedido


class PedidoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalogo = Catalogo()

    def test_refil_sem_vasilhame_soma_o_preco_do_casco(self) -> None:
        pedido = Pedido(
            itens=[ItemPedido("gas_p13", quantidade=1, possui_vasilhame=False)]
        )

        self.assertEqual(pedido.calcular_subtotal(self.catalogo), Decimal("290.00"))

    def test_agua_sem_galao_vazio_soma_o_preco_do_vasilhame(self) -> None:
        pedido = Pedido(
            itens=[ItemPedido("agua_20l", quantidade=1, possui_vasilhame=False)]
        )

        self.assertEqual(pedido.calcular_subtotal(self.catalogo), Decimal("42.00"))

    def test_combo_desconta_e_soma_entrega_uma_vez(self) -> None:
        pedido = Pedido(
            itens=[
                ItemPedido("gas_p13"),
                ItemPedido("agua_20l", quantidade=2),
            ]
        )

        self.assertTrue(pedido.possui_combo_gas_agua(self.catalogo))
        self.assertEqual(pedido.calcular_desconto(self.catalogo), Decimal("6.70"))
        self.assertEqual(pedido.calcular_total(self.catalogo), Decimal("127.30"))

    def test_pedido_sem_combo_nao_aplica_desconto(self) -> None:
        pedido = Pedido(itens=[ItemPedido("agua_20l")])

        self.assertFalse(pedido.possui_combo_gas_agua(self.catalogo))
        self.assertEqual(pedido.calcular_total(self.catalogo), Decimal("12.00"))

    def test_quantidade_deve_ser_positiva(self) -> None:
        with self.assertRaises(ValueError):
            ItemPedido("agua_20l", quantidade=0)


if __name__ == "__main__":
    unittest.main()
