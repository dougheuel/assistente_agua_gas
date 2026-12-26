"""Simulador de atendimento para o terminal."""

from __future__ import annotations

import os
import sys

import psycopg

from src.catalogo import Catalogo, FonteCatalogoPostgreSQL
from src.database import Database
from src.hub import HubDeAtendimento, formatar_pedidos_salvos
from src.ia_gemini import ErroGemini, InterpretadorGemini


def iniciar() -> int:
    try:
        banco = Database()
        banco.criar_tabelas()
        banco.semear_catalogo(Catalogo())
        catalogo = Catalogo(FonteCatalogoPostgreSQL(banco))
    except (psycopg.Error, RuntimeError) as erro:
        print(f"Nao foi possivel iniciar o atendimento: {erro}")
        return 1

    chave_gemini = os.getenv("GEMINI_API_KEY", "").strip()
    try:
        interpretador = (
            InterpretadorGemini.from_environment(
                api_key=chave_gemini,
                modelo=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
            )
            if chave_gemini
            else None
        )
    except ValueError as erro:
        print(f"Configuracao Gemini invalida: {erro}")
        return 1
    hub = HubDeAtendimento(catalogo, banco, interpretador)
    print("Assistente de agua e gas. Use cliente_id: mensagem.")
    print("Comandos globais: status, sair. Envie 'ajuda' para opcoes do pedido.")
    if interpretador is None:
        print("Gemini desativado; defina GEMINI_API_KEY para usar linguagem natural.")

    while True:
        try:
            entrada = input("> ").strip()
        except EOFError:
            print("\nEncerrando. Sessoes em andamento nao foram salvas.")
            return 0

        if not entrada:
            continue
        comando = entrada.casefold()
        if comando == "sair":
            print("Encerrando. Sessoes em andamento nao foram salvas.")
            return 0
        if comando == "status":
            print(f"Sessoes ativas: {', '.join(hub.clientes_ativos) or 'nenhuma'}")
            try:
                print(formatar_pedidos_salvos(banco.listar_pedidos()))
            except psycopg.Error as erro:
                print(f"Falha ao consultar pedidos no PostgreSQL: {erro}")
            continue

        if ":" not in entrada:
            print("Formato invalido. Use cliente_id: mensagem.")
            continue

        cliente_id, mensagem = (parte.strip() for parte in entrada.split(":", 1))
        if not cliente_id or not mensagem:
            print("Informe cliente_id e mensagem: cliente_id: mensagem.")
            continue

        try:
            print(hub.processar_mensagem(cliente_id, mensagem))
        except (psycopg.Error, ErroGemini) as erro:
            print(
                "Falha ao processar ou persistir; a sessao foi mantida "
                f"para nova tentativa: {erro}"
            )


if __name__ == "__main__":
    sys.exit(iniciar())
