"""API HTTP para atendimento via WhatsApp e web."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.catalogo import Catalogo, FonteCatalogoPostgreSQL
from src.database import Database
from src.hub import HubDeAtendimento
from src.ia_gemini import InterpretadorGemini

app = FastAPI(
    title="API Assistente Água e Gás",
    description="Ponte HTTP para atendimento via WhatsApp e web.",
    version="1.0.0",
)


class MensagemEntrada(BaseModel):
    cliente_id: str = Field(..., min_length=1, examples=["5591999999999"])
    mensagem: str = Field(..., min_length=1, examples=["Quero 1 gás"])


class MensagemSaida(BaseModel):
    cliente_id: str
    resposta: str


hub: HubDeAtendimento | None = None


def criar_hub() -> HubDeAtendimento:
    """Inicializa PostgreSQL, catálogo e interpretador como no simulador CLI."""
    banco = Database()
    banco.criar_tabelas()
    banco.semear_catalogo(Catalogo())
    catalogo = Catalogo(FonteCatalogoPostgreSQL(banco))

    chave_gemini = os.getenv("GEMINI_API_KEY", "").strip()
    interpretador = (
        InterpretadorGemini.from_environment(
            api_key=chave_gemini,
            modelo=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        )
        if chave_gemini
        else None
    )
    return HubDeAtendimento(catalogo, banco, interpretador)


@app.on_event("startup")
def inicializar_servicos() -> None:
    global hub
    hub = criar_hub()


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/mensagem", response_model=MensagemSaida)
def receber_mensagem(payload: MensagemEntrada):
    if hub is None:
        raise HTTPException(
            status_code=503,
            detail="O atendimento ainda nao foi inicializado.",
        )
    resposta = hub.processar_mensagem(payload.cliente_id, payload.mensagem)
    return MensagemSaida(
        cliente_id=payload.cliente_id,
        resposta=resposta,
    )
