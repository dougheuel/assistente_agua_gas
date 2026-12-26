import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from src.catalogo import Catalogo
from src.hub import (
    RESPOSTA_INSTABILIDADE_GEMINI,
    HubDeAtendimento,
)
from src.ia_gemini import ErroGemini, InterpretadorGemini
from decimal import Decimal


class PersistenciaFake:
    def __init__(self) -> None:
        self.pedidos = []
        self.falhar = False
        self.memoria = {}

    def salvar_pedido(self, cliente_id, pedido, catalogo) -> int:
        if self.falhar:
            raise RuntimeError("falha simulada")
        self.pedidos.append((cliente_id, pedido, catalogo))
        if pedido.status == "confirmado":
            self.memoria[cliente_id] = {
                "endereco_padrao": pedido.endereco,
                "ultimo_pedido": {
                    "endereco": pedido.endereco,
                    "forma_pagamento": pedido.forma_pagamento,
                    "itens": [
                        {
                            "produto_id": item.produto_id,
                            "quantidade": item.quantidade,
                            "possui_vasilhame": item.possui_vasilhame,
                        }
                        for item in pedido.itens
                    ],
                },
            }
        return len(self.pedidos)

    def buscar_memoria_cliente(self, cliente_id):
        return self.memoria.get(cliente_id)

    def buscar_ultimo_pedido_confirmado(self, cliente_id):
        for pedido_id, (salvo_id, pedido, catalogo) in reversed(
            list(enumerate(self.pedidos, start=1))
        ):
            if salvo_id == cliente_id and pedido.status == "confirmado":
                return {
                    "id": pedido_id,
                    "total": pedido.calcular_total(catalogo),
                    "status": pedido.status,
                }
        return None


class InterpretadorFake:
    def __init__(self) -> None:
        self.chamadas = 0

    def interpretar(self, mensagem, historico, catalogo) -> str:
        self.chamadas += 1
        return "adicionar gas_p13 2 sem_vasilhame"


class InterpretadorInstavel:
    def interpretar(self, mensagem, historico, catalogo) -> str:
        raise ErroGemini("detalhe tecnico que nao deve aparecer")


class HubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalogo = Catalogo()
        self.persistencia = PersistenciaFake()
        self.hub = HubDeAtendimento(self.catalogo, self.persistencia)

    def test_sessoes_sao_isoladas_e_confirmacao_remove_somente_aquela_sessao(self):
        self.hub.processar_mensagem("ana", "adicionar agua_20l 1 com_casco")
        self.hub.processar_mensagem("bia", "adicionar gas_p13 1 com_casco")
        self.hub.processar_mensagem("ana", "endereco Rua A, 10")
        self.hub.processar_mensagem("ana", "pagamento pix")

        resposta = self.hub.processar_mensagem("ana", "confirmar")

        self.assertIn("confirmado", resposta)
        self.assertEqual(self.hub.clientes_ativos, ["bia"])
        self.assertEqual(self.persistencia.pedidos[0][0], "ana")
        self.assertEqual(len(self.persistencia.pedidos[0][1].itens), 1)

    def test_cancelamento_persiste_e_destroi_a_sessao(self):
        self.hub.processar_mensagem("cliente-1", "adicionar agua_20l 1")

        self.hub.processar_mensagem("cliente-1", "cancelar")

        self.assertEqual(self.hub.clientes_ativos, [])
        self.assertEqual(self.persistencia.pedidos[0][1].status, "cancelado")

    def test_falha_de_persistencia_mantem_a_sessao_ativa(self):
        self.hub.processar_mensagem("ana", "adicionar agua_20l 1 com_casco")
        self.hub.processar_mensagem("ana", "endereco Rua A, 10")
        self.hub.processar_mensagem("ana", "pagamento pix")
        self.persistencia.falhar = True

        with self.assertRaises(RuntimeError):
            self.hub.processar_mensagem("ana", "confirmar")

        self.assertEqual(self.hub.clientes_ativos, ["ana"])

    def test_interpretador_traduz_linguagem_natural_em_comando_validado(self):
        interpretador = InterpretadorFake()
        hub = HubDeAtendimento(
            self.catalogo, self.persistencia, interpretador
        )

        resposta = hub.processar_mensagem("ana", "quero dois gases sem casco")

        self.assertIn("2 x", resposta)
        self.assertEqual(interpretador.chamadas, 1)
        self.assertEqual(
            hub._sessoes["ana"].pedido.itens[0].quantidade,
            2,
        )

    def test_comando_explicito_nao_precisa_chamar_gemini(self):
        interpretador = InterpretadorFake()
        hub = HubDeAtendimento(
            self.catalogo, self.persistencia, interpretador
        )

        hub.processar_mensagem("ana", "adicionar agua_20l 1")

        self.assertEqual(interpretador.chamadas, 0)

    def test_frase_tenho_o_casco_confirma_sem_adicionar_outro_item(self):
        interpretador = InterpretadorFake()
        hub = HubDeAtendimento(
            self.catalogo, self.persistencia, interpretador
        )
        hub.processar_mensagem("ana", "adicionar gas_p13 1")

        resposta = hub.processar_mensagem("ana", "tenho o casco")

        pedido = hub._sessoes["ana"].pedido
        self.assertIn("recipiente vazio para troca", resposta)
        self.assertEqual(len(pedido.itens), 1)
        self.assertEqual(pedido.itens[0].quantidade, 1)
        self.assertTrue(pedido.itens[0].possui_vasilhame)
        self.assertEqual(interpretador.chamadas, 0)

    def test_variacoes_de_resposta_sobre_casco_sao_tratadas_localmente(self):
        for resposta, possui_vasilhame in (
            ("tenho botijao", True),
            ("sim tenho", True),
            ("tenho sim", True),
            ("não tenho vasilhame", False),
            ("sem casco", False),
            ("sem vasilhame", False),
        ):
            with self.subTest(resposta=resposta):
                hub = HubDeAtendimento(
                    self.catalogo, self.persistencia, InterpretadorFake()
                )
                hub.processar_mensagem("ana", "adicionar gas_p13 1")

                hub.processar_mensagem("ana", resposta)

                item = hub._sessoes["ana"].pedido.itens[0]
                self.assertEqual(item.quantidade, 1)
                self.assertIs(item.possui_vasilhame, possui_vasilhame)
                self.assertEqual(hub.interpretador.chamadas, 0)

    def test_status_consulta_ultimo_pedido_confirmado_sem_sessao_ativa(self):
        self.hub.processar_mensagem(
            "ana", "adicionar agua_20l 1 com_casco"
        )
        self.hub.processar_mensagem("ana", "endereco Rua A, 10")
        self.hub.processar_mensagem("ana", "pagamento pix")
        self.hub.processar_mensagem("ana", "confirmar")

        resposta = self.hub.processar_mensagem("ana", "status")

        self.assertIn("#1", resposta)
        self.assertIn("R$ 12.00", resposta)
        self.assertIn("Status atual: confirmado", resposta)
        self.assertEqual(self.hub.clientes_ativos, [])

    def test_status_sem_pedido_confirmado_retorna_mensagem_amigavel(self):
        resposta = self.hub.processar_mensagem("cliente-novo", "status")

        self.assertIn("não encontrei um pedido confirmado", resposta)
        self.assertEqual(self.hub.clientes_ativos, [])

    def test_comando_local_aceita_acento_e_dois_pontos(self):
        self.hub.processar_mensagem("ana", "endereço: Rua São João, 12")

        resposta = self.hub.processar_mensagem("ana", "pagamento: cartão")

        self.assertIn("cartão", resposta)
        self.assertEqual(
            self.hub._sessoes["ana"].pedido.endereco,
            "Rua São João, 12",
        )
        self.assertEqual(
            self.hub._sessoes["ana"].pedido.forma_pagamento,
            "cartão",
        )

    def test_pix_direto_e_aceito_localmente_depois_do_endereco(self):
        interpretador = InterpretadorFake()
        hub = HubDeAtendimento(self.catalogo, self.persistencia, interpretador)
        hub.processar_mensagem("ana", "endereco Rua A, 10")

        resposta = hub.processar_mensagem("ana", "pix")

        self.assertIn("pix", resposta)
        self.assertEqual(hub._sessoes["ana"].pedido.forma_pagamento, "pix")
        self.assertEqual(interpretador.chamadas, 0)

    def test_falha_gemini_retorna_aviso_amigavel_e_preserva_sessao(self):
        hub = HubDeAtendimento(
            self.catalogo, self.persistencia, InterpretadorInstavel()
        )

        resposta = hub.processar_mensagem("ana", "quero fazer um pedido")

        self.assertEqual(resposta, RESPOSTA_INSTABILIDADE_GEMINI)
        self.assertEqual(hub.clientes_ativos, ["ana"])
        self.assertNotIn("detalhe tecnico", resposta)
        self.assertEqual(
            hub._sessoes["ana"].historico[-1]["mensagem"],
            RESPOSTA_INSTABILIDADE_GEMINI,
        )

    def test_503_apos_retry_retorna_aviso_sem_perder_sessao(self):
        erros = [
            HTTPError(
                "https://example.test",
                503,
                "indisponivel",
                {},
                io.BytesIO(b""),
            )
            for _ in range(2)
        ]
        hub = HubDeAtendimento(
            self.catalogo,
            self.persistencia,
            InterpretadorGemini("chave-de-teste"),
        )
        with (
            patch("src.ia_gemini.urlopen", side_effect=erros) as abrir,
            patch("src.ia_gemini.time.sleep") as dormir,
        ):
            resposta = hub.processar_mensagem("ana", "quero pedir agua")

        self.assertEqual(resposta, RESPOSTA_INSTABILIDADE_GEMINI)
        self.assertEqual(abrir.call_count, 2)
        dormir.assert_called_once_with(1.5)
        self.assertEqual(hub.clientes_ativos, ["ana"])

    def test_item_gas_sem_resposta_de_casco_bloqueia_confirmacao(self):
        self.hub.processar_mensagem("ana", "adicionar gas_p13 1")
        self.hub.processar_mensagem("ana", "endereco Rua A, 10")
        self.hub.processar_mensagem("ana", "pagamento pix")

        resposta = self.hub.processar_mensagem("ana", "confirmar")

        self.assertIn("botijão ou galão", resposta)
        self.assertEqual(self.hub.clientes_ativos, ["ana"])
        self.assertEqual(self.persistencia.pedidos, [])

        self.hub.processar_mensagem("ana", "não")
        confirmacao = self.hub.processar_mensagem("ana", "confirmar")

        self.assertIn("confirmado", confirmacao)
        pedido_salvo = self.persistencia.pedidos[0][1]
        self.assertFalse(pedido_salvo.itens[0].possui_vasilhame)
        self.assertEqual(pedido_salvo.calcular_subtotal(self.catalogo), Decimal("290.00"))

    def test_com_casco_expresso_nao_fica_pendente(self):
        resposta = self.hub.processar_mensagem(
            "ana", "adicionar gas_p13 1 com_casco"
        )

        self.assertNotIn("possui o casco", resposta)
        self.assertTrue(self.hub._sessoes["ana"].pedido.itens[0].possui_vasilhame)

    def test_galao_sem_vasilhame_pergunta_e_adiciona_trinta_reais(self):
        resposta = self.hub.processar_mensagem("ana", "adicionar agua_20l 1")
        self.hub.processar_mensagem("ana", "endereco Rua A, 10")
        self.hub.processar_mensagem("ana", "pagamento pix")

        self.assertIn("galao vazio", resposta)
        bloqueio = self.hub.processar_mensagem("ana", "confirmar")
        self.assertIn("botijão ou galão", bloqueio)

        self.hub.processar_mensagem("ana", "casco nao")
        self.hub.processar_mensagem("ana", "confirmar")

        pedido = self.persistencia.pedidos[0][1]
        self.assertEqual(pedido.calcular_subtotal(self.catalogo), Decimal("42.00"))

    def test_dinheiro_pergunta_troco_e_salva_valor_informado(self):
        self.hub.processar_mensagem("ana", "adicionar agua_20l 1 com_casco")
        self.hub.processar_mensagem("ana", "endereco Rua A, 10")
        resposta = self.hub.processar_mensagem("ana", "pagamento dinheiro")

        self.assertIn("Vai precisar de troco", resposta)
        bloqueio = self.hub.processar_mensagem("ana", "confirmar")
        self.assertIn("troco", bloqueio)

        self.hub.processar_mensagem("ana", "troco 150")
        self.hub.processar_mensagem("ana", "confirmar")

        self.assertEqual(
            self.persistencia.pedidos[0][1].troco_para,
            Decimal("150.00"),
        )

    def test_pagamento_dinheiro_aceita_troco_no_mesmo_comando(self):
        self.hub.processar_mensagem("ana", "adicionar agua_20l 1 com_casco")
        self.hub.processar_mensagem("ana", "endereco Rua A, 10")

        resposta = self.hub.processar_mensagem(
            "ana", "pagamento dinheiro troco 150"
        )

        self.assertIn("R$ 150.00", resposta)
        self.assertEqual(
            self.hub._sessoes["ana"].pedido.troco_para,
            Decimal("150.00"),
        )

    def test_saudacao_oferece_atualizar_endereco_e_repetir_pedido(self):
        self.persistencia.memoria["ana"] = {
            "endereco_padrao": "Rua Salva, 55",
            "ultimo_pedido": {
                "endereco": "Rua Salva, 55",
                "forma_pagamento": "pix",
                "itens": [
                    {
                        "produto_id": "agua_20l",
                        "quantidade": 2,
                        "possui_vasilhame": None,
                    }
                ],
            },
        }
        hub = HubDeAtendimento(self.catalogo, self.persistencia)

        resposta = hub.processar_mensagem("ana", "usar endereço salvo")

        self.assertIn("usar endereco salvo", resposta)
        self.assertIn("repetir", resposta)
        self.assertEqual(hub._sessoes["ana"].pedido.endereco, "Rua Salva, 55")

    def test_repetir_carrega_itens_endereco_e_pagamento_do_ultimo_pedido(self):
        self.persistencia.memoria["ana"] = {
            "endereco_padrao": "Rua Salva, 55",
            "ultimo_pedido": {
                "endereco": "Rua Salva, 55",
                "forma_pagamento": "pix",
                "itens": [
                    {
                        "produto_id": "agua_20l",
                        "quantidade": 2,
                        "possui_vasilhame": None,
                    }
                ],
            },
        }
        hub = HubDeAtendimento(self.catalogo, self.persistencia)

        resposta = hub.processar_mensagem("ana", "repetir")
        pedido = hub._sessoes["ana"].pedido

        self.assertIn("Copiei os itens", resposta)
        self.assertEqual(pedido.itens[0].produto_id, "agua_20l")
        self.assertEqual(pedido.itens[0].quantidade, 2)
        self.assertEqual(pedido.endereco, "Rua Salva, 55")
        self.assertEqual(pedido.forma_pagamento, "pix")


if __name__ == "__main__":
    unittest.main()
