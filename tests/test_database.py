import unittest
from decimal import Decimal
from unittest.mock import patch

from src.catalogo import Catalogo
from src.database import Database
from src.pedido import ItemPedido, Pedido


class ResultadoFake:
    def __init__(self, linha=None, linhas=None) -> None:
        self.linha = linha
        self.linhas = linhas or []

    def fetchone(self):
        return self.linha

    def fetchall(self):
        return self.linhas


class ConexaoFake:
    def __init__(self, resultados) -> None:
        self.resultados = iter(resultados)
        self.consultas = []

    def __enter__(self):
        return self

    def __exit__(self, tipo, valor, traceback):
        return False

    def execute(self, consulta, parametros=()):
        self.consultas.append((consulta, parametros))
        return next(self.resultados)


class DatabaseTests(unittest.TestCase):
    def test_pedido_salva_troco_para_no_resumo_persistido(self) -> None:
        conexao = ConexaoFake(
            [
                ResultadoFake(),
                ResultadoFake(linha={"id": 8}),
                ResultadoFake(),
                ResultadoFake(),
            ]
        )
        banco = Database(dsn="postgresql://localhost/teste")
        pedido = Pedido(
            itens=[ItemPedido("agua_20l", possui_vasilhame=True)],
            endereco="Rua A, 10",
            forma_pagamento="dinheiro",
            troco_para=Decimal("150.00"),
            troco_definido=True,
            status="confirmado",
        )

        with patch.object(banco, "_conectar", return_value=conexao):
            pedido_id = banco.salvar_pedido("cliente-7", pedido, Catalogo())

        self.assertEqual(pedido_id, 8)
        sql_pedido, parametros = conexao.consultas[1]
        self.assertIn("troco_para", sql_pedido)
        self.assertEqual(parametros[3], Decimal("150.00"))
        self.assertIn("UPDATE clientes", conexao.consultas[2][0])
        self.assertEqual(conexao.consultas[2][1], ("Rua A, 10", "cliente-7"))

    def test_busca_endereco_e_itens_do_ultimo_pedido_confirmado(self) -> None:
        conexao = ConexaoFake(
            [
                ResultadoFake(linha={"endereco_padrao": None}),
                ResultadoFake(
                    linha={
                        "id": 42,
                        "endereco": "Rua salva, 12",
                        "forma_pagamento": "pix",
                        "troco_para": None,
                    }
                ),
                ResultadoFake(
                    linhas=[
                        {
                            "produto_id": "agua_20l",
                            "quantidade": 2,
                            "possui_vasilhame": None,
                        }
                    ]
                ),
            ]
        )
        banco = Database(dsn="postgresql://localhost/teste")

        with patch.object(banco, "_conectar", return_value=conexao):
            memoria = banco.buscar_memoria_cliente("cliente-7")

        self.assertEqual(memoria["endereco_padrao"], "Rua salva, 12")
        self.assertEqual(memoria["ultimo_pedido"]["id"], 42)
        self.assertEqual(
            memoria["ultimo_pedido"]["itens"][0]["produto_id"],
            "agua_20l",
        )
        self.assertEqual(conexao.consultas[0][1], ("cliente-7",))
        self.assertEqual(conexao.consultas[1][1], ("cliente-7",))
        self.assertEqual(conexao.consultas[2][1], (42,))

    def test_cliente_sem_cadastro_retorna_none(self) -> None:
        conexao = ConexaoFake([ResultadoFake(linha=None)])
        banco = Database(dsn="postgresql://localhost/teste")

        with patch.object(banco, "_conectar", return_value=conexao):
            memoria = banco.buscar_memoria_cliente("novo")

        self.assertIsNone(memoria)
        self.assertEqual(conexao.consultas[0][1], ("novo",))

    def test_busca_ultimo_pedido_confirmado_para_status(self) -> None:
        conexao = ConexaoFake(
            [
                ResultadoFake(
                    linha={
                        "id": 19,
                        "total": Decimal("122.50"),
                        "status": "confirmado",
                    }
                )
            ]
        )
        banco = Database(dsn="postgresql://localhost/teste")

        with patch.object(banco, "_conectar", return_value=conexao):
            pedido = banco.buscar_ultimo_pedido_confirmado("cliente-7")

        self.assertEqual(pedido["id"], 19)
        self.assertEqual(pedido["total"], Decimal("122.50"))
        self.assertEqual(pedido["status"], "confirmado")
        self.assertIn("status = 'confirmado'", conexao.consultas[0][0])
        self.assertEqual(conexao.consultas[0][1], ("cliente-7",))


if __name__ == "__main__":
    unittest.main()
