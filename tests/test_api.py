import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import api
from src.catalogo import Catalogo
from src.hub import HubDeAtendimento, RESPOSTA_INSTABILIDADE_GEMINI


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.hub = HubDeAtendimento(Catalogo(), Mock())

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


if __name__ == "__main__":
    unittest.main()
