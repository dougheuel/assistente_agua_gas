import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import api
from src.catalogo import Catalogo
from src.hub import HubDeAtendimento, RESPOSTA_INSTABILIDADE_GEMINI


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.persistencia = Mock()
        self.persistencia.listar_pedidos.return_value = [
            {"id": 1, "status": "confirmado", "total": 110.0}
        ]
        self.persistencia.resumo_pedidos_hoje.return_value = {
            "confirmados": 1,
            "saiu_para_entrega": 0,
            "entregues": 0,
            "cancelados": 0,
            "faturamento_dia": 110.0,
        }
        self.hub = HubDeAtendimento(Catalogo(), self.persistencia)

    def test_health_returns_ok(self) -> None:
        with patch("api.criar_hub", return_value=self.hub):
            with TestClient(api.app) as client:
                resposta = client.get("/health")

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), {"status": "ok"})

    def test_mensagem_chama_hub_e_retorna_resposta(self) -> None:
        with (
            patch("api.criar_hub", return_value=self.hub),
            patch.object(
                self.hub,
                "processar_mensagem",
                return_value=RESPOSTA_INSTABILIDADE_GEMINI,
            ) as processar,
        ):
            with TestClient(api.app) as client:
                resposta = client.post(
                    "/mensagem",
                    json={
                        "cliente_id": "cliente-1",
                        "mensagem": "catalogo",
                    },
                )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(
            resposta.json(),
            {
                "cliente_id": "cliente-1",
                "resposta": RESPOSTA_INSTABILIDADE_GEMINI,
            },
        )
        self.assertIn("rápida", resposta.content.decode("utf-8"))
        self.assertIn("Você pode usar", resposta.content.decode("utf-8"))
        processar.assert_called_once_with("cliente-1", "catalogo")

    def test_listar_pedidos_aceita_filtro_status(self) -> None:
        with (
            patch("api.criar_hub", return_value=self.hub),
            TestClient(api.app) as client,
        ):
            resposta = client.get("/pedidos?status=confirmado")

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()[0]["id"], 1)
        self.persistencia.listar_pedidos.assert_called_once_with(
            status="confirmado", limite=50
        )

    def test_atualizar_status_retorna_pedido(self) -> None:
        pedido_atualizado = {
            "id": 5,
            "status": "saiu_para_entrega",
            "total": 110.0,
        }
        self.persistencia.atualizar_status_pedido.return_value = pedido_atualizado
        with (
            patch("api.criar_hub", return_value=self.hub),
            TestClient(api.app) as client,
        ):
            resposta = client.patch(
                "/pedidos/5/status",
                json={"status": "saiu_para_entrega"},
            )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), pedido_atualizado)
        self.persistencia.atualizar_status_pedido.assert_called_once_with(
            5, "saiu_para_entrega"
        )

    def test_atualizar_status_invalido_retorna_400(self) -> None:
        self.persistencia.atualizar_status_pedido.side_effect = ValueError(
            "Status de pedido invalido."
        )
        with (
            patch("api.criar_hub", return_value=self.hub),
            TestClient(api.app) as client,
        ):
            resposta = client.patch(
                "/pedidos/5/status",
                json={"status": "em_andamento"},
            )

        self.assertEqual(resposta.status_code, 400)
        self.assertIn("Status de pedido invalido", resposta.json()["detail"])

    def test_atualizar_status_pedido_inexistente_retorna_404(self) -> None:
        self.persistencia.atualizar_status_pedido.return_value = None
        with (
            patch("api.criar_hub", return_value=self.hub),
            TestClient(api.app) as client,
        ):
            resposta = client.patch(
                "/pedidos/999/status",
                json={"status": "entregue"},
            )

        self.assertEqual(resposta.status_code, 404)

    def test_painel_retorna_html_utf8(self) -> None:
        with (
            patch("api.criar_hub", return_value=self.hub),
            TestClient(api.app) as client,
        ):
            resposta = client.get("/painel")

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("text/html", resposta.headers["content-type"])
        self.assertIn("charset=utf-8", resposta.headers["content-type"])
        self.assertIn("Painel de pedidos", resposta.content.decode("utf-8"))

    def test_resumo_do_painel_retorna_contagens_e_faturamento(self) -> None:
        with (
            patch("api.criar_hub", return_value=self.hub),
            TestClient(api.app) as client,
        ):
            resposta = client.get("/pedidos/resumo")

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()["confirmados"], 1)
        self.assertEqual(resposta.json()["faturamento_dia"], 110.0)
        self.persistencia.resumo_pedidos_hoje.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
