"""Persistencia PostgreSQL do catalogo e dos pedidos."""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from src.catalogo import Catalogo, DadosCatalogo, Produto
from src.pedido import Pedido

STATUS_PEDIDO_PERMITIDOS = {
    "confirmado",
    "saiu_para_entrega",
    "entregue",
    "cancelado",
}

ESQUEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS clientes (
        cliente_id TEXT PRIMARY KEY,
        endereco_padrao TEXT,
        criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    """
    ALTER TABLE clientes
    ADD COLUMN IF NOT EXISTS endereco_padrao TEXT
    """,
    """
    CREATE TABLE IF NOT EXISTS produtos (
        id TEXT PRIMARY KEY,
        nome TEXT NOT NULL,
        categoria TEXT NOT NULL CHECK (categoria IN ('gas', 'agua')),
        preco_refil NUMERIC(10, 2) NOT NULL CHECK (preco_refil >= 0),
        preco_vasilhame NUMERIC(10, 2)
            CHECK (preco_vasilhame IS NULL OR preco_vasilhame >= 0),
        ativo BOOLEAN NOT NULL DEFAULT TRUE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS regras_comerciais (
        id SMALLINT PRIMARY KEY CHECK (id = 1),
        taxa_entrega_padrao NUMERIC(10, 2) NOT NULL
            CHECK (taxa_entrega_padrao >= 0),
        desconto_combo_percentual NUMERIC(5, 2) NOT NULL
            CHECK (desconto_combo_percentual BETWEEN 0 AND 100)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bairros_entrega (
        nome_bairro TEXT PRIMARY KEY,
        taxa_entrega NUMERIC(10, 2) NOT NULL DEFAULT 0
            CHECK (taxa_entrega >= 0),
        ativo BOOLEAN NOT NULL DEFAULT TRUE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pedidos (
        id BIGSERIAL PRIMARY KEY,
        cliente_id TEXT NOT NULL REFERENCES clientes(cliente_id),
        endereco TEXT,
        forma_pagamento TEXT,
        troco_para NUMERIC(10, 2)
            CHECK (troco_para IS NULL OR troco_para >= 0),
        status TEXT NOT NULL CHECK (
            status IN (
                'confirmado',
                'saiu_para_entrega',
                'entregue',
                'cancelado'
            )
        ),
        subtotal NUMERIC(10, 2) NOT NULL CHECK (subtotal >= 0),
        desconto NUMERIC(10, 2) NOT NULL CHECK (desconto >= 0),
        taxa_entrega NUMERIC(10, 2) NOT NULL CHECK (taxa_entrega >= 0),
        total NUMERIC(10, 2) NOT NULL CHECK (total >= 0),
        criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    """
    ALTER TABLE pedidos
    ADD COLUMN IF NOT EXISTS troco_para NUMERIC(10, 2)
        CHECK (troco_para IS NULL OR troco_para >= 0)
    """,
    """
    ALTER TABLE pedidos
    DROP CONSTRAINT IF EXISTS pedidos_status_check
    """,
    """
    ALTER TABLE pedidos
    ADD CONSTRAINT pedidos_status_check CHECK (
        status IN (
            'confirmado',
            'saiu_para_entrega',
            'entregue',
            'cancelado'
        )
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS itens_pedido (
        id BIGSERIAL PRIMARY KEY,
        pedido_id BIGINT NOT NULL REFERENCES pedidos(id) ON DELETE CASCADE,
        produto_id TEXT NOT NULL REFERENCES produtos(id),
        quantidade INTEGER NOT NULL CHECK (quantidade > 0),
        possui_vasilhame BOOLEAN,
        preco_unitario NUMERIC(10, 2) NOT NULL CHECK (preco_unitario >= 0),
        subtotal NUMERIC(10, 2) NOT NULL CHECK (subtotal >= 0)
    )
    """,
    """
    ALTER TABLE itens_pedido
    ALTER COLUMN possui_vasilhame DROP NOT NULL
    """,
)


class Database:
    def __init__(self, dsn: str | None = None) -> None:
        raiz_projeto = Path(__file__).resolve().parent.parent
        load_dotenv(raiz_projeto / ".env")
        dsn_configurada = dsn or os.getenv("DATABASE_URL")
        if not dsn_configurada:
            raise RuntimeError(
                "DATABASE_URL nao configurada. Defina-a no arquivo .env."
            )
        self.dsn: str = dsn_configurada

    def _conectar(self) -> Any:
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.dsn, row_factory=dict_row)

    def criar_tabelas(self) -> None:
        with self._conectar() as conexao:
            for comando in ESQUEMA_SQL:
                conexao.execute(comando)

    def semear_catalogo(self, catalogo: Catalogo) -> None:
        """Sincroniza vasilhames e frete sem sobrescrever outros precos editados."""
        with self._conectar() as conexao:
            for produto in catalogo.listar_produtos():
                conexao.execute(
                    """
                    INSERT INTO produtos
                        (id, nome, categoria, preco_refil, preco_vasilhame)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE
                    SET preco_vasilhame = EXCLUDED.preco_vasilhame
                    """,
                    (
                        produto.id,
                        produto.nome,
                        produto.categoria,
                        produto.preco_refil,
                        produto.preco_vasilhame,
                    ),
                )
            conexao.execute(
                """
                INSERT INTO regras_comerciais
                    (id, taxa_entrega_padrao, desconto_combo_percentual)
                VALUES (1, %s, %s)
                ON CONFLICT (id) DO UPDATE
                SET taxa_entrega_padrao = EXCLUDED.taxa_entrega_padrao
                """,
                (
                    catalogo.taxa_entrega_padrao,
                    catalogo.desconto_combo_percentual,
                ),
            )

    def carregar_catalogo(self) -> DadosCatalogo:
        with self._conectar() as conexao:
            linhas_produtos = conexao.execute(
                """
                SELECT id, nome, categoria, preco_refil, preco_vasilhame
                FROM produtos
                WHERE ativo = TRUE
                ORDER BY id
                """
            ).fetchall()
            regras = conexao.execute(
                """
                SELECT taxa_entrega_padrao, desconto_combo_percentual
                FROM regras_comerciais
                WHERE id = 1
                """
            ).fetchone()

        if not linhas_produtos or regras is None:
            raise RuntimeError(
                "Catalogo PostgreSQL vazio. Crie as tabelas e semeie o catalogo."
            )

        produtos = {
            linha["id"]: Produto(
                id=linha["id"],
                nome=linha["nome"],
                categoria=linha["categoria"],
                preco_refil=Decimal(linha["preco_refil"]),
                preco_vasilhame=(
                    Decimal(linha["preco_vasilhame"])
                    if linha["preco_vasilhame"] is not None
                    else None
                ),
            )
            for linha in linhas_produtos
        }
        return DadosCatalogo(
            produtos=produtos,
            taxa_entrega_padrao=Decimal(regras["taxa_entrega_padrao"]),
            desconto_combo_percentual=Decimal(
                regras["desconto_combo_percentual"]
            ),
        )

    def salvar_pedido(
        self, cliente_id: str, pedido: Pedido, catalogo: Catalogo
    ) -> int:
        if pedido.status not in {"confirmado", "cancelado"}:
            raise ValueError(
                "Somente pedidos confirmados ou cancelados podem ser salvos."
            )
        if pedido.status == "confirmado" and (
            not pedido.endereco or not pedido.forma_pagamento or not pedido.itens
        ):
            raise ValueError(
                "Pedido confirmado exige itens, endereco e forma de pagamento."
            )
        if pedido.status == "confirmado" and any(
            catalogo.obter_produto(item.produto_id).preco_vasilhame is not None
            and item.possui_vasilhame is None
            for item in pedido.itens
        ):
            raise ValueError(
                "Pedido confirmado exige confirmar os vasilhames dos itens."
            )

        subtotal = pedido.calcular_subtotal(catalogo)
        desconto = pedido.calcular_desconto(catalogo)
        taxa_entrega = (
            catalogo.taxa_entrega_padrao if pedido.itens else Decimal("0.00")
        )
        total = pedido.calcular_total(catalogo)
        pagamento_dinheiro = (
            pedido.forma_pagamento is not None
            and pedido.forma_pagamento.casefold() == "dinheiro"
        )
        if pedido.status == "confirmado" and pagamento_dinheiro:
            if not pedido.troco_definido:
                raise ValueError(
                    "Pedido em dinheiro exige informar troco ou confirmar sem troco."
                )
            if pedido.troco_para is not None and pedido.troco_para < total:
                raise ValueError("O valor informado para troco deve cobrir o total.")
        elif pedido.troco_para is not None and not pagamento_dinheiro:
            raise ValueError("Troco para so pode ser informado para pagamento em dinheiro.")

        with self._conectar() as conexao:
            conexao.execute(
                """
                INSERT INTO clientes (cliente_id)
                VALUES (%s)
                ON CONFLICT (cliente_id) DO NOTHING
                """,
                (cliente_id,),
            )
            registro = conexao.execute(
                """
                INSERT INTO pedidos
                    (cliente_id, endereco, forma_pagamento, troco_para, status,
                     subtotal, desconto, taxa_entrega, total)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    cliente_id,
                    pedido.endereco,
                    pedido.forma_pagamento,
                    pedido.troco_para,
                    pedido.status,
                    subtotal,
                    desconto,
                    taxa_entrega,
                    total,
                ),
            ).fetchone()
            pedido_id = registro["id"]

            if pedido.status == "confirmado" and pedido.endereco:
                conexao.execute(
                    """
                    UPDATE clientes
                    SET endereco_padrao = %s
                    WHERE cliente_id = %s
                    """,
                    (pedido.endereco, cliente_id),
                )

            for item in pedido.itens:
                total_item = item.calcular_subtotal(catalogo)
                conexao.execute(
                    """
                    INSERT INTO itens_pedido
                        (pedido_id, produto_id, quantidade, possui_vasilhame,
                         preco_unitario, subtotal)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        pedido_id,
                        item.produto_id,
                        item.quantidade,
                        item.possui_vasilhame,
                        total_item / item.quantidade,
                        total_item,
                    ),
                )

        return pedido_id

    def listar_pedidos(
        self, status: str | None = None, limite: int = 50
    ) -> list[dict[str, Any]]:
        if limite <= 0:
            raise ValueError("O limite deve ser maior que zero.")
        if status is not None and status not in STATUS_PEDIDO_PERMITIDOS:
            raise ValueError("Status de pedido invalido.")
        with self._conectar() as conexao:
            filtro_status = "WHERE status = %s" if status else ""
            parametros = (status, limite) if status else (limite,)
            pedidos = conexao.execute(
                f"""
                SELECT id, cliente_id, endereco, forma_pagamento, troco_para,
                       total, status, criado_em
                FROM pedidos
                {filtro_status}
                ORDER BY criado_em DESC, id DESC
                LIMIT %s
                """,
                parametros,
            ).fetchall()

            if not pedidos:
                return []

            itens_por_pedido: dict[int, list[dict[str, Any]]] = {
                pedido["id"]: [] for pedido in pedidos
            }
            itens = conexao.execute(
                """
                SELECT ip.pedido_id, p.nome, ip.quantidade, ip.subtotal
                FROM itens_pedido AS ip
                JOIN produtos AS p ON p.id = ip.produto_id
                WHERE ip.pedido_id = ANY(%s)
                ORDER BY ip.pedido_id, ip.id
                """,
                (list(itens_por_pedido),),
            ).fetchall()
            for item in itens:
                itens_por_pedido[item["pedido_id"]].append(
                    {
                        "nome": item["nome"],
                        "quantidade": item["quantidade"],
                        "subtotal": item["subtotal"],
                    }
                )

        for pedido in pedidos:
            pedido["telefone"] = pedido["cliente_id"]
            pedido["itens"] = itens_por_pedido[pedido["id"]]
        return pedidos

    def atualizar_status_pedido(
        self, pedido_id: int, novo_status: str
    ) -> dict[str, Any] | None:
        if novo_status not in STATUS_PEDIDO_PERMITIDOS:
            raise ValueError("Status de pedido invalido.")

        with self._conectar() as conexao:
            pedido = conexao.execute(
                """
                UPDATE pedidos
                SET status = %s
                WHERE id = %s
                RETURNING id, cliente_id, endereco, forma_pagamento,
                          troco_para, total, status, criado_em
                """,
                (novo_status, pedido_id),
            ).fetchone()
            if pedido is None:
                return None

            pedido["itens"] = conexao.execute(
                """
                SELECT p.nome, ip.quantidade, ip.subtotal
                FROM itens_pedido AS ip
                JOIN produtos AS p ON p.id = ip.produto_id
                WHERE ip.pedido_id = %s
                ORDER BY ip.id
                """,
                (pedido_id,),
            ).fetchall()
            pedido["telefone"] = pedido["cliente_id"]
            return pedido

    def resumo_pedidos_hoje(self) -> dict[str, Any]:
        with self._conectar() as conexao:
            resumo = conexao.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'confirmado') AS confirmados,
                    COUNT(*) FILTER (
                        WHERE status = 'saiu_para_entrega'
                    ) AS saiu_para_entrega,
                    COUNT(*) FILTER (WHERE status = 'entregue') AS entregues,
                    COUNT(*) FILTER (WHERE status = 'cancelado') AS cancelados,
                    COALESCE(
                        SUM(total) FILTER (
                            WHERE status <> 'cancelado'
                              AND criado_em >= CURRENT_DATE
                              AND criado_em < CURRENT_DATE + INTERVAL '1 day'
                        ),
                        0
                    ) AS faturamento_dia
                FROM pedidos
                """
            ).fetchone()
        return resumo

    def buscar_memoria_cliente(self, cliente_id: str) -> dict[str, Any] | None:
        with self._conectar() as conexao:
            cliente = conexao.execute(
                """
                SELECT endereco_padrao
                FROM clientes
                WHERE cliente_id = %s
                """,
                (cliente_id,),
            ).fetchone()
            if cliente is None:
                return None

            ultimo_pedido = conexao.execute(
                """
                SELECT id, endereco, forma_pagamento, troco_para, criado_em
                FROM pedidos
                WHERE cliente_id = %s AND status = 'confirmado'
                ORDER BY criado_em DESC, id DESC
                LIMIT 1
                """,
                (cliente_id,),
            ).fetchone()

            if ultimo_pedido is not None:
                ultimo_pedido["itens"] = conexao.execute(
                    """
                    SELECT produto_id, quantidade, possui_vasilhame
                    FROM itens_pedido
                    WHERE pedido_id = %s
                    ORDER BY id
                    """,
                    (ultimo_pedido["id"],),
                ).fetchall()

        return {
            "endereco_padrao": (
                cliente["endereco_padrao"]
                or (
                    ultimo_pedido["endereco"]
                    if ultimo_pedido is not None
                    else None
                )
            ),
            "ultimo_pedido": ultimo_pedido,
        }

    def buscar_ultimo_pedido_confirmado(
        self, cliente_id: str
    ) -> dict[str, Any] | None:
        with self._conectar() as conexao:
            return conexao.execute(
                """
                SELECT id, total, status
                FROM pedidos
                WHERE cliente_id = %s AND status = 'confirmado'
                ORDER BY criado_em DESC, id DESC
                LIMIT 1
                """,
                (cliente_id,),
            ).fetchone()
