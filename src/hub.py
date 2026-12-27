"""Gerencia atendimentos isolados por cliente."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from src.catalogo import Catalogo
from src.ia_gemini import ErroGemini
from src.pedido import ItemPedido, Pedido

RESPOSTA_INSTABILIDADE_GEMINI = (
    "Desculpe, estou com uma instabilidade rápida para entender mensagens "
    "livres agora. Você pode usar um comando direto (ex: `catalogo`, "
    "`adicionar agua_20l 1`, `endereco <rua>`, `pagamento pix`, "
    "`confirmar`) ou enviar `ajuda`."
)


def _normalizar_sem_acentos(texto: str) -> str:
    decomposicao = unicodedata.normalize("NFD", texto.casefold())
    return "".join(
        caractere
        for caractere in decomposicao
        if unicodedata.category(caractere) != "Mn"
    )


def _normalizar_resposta_curta(texto: str) -> str:
    normalizado = _normalizar_sem_acentos(texto)
    palavras = "".join(
        caractere if caractere.isalnum() or caractere.isspace() else " "
        for caractere in normalizado
    )
    return " ".join(palavras.split())


RESPOSTAS_VASILHAME_SIM = {
    "sim",
    "tenho",
    "possuo",
    "com casco",
    "com vasilhame",
    "tenho casco",
    "tenho o casco",
    "tenho casco vazio",
    "tenho o casco vazio",
    "tenho botijao",
    "tenho o botijao",
    "tenho botijao vazio",
    "tenho o botijao vazio",
    "tenho galao",
    "tenho o galao",
    "tenho galao vazio",
    "tenho o galao vazio",
    "tenho vasilhame",
    "tenho o vasilhame",
    "tenho vasilhame vazio",
    "tenho o vasilhame vazio",
    "sim tenho",
    "sim tenho casco",
    "sim tenho botijao",
    "sim tenho galao",
    "sim tenho vasilhame",
    "tenho sim",
}
RESPOSTAS_VASILHAME_NAO = {
    "nao",
    "nao tenho",
    "nao tenho casco",
    "nao tenho o casco",
    "nao tenho botijao",
    "nao tenho o botijao",
    "nao tenho galao",
    "nao tenho o galao",
    "nao tenho vasilhame",
    "nao tenho o vasilhame",
    "sem casco",
    "sem vasilhame",
    "sem botijao",
    "sem galao",
}


class PersistenciaPedidos(Protocol):
    def listar_pedidos(
        self, status: str | None = None, limite: int = 50
    ) -> list[dict[str, Any]]:
        """Retorna pedidos recentes, opcionalmente filtrados por status."""

    def atualizar_status_pedido(
        self, pedido_id: int, novo_status: str
    ) -> dict[str, Any] | None:
        """Atualiza o status e retorna o pedido completo, se encontrado."""

    def resumo_pedidos_hoje(self) -> dict[str, Any]:
        """Retorna contagens por status e faturamento do dia."""

    def salvar_pedido(
        self, cliente_id: str, pedido: Pedido, catalogo: Catalogo
    ) -> int:
        """Persiste um pedido concluido e retorna seu identificador."""

    def buscar_memoria_cliente(self, cliente_id: str) -> dict[str, Any] | None:
        """Retorna endereco padrao e ultimo pedido confirmado do cliente."""

    def buscar_ultimo_pedido_confirmado(
        self, cliente_id: str
    ) -> dict[str, Any] | None:
        """Retorna numero, total e status do ultimo pedido confirmado."""


class InterpretadorIntencoes(Protocol):
    def interpretar(
        self,
        mensagem: str,
        historico: list[dict[str, str]],
        catalogo: Catalogo,
    ) -> str:
        """Traduz linguagem natural para um comando local permitido."""


@dataclass
class SessaoAtendimento:
    cliente_id: str
    pedido: Pedido = field(default_factory=Pedido)
    historico: list[dict[str, str]] = field(default_factory=list)
    memoria_cliente: dict[str, Any] | None = None
    memoria_carregada: bool = False

    def processar_mensagem(self, mensagem: str, catalogo: Catalogo) -> str:
        self.registrar_mensagem_cliente(mensagem)
        return self.processar_comando(mensagem, catalogo)

    def processar_comando(self, comando_normalizado: str, catalogo: Catalogo) -> str:
        comando, _, argumento = comando_normalizado.strip().partition(" ")
        comando = comando.casefold()
        argumento = argumento.strip()

        if comando in {"ajuda", "help"}:
            resposta = self._ajuda()
        elif comando == "catalogo":
            resposta = self._mostrar_catalogo(catalogo)
        elif comando == "adicionar":
            resposta = self._adicionar_item(argumento, catalogo)
        elif comando == "endereco":
            resposta = self._definir_endereco(argumento)
        elif comando == "pagamento":
            resposta = self._definir_pagamento(argumento, catalogo)
        elif comando == "troco":
            resposta = self._definir_troco(argumento, catalogo)
        elif comando == "sem_troco":
            resposta = self._definir_sem_troco()
        elif comando == "casco":
            resposta = self._definir_vasilhame(argumento, catalogo)
        elif comando == "resumo":
            resposta = self._resumo(catalogo)
        elif comando == "nao_entendido":
            resposta = (
                "Nao entendi o pedido. Tente reformular ou envie 'ajuda' "
                "para ver os comandos."
            )
        else:
            resposta = "Comando nao reconhecido. Envie 'ajuda' para ver as opcoes."

        self.registrar_resposta(resposta)
        return resposta

    def registrar_mensagem_cliente(self, mensagem: str) -> None:
        self.historico.append({"papel": "cliente", "mensagem": mensagem})

    def registrar_resposta(self, resposta: str) -> None:
        self.historico.append({"papel": "assistente", "mensagem": resposta})

    def validar_confirmacao(self, catalogo: Catalogo) -> str | None:
        if not self.pedido.itens:
            return "Adicione ao menos um produto antes de confirmar."
        if self.tem_vasilhame_pendente(catalogo):
            return "Você tem botijão ou galão vazio para trocar? Pode responder sim ou não."
        if not self.pedido.endereco:
            return "Qual é o endereço para entrega, incluindo rua e número?"
        if not self.pedido.forma_pagamento:
            return "Como você prefere pagar: Pix, dinheiro ou cartão?"
        if (
            self.pedido.forma_pagamento.casefold() == "dinheiro"
            and not self.pedido.troco_definido
        ):
            return (
                "Vai precisar de troco? Informe 'troco <valor>' "
                "ou diga que não precisa."
            )
        if (
            self.pedido.forma_pagamento.casefold() == "dinheiro"
            and self.pedido.troco_para is not None
            and self.pedido.troco_para < self.pedido.calcular_total(catalogo)
        ):
            return "O valor informado para troco deve cobrir o total do pedido."
        return None

    def tem_vasilhame_pendente(self, catalogo: Catalogo) -> bool:
        return any(
            item.possui_vasilhame is None
            and catalogo.obter_produto(item.produto_id).preco_vasilhame
            is not None
            for item in self.pedido.itens
        )

    def pedido_com_status(self, status: str) -> Pedido:
        return Pedido(
            itens=list(self.pedido.itens),
            endereco=self.pedido.endereco,
            forma_pagamento=self.pedido.forma_pagamento,
            troco_para=self.pedido.troco_para,
            troco_definido=self.pedido.troco_definido,
            status=status,
        )

    def _ajuda(self) -> str:
        return (
            "Comandos: catalogo; adicionar <produto_id> <quantidade> "
            "[com_casco|sem_vasilhame]; casco <sim|nao>; "
            "endereco <texto>; pagamento <forma>; troco <valor>; "
            "sem_troco; resumo; status; confirmar; cancelar. "
            "Se nao informar o casco no item, perguntarei antes de confirmar. "
            "Clientes com historico podem usar 'usar endereco salvo' ou 'repetir'."
        )

    def _mostrar_catalogo(self, catalogo: Catalogo) -> str:
        linhas = ["Produtos disponiveis:"]
        for produto in catalogo.listar_produtos():
            preco_casco = (
                f"; casco R$ {produto.preco_vasilhame:.2f}"
                if produto.preco_vasilhame is not None
                else ""
            )
            linhas.append(
                f"- {produto.id}: {produto.nome} "
                f"(refil R$ {produto.preco_refil:.2f}{preco_casco})"
            )
        return "\n".join(linhas)

    def _adicionar_item(self, argumento: str, catalogo: Catalogo) -> str:
        partes = argumento.split()
        if len(partes) not in {2, 3}:
            return (
                "Uso: adicionar <produto_id> <quantidade> "
                "[com_casco|sem_vasilhame]."
            )

        produto_id = partes[0]
        try:
            quantidade = int(partes[1])
        except ValueError:
            return "A quantidade deve ser um numero inteiro positivo."
        if quantidade <= 0:
            return "A quantidade deve ser um numero inteiro positivo."

        try:
            produto = catalogo.obter_produto(produto_id)
        except ValueError as erro:
            return str(erro)

        possui_vasilhame: bool | None = None
        if len(partes) == 3:
            opcao = partes[2].casefold()
            if produto.preco_vasilhame is None:
                return "Este produto nao tem preco de vasilhame cadastrado."
            if opcao in {"com_casco", "com_vasilhame"}:
                possui_vasilhame = True
            elif opcao == "sem_vasilhame":
                possui_vasilhame = False
            else:
                return "Use 'com_casco' ou 'sem_vasilhame'."

        item = ItemPedido(
            produto_id=produto.id,
            quantidade=quantidade,
            possui_vasilhame=possui_vasilhame,
        )
        self.pedido.itens.append(item)
        subtotal = item.calcular_subtotal(catalogo)
        resposta = (
            f"Adicionado: {quantidade} x {produto.nome}. "
            f"Subtotal do item: R$ {subtotal:.2f}."
        )
        if produto.preco_vasilhame is not None and possui_vasilhame is None:
            nome_recipiente = (
                "botijao" if produto.categoria == "gas" else "galao"
            )
            resposta += (
                f" Você tem o {nome_recipiente} vazio para trocar? "
                "Pode responder sim ou não."
            )
        return resposta

    def _definir_endereco(self, endereco: str) -> str:
        if not endereco:
            return "Qual é o endereço para entrega, incluindo rua e número?"
        self.pedido.endereco = endereco
        return f"Endereco registrado: {endereco}."

    def _definir_pagamento(self, argumento: str, catalogo: Catalogo) -> str:
        partes = argumento.split()
        if not partes:
            return "Como você prefere pagar: Pix, dinheiro ou cartão?"

        forma = partes[0]
        forma_normalizada = _normalizar_sem_acentos(forma)
        if forma_normalizada == "dinheiro":
            complemento = " ".join(partes[1:])
            if complemento.casefold().startswith("troco "):
                self.pedido.forma_pagamento = "dinheiro"
                self.pedido.troco_para = None
                self.pedido.troco_definido = False
                return self._definir_troco(complemento[6:].strip(), catalogo)
            if complemento.casefold() in {"sem_troco", "sem troco"}:
                self.pedido.forma_pagamento = "dinheiro"
                self.pedido.troco_para = None
                self.pedido.troco_definido = False
                return self._definir_sem_troco()
            if complemento:
                return "Para dinheiro, diga se precisa de troco e qual valor."
            self.pedido.forma_pagamento = "dinheiro"
            self.pedido.troco_para = None
            self.pedido.troco_definido = False
            return (
                "Pagamento em dinheiro anotado. Vai precisar de troco? "
                "Se sim, diga para quanto; se não, me avise."
            )

        self.pedido.forma_pagamento = argumento.strip()
        self.pedido.troco_para = None
        self.pedido.troco_definido = False
        return f"Forma de pagamento registrada: {argumento.strip()}."

    def _definir_troco(self, argumento: str, catalogo: Catalogo) -> str:
        if (
            self.pedido.forma_pagamento is None
            or self.pedido.forma_pagamento.casefold() != "dinheiro"
        ):
            return "Para registrar o troco, primeiro escolha pagamento em dinheiro."
        valor_texto = argumento.strip().replace("R$", "").strip().replace(",", ".")
        try:
            troco_para = Decimal(valor_texto).quantize(Decimal("0.01"))
        except InvalidOperation:
            return "Não consegui identificar o valor do troco. Pode informar o valor?"
        if not troco_para.is_finite() or troco_para <= 0:
            return "O valor do troco deve ser maior que zero."
        total = self.pedido.calcular_total(catalogo)
        if troco_para < total:
            return f"O troco precisa ser para pelo menos R$ {total:.2f}."

        self.pedido.troco_para = troco_para
        self.pedido.troco_definido = True
        return f"Anotado: troco para R$ {troco_para:.2f}."

    def _definir_sem_troco(self) -> str:
        if (
            self.pedido.forma_pagamento is None
            or self.pedido.forma_pagamento.casefold() != "dinheiro"
        ):
            return "Primeiro escolha pagamento em dinheiro para confirmar o troco."
        self.pedido.troco_para = None
        self.pedido.troco_definido = True
        return "Certo, registrei que nao precisa de troco."

    def _definir_vasilhame(self, resposta: str, catalogo: Catalogo) -> str:
        if not self.tem_vasilhame_pendente(catalogo):
            return "Não há recipiente aguardando confirmação de troca."
        resposta_normalizada = _normalizar_resposta_curta(resposta)
        if resposta_normalizada in RESPOSTAS_VASILHAME_SIM:
            possui_vasilhame = True
        elif resposta_normalizada in RESPOSTAS_VASILHAME_NAO:
            possui_vasilhame = False
        else:
            return "Você tem o recipiente vazio para trocar? Pode responder sim ou não."

        for item in self.pedido.itens:
            if (
                item.possui_vasilhame is None
                and catalogo.obter_produto(item.produto_id).preco_vasilhame
                is not None
            ):
                item.possui_vasilhame = possui_vasilhame

        if possui_vasilhame:
            return "Anotado: voce tem recipiente vazio para troca."
        return "Anotado: sem recipiente vazio; o valor do vasilhame sera incluido."

    def _resumo(self, catalogo: Catalogo) -> str:
        if not self.pedido.itens:
            return "O pedido ainda nao tem itens."

        linhas = []
        for item in self.pedido.itens:
            produto = catalogo.obter_produto(item.produto_id)
            linhas.append(
                f"- {item.quantidade} x {produto.nome}: "
                f"R$ {item.calcular_subtotal(catalogo):.2f}"
            )
        subtotal = self.pedido.calcular_subtotal(catalogo)
        desconto = self.pedido.calcular_desconto(catalogo)
        total = self.pedido.calcular_total(catalogo)
        linhas.extend(
            [
                f"Subtotal: R$ {subtotal:.2f}",
                f"Desconto combo: R$ {desconto:.2f}",
                f"Entrega: R$ {catalogo.taxa_entrega_padrao:.2f}",
                f"Total: R$ {total:.2f}",
            ]
        )
        if self.tem_vasilhame_pendente(catalogo):
            linhas.append("Você tem botijão ou galão vazio para trocar?")
        if (
            self.pedido.forma_pagamento is not None
            and _normalizar_sem_acentos(self.pedido.forma_pagamento) == "dinheiro"
        ):
            if not self.pedido.troco_definido:
                linhas.append("Troco: aguardando confirmacao.")
            elif self.pedido.troco_para is not None:
                linhas.append(f"Troco para: R$ {self.pedido.troco_para:.2f}")
            else:
                linhas.append("Troco: nao precisa.")
        return "\n".join(linhas)


class HubDeAtendimento:
    def __init__(
        self,
        catalogo: Catalogo,
        persistencia: PersistenciaPedidos,
        interpretador: InterpretadorIntencoes | None = None,
    ) -> None:
        self.catalogo = catalogo
        self.persistencia = persistencia
        self.interpretador = interpretador
        self._sessoes: dict[str, SessaoAtendimento] = {}

    @property
    def clientes_ativos(self) -> list[str]:
        return list(self._sessoes)

    def processar_mensagem(self, cliente_id: str, mensagem: str) -> str:
        texto = mensagem.strip()
        sessao = self._sessoes.get(cliente_id)
        comando_local = self._normalizar_comando_local(texto, sessao)
        comando = (
            comando_local.partition(" ")[0]
            if comando_local
            else _normalizar_sem_acentos(texto).partition(" ")[0]
        )

        if comando == "cancelar":
            if sessao is None:
                return "Nao existe pedido ativo para cancelar."
            return self._cancelar(cliente_id, sessao, texto)

        if comando == "status":
            if sessao is not None:
                sessao.registrar_mensagem_cliente(texto)
            return self._consultar_status(cliente_id)

        saudacao = None
        if sessao is None:
            sessao = SessaoAtendimento(cliente_id=cliente_id)
            self._sessoes[cliente_id] = sessao
        if not sessao.memoria_carregada:
            sessao.memoria_cliente = self.persistencia.buscar_memoria_cliente(
                cliente_id
            )
            sessao.memoria_carregada = True
            saudacao = self._saudacao_memoria(sessao.memoria_cliente)
            if saudacao:
                sessao.registrar_resposta(saudacao)

        if comando == "confirmar":
            resposta = self._confirmar(cliente_id, sessao, texto)
            return self._com_saudacao(resposta, saudacao)

        if comando_local is not None:
            sessao.registrar_mensagem_cliente(texto)
            if comando_local == "usar endereco salvo":
                resposta = self._usar_endereco_salvo(sessao)
            elif comando_local == "repetir":
                resposta = self._repetir_ultimo_pedido(sessao)
            else:
                resposta = sessao.processar_comando(
                    comando_local, self.catalogo
                )
            return self._com_saudacao(resposta, saudacao)

        if self.interpretador is not None:
            sessao.registrar_mensagem_cliente(texto)
            try:
                comando_normalizado = self.interpretador.interpretar(
                    texto, sessao.historico, self.catalogo
                )
            except ErroGemini:
                sessao.registrar_resposta(RESPOSTA_INSTABILIDADE_GEMINI)
                return self._com_saudacao(
                    RESPOSTA_INSTABILIDADE_GEMINI, saudacao
                )

            comando_ia = comando_normalizado.partition(" ")[0].casefold()
            if comando_ia == "confirmar":
                resposta = self._confirmar(
                    cliente_id, sessao, texto, registrar_mensagem=False
                )
                return self._com_saudacao(resposta, saudacao)
            if comando_ia == "cancelar":
                resposta = self._cancelar(
                    cliente_id, sessao, texto, registrar_mensagem=False
                )
                return self._com_saudacao(resposta, saudacao)
            resposta = sessao.processar_comando(
                comando_normalizado, self.catalogo
            )
            return self._com_saudacao(resposta, saudacao)

        resposta = sessao.processar_mensagem(texto, self.catalogo)
        return self._com_saudacao(resposta, saudacao)

    def _normalizar_comando_local(
        self, mensagem: str, sessao: SessaoAtendimento | None
    ) -> str | None:
        texto = mensagem.strip()
        if not texto:
            return None

        delimitador = next(
            (
                indice
                for indice, caractere in enumerate(texto)
                if caractere.isspace() or caractere == ":"
            ),
            None,
        )
        if delimitador is None:
            cabecalho, argumento = texto, ""
        else:
            cabecalho = texto[:delimitador]
            argumento = texto[delimitador + 1 :].lstrip(":").strip()

        comando = _normalizar_sem_acentos(cabecalho.rstrip(":").strip())
        comandos_diretos = {
            "adicionar",
            "ajuda",
            "help",
            "catalogo",
            "endereco",
            "pagamento",
            "troco",
            "sem_troco",
            "casco",
            "resumo",
            "status",
            "confirmar",
            "cancelar",
            "repetir",
            "usar",
        }
        if comando in comandos_diretos:
            comando_normalizado = f"{comando} {argumento}".strip()
            argumento_sem_acentos = _normalizar_sem_acentos(argumento)
            if (
                comando == "usar"
                and argumento_sem_acentos.strip() == "endereco salvo"
            ):
                return "usar endereco salvo"
            if comando == "usar":
                return "usar"
            return comando_normalizado

        if (
            sessao is not None
            and sessao.pedido.endereco
            and comando in {"pix", "dinheiro", "cartao"}
        ):
            forma = "cartao" if comando == "cartao" else comando
            return f"pagamento {forma}"

        if sessao is not None and sessao.tem_vasilhame_pendente(self.catalogo):
            resposta = _normalizar_resposta_curta(texto)
            if resposta in RESPOSTAS_VASILHAME_SIM:
                return "casco sim"
            if resposta in RESPOSTAS_VASILHAME_NAO:
                return "casco nao"
        return None

    def _consultar_status(self, cliente_id: str) -> str:
        pedido = self.persistencia.buscar_ultimo_pedido_confirmado(cliente_id)
        if pedido is None:
            return "Ainda não encontrei um pedido confirmado para você."
        return (
            f"Seu último pedido confirmado é o #{pedido['id']}, "
            f"no total de R$ {Decimal(pedido['total']):.2f}. "
            f"Status atual: {pedido['status']}."
        )

    @staticmethod
    def _com_saudacao(resposta: str, saudacao: str | None) -> str:
        if saudacao:
            return f"{saudacao}\n\n{resposta}"
        return resposta

    @staticmethod
    def _saudacao_memoria(
        memoria: dict[str, Any] | None,
    ) -> str | None:
        if memoria is None:
            return None
        opcoes = []
        if memoria.get("endereco_padrao"):
            opcoes.append("`usar endereco salvo` para repetir seu endereco")
        if memoria.get("ultimo_pedido"):
            opcoes.append("`repetir` para copiar seu ultimo pedido confirmado")
        if opcoes:
            return "Ola novamente! Se quiser, envie " + " ou ".join(opcoes) + "."
        return "Ola novamente! Como posso ajudar com seu pedido?"

    def _usar_endereco_salvo(self, sessao: SessaoAtendimento) -> str:
        memoria = sessao.memoria_cliente or {}
        endereco = memoria.get("endereco_padrao")
        if not endereco:
            return "Nao encontrei um endereco salvo para este cliente."
        sessao.pedido.endereco = endereco
        return f"Endereco salvo aplicado: {endereco}."

    def _repetir_ultimo_pedido(self, sessao: SessaoAtendimento) -> str:
        if sessao.pedido.itens:
            return "Para repetir, inicie uma sessao nova ou esvazie o pedido atual."
        memoria = sessao.memoria_cliente or {}
        ultimo_pedido = memoria.get("ultimo_pedido")
        if not ultimo_pedido or not ultimo_pedido.get("itens"):
            return "Nao encontrei um pedido confirmado para repetir."

        sessao.pedido.itens = [
            ItemPedido(
                produto_id=item["produto_id"],
                quantidade=item["quantidade"],
                possui_vasilhame=item["possui_vasilhame"],
            )
            for item in ultimo_pedido["itens"]
        ]
        sessao.pedido.endereco = (
            memoria.get("endereco_padrao") or ultimo_pedido.get("endereco")
        )
        sessao.pedido.forma_pagamento = ultimo_pedido.get("forma_pagamento")
        sessao.pedido.troco_para = None
        sessao.pedido.troco_definido = (
            sessao.pedido.forma_pagamento is None
            or _normalizar_sem_acentos(sessao.pedido.forma_pagamento)
            != "dinheiro"
        )
        return (
            "Copiei os itens do ultimo pedido confirmado. Confira o resumo "
            "e informe novamente o troco se for pagar em dinheiro.\n"
            + sessao._resumo(self.catalogo)
        )

    def _confirmar(
        self,
        cliente_id: str,
        sessao: SessaoAtendimento,
        mensagem: str,
        registrar_mensagem: bool = True,
    ) -> str:
        if registrar_mensagem:
            sessao.registrar_mensagem_cliente(mensagem)
        erro = sessao.validar_confirmacao(self.catalogo)
        if erro:
            sessao.registrar_resposta(erro)
            return erro

        pedido = sessao.pedido_com_status("confirmado")
        pedido_id = self.persistencia.salvar_pedido(
            cliente_id, pedido, self.catalogo
        )
        total = pedido.calcular_total(self.catalogo)
        resposta = f"Pedido #{pedido_id} confirmado. Total: R$ {total:.2f}."
        sessao.registrar_resposta(resposta)
        del self._sessoes[cliente_id]
        return resposta

    def _cancelar(
        self,
        cliente_id: str,
        sessao: SessaoAtendimento,
        mensagem: str,
        registrar_mensagem: bool = True,
    ) -> str:
        if registrar_mensagem:
            sessao.registrar_mensagem_cliente(mensagem)
        pedido = sessao.pedido_com_status("cancelado")
        pedido_id = self.persistencia.salvar_pedido(
            cliente_id, pedido, self.catalogo
        )
        resposta = f"Pedido #{pedido_id} cancelado e registrado."
        sessao.registrar_resposta(resposta)
        del self._sessoes[cliente_id]
        return resposta


def formatar_pedidos_salvos(pedidos: list[dict[str, object]]) -> str:
    if not pedidos:
        return "Nenhum pedido salvo."
    linhas = ["Pedidos salvos:"]
    for pedido in pedidos:
        criado_em = pedido["criado_em"]
        linhas.append(
            f"- #{pedido['id']} | cliente {pedido['cliente_id']} | "
            f"{pedido['status']} | R$ {Decimal(pedido['total']):.2f} | "
            f"{criado_em}"
        )
    return "\n".join(linhas)
