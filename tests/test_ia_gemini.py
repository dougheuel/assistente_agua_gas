import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from src.catalogo import Catalogo
from src.ia_gemini import (
    ErroGemini,
    InterpretadorGemini,
    intencao_para_comando,
)


class IntencaoGeminiTests(unittest.TestCase):
    @staticmethod
    def resposta_fake() -> object:
        class RespostaFake:
            def __enter__(self):
                return self

            def __exit__(self, tipo, valor, traceback):
                return False

            def read(self) -> bytes:
                conteudo = {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": json.dumps({"comando": "catalogo"})}
                                ]
                            }
                        }
                    ]
                }
                return json.dumps(conteudo).encode("utf-8")

        return RespostaFake()

    def test_intencao_adicionar_vira_comando_local_estruturado(self) -> None:
        comando = intencao_para_comando(
            {
                "comando": "adicionar",
                "produto_id": "gas_p13",
                "quantidade": 2,
                "possui_vasilhame": False,
            }
        )

        self.assertEqual(comando, "adicionar gas_p13 2 sem_vasilhame")

    def test_adicionar_sem_resposta_sobre_casco_omite_a_opcao(self) -> None:
        comando = intencao_para_comando(
            {
                "comando": "adicionar",
                "produto_id": "gas_p13",
                "quantidade": 1,
            }
        )

        self.assertEqual(comando, "adicionar gas_p13 1")

    def test_comando_nao_permitido_e_rejeitado(self) -> None:
        with self.assertRaises(ErroGemini):
            intencao_para_comando(
                {"comando": "executar_sql", "texto": "DROP TABLE pedidos"}
            )

    def test_campos_extras_sao_rejeitados(self) -> None:
        with self.assertRaises(ErroGemini):
            intencao_para_comando(
                {"comando": "catalogo", "sql": "DROP TABLE pedidos"}
            )

    def test_quantidade_boolean_nao_e_aceita_como_inteiro(self) -> None:
        with self.assertRaises(ErroGemini):
            intencao_para_comando(
                {
                    "comando": "adicionar",
                    "produto_id": "agua_20l",
                    "quantidade": True,
                }
            )

    def test_cliente_rest_envia_esquema_json_e_converte_a_resposta(self) -> None:
        class RespostaFake:
            def __enter__(self):
                return self

            def __exit__(self, tipo, valor, traceback):
                return False

            def read(self) -> bytes:
                conteudo = {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "comando": "adicionar",
                                                "produto_id": "agua_20l",
                                                "quantidade": 2,
                                                "possui_vasilhame": True,
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                }
                return json.dumps(conteudo).encode("utf-8")

        with patch("src.ia_gemini.urlopen", return_value=RespostaFake()) as abrir:
            comando = InterpretadorGemini("chave-de-teste").interpretar(
                "duas aguas",
                [{"papel": "cliente", "mensagem": "duas aguas"}],
                Catalogo(),
            )

        requisicao = abrir.call_args[0][0]
        corpo = json.loads(requisicao.data)
        self.assertEqual(comando, "adicionar agua_20l 2 com_casco")
        self.assertIn("responseJsonSchema", corpo["generationConfig"])
        self.assertEqual(requisicao.get_header("X-goog-api-key"), "chave-de-teste")

    def test_http_429_e_503_tentam_novamente_apos_um_virgula_cinco_segundos(self) -> None:
        for codigo in (429, 503):
            with self.subTest(codigo=codigo):
                erro_http = HTTPError(
                    "https://example.test",
                    codigo,
                    "temporariamente indisponivel",
                    {},
                    io.BytesIO(b""),
                )
                interpretador = InterpretadorGemini("chave-de-teste", timeout=4)
                with (
                    patch(
                        "src.ia_gemini.urlopen",
                        side_effect=[erro_http, self.resposta_fake()],
                    ) as abrir,
                    patch("src.ia_gemini.time.sleep") as dormir,
                ):
                    comando = interpretador.interpretar(
                        "mostre o catalogo", [], Catalogo()
                    )

                self.assertEqual(comando, "catalogo")
                self.assertEqual(abrir.call_count, 2)
                self.assertEqual(abrir.call_args_list[0].kwargs["timeout"], 4)
                dormir.assert_called_once_with(1.5)

    def test_timeout_tenta_modelo_fallback_quando_configurado(self) -> None:
        interpretador = InterpretadorGemini(
            "chave-de-teste",
            modelo="modelo-principal",
            timeout=2,
            fallback_model="modelo-reserva",
        )
        with patch(
            "src.ia_gemini.urlopen",
            side_effect=[
                TimeoutError("timeout inicial"),
                TimeoutError("timeout de retry"),
                self.resposta_fake(),
            ],
        ) as abrir, patch("src.ia_gemini.time.sleep") as dormir:
            comando = interpretador.interpretar("catalogo", [], Catalogo())

        self.assertEqual(comando, "catalogo")
        self.assertEqual(abrir.call_count, 3)
        self.assertIn("modelo-principal", abrir.call_args_list[0].args[0].full_url)
        self.assertIn("modelo-principal", abrir.call_args_list[1].args[0].full_url)
        self.assertIn("modelo-reserva", abrir.call_args_list[2].args[0].full_url)
        self.assertEqual(dormir.call_count, 1)

    def test_timeout_sem_fallback_gera_erro_controlado(self) -> None:
        interpretador = InterpretadorGemini("chave-de-teste", timeout=3)
        with patch(
            "src.ia_gemini.urlopen",
            side_effect=[
                TimeoutError("detalhe tecnico"),
                TimeoutError("detalhe tecnico"),
            ],
        ) as abrir, patch("src.ia_gemini.time.sleep") as dormir:
            with self.assertRaises(ErroGemini) as contexto:
                interpretador.interpretar("catalogo", [], Catalogo())

        self.assertEqual(abrir.call_count, 2)
        self.assertEqual(dormir.call_count, 1)
        self.assertNotIn("detalhe tecnico", str(contexto.exception))

    def test_timeout_do_env_e_passado_na_requisicao_e_tem_retry(self) -> None:
        with (
            patch.dict(os.environ, {"GEMINI_TIMEOUT": "20"}),
            patch(
                "src.ia_gemini.urlopen",
                side_effect=[
                    URLError(TimeoutError("read timed out")),
                    self.resposta_fake(),
                ],
            ) as abrir,
            patch("src.ia_gemini.time.sleep") as dormir,
        ):
            interpretador = InterpretadorGemini.from_environment("chave-de-teste")
            comando = interpretador.interpretar("catalogo", [], Catalogo())

        self.assertEqual(comando, "catalogo")
        self.assertEqual(interpretador.timeout, 20)
        self.assertEqual(abrir.call_count, 2)
        self.assertEqual(
            [chamada.kwargs["timeout"] for chamada in abrir.call_args_list],
            [20, 20],
        )
        dormir.assert_called_once_with(1.5)

    def test_falha_gemini_imprime_causa_real_antes_do_fallback(self) -> None:
        erro_http = HTTPError(
            "https://example.test",
            404,
            "modelo nao encontrado",
            {},
            io.BytesIO(b""),
        )
        interpretador = InterpretadorGemini(
            "chave-de-teste",
            modelo="modelo-invalido",
            fallback_model="modelo-reserva",
        )
        with (
            patch(
                "src.ia_gemini.urlopen",
                side_effect=[erro_http, self.resposta_fake()],
            ),
            patch("builtins.print") as imprimir,
        ):
            comando = interpretador.interpretar("catalogo", [], Catalogo())

        self.assertEqual(comando, "catalogo")
        imprimir.assert_called_once()
        log = imprimir.call_args.args[0]
        self.assertIn("model=modelo-invalido", log)
        self.assertIn("timeout=30s", log)
        self.assertIn("HTTPError", log)
        self.assertIn("404", log)

    def test_configuracao_ambiental_define_timeout_e_fallback(self) -> None:
        with patch.dict(
            os.environ,
            {"GEMINI_TIMEOUT": "5.5", "GEMINI_FALLBACK_MODEL": "modelo-reserva"},
        ):
            interpretador = InterpretadorGemini.from_environment("chave-de-teste")

        self.assertEqual(interpretador.timeout, 5.5)
        self.assertEqual(interpretador.fallback_model, "modelo-reserva")

    def test_timeout_padrao_e_trinta_segundos(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            interpretador = InterpretadorGemini.from_environment("chave-de-teste")

        self.assertEqual(interpretador.timeout, 30)


if __name__ == "__main__":
    unittest.main()
