# Assistente de atendimento para agua e gas

Simulador de terminal com pedidos isolados por cliente, catalogo em JSON,
persistencia PostgreSQL e interpretacao opcional de linguagem natural pela API
Gemini. A integracao com WhatsApp fica para uma etapa futura.

## Requisitos

- Python 3.10 ou superior
- PostgreSQL

No PowerShell, crie e ative um ambiente virtual e instale as dependencias:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Crie um banco PostgreSQL chamado `assistente_agua_gas`, copie `.env.example`
para `.env` e ajuste `DATABASE_URL` com usuario, senha, host e banco corretos:

```powershell
Copy-Item .env.example .env
```

Para ativar a interpretacao em linguagem natural, gere uma chave no Google AI
Studio e defina `GEMINI_API_KEY` no `.env`. O modelo e configuravel por
`GEMINI_MODEL` (padrao: `gemini-3.8-flash`). Sem a chave, os comandos explicitos
continuam funcionando. Quando ativada, a API recebe a mensagem e ate as 20
ultimas falas da sessao, que podem incluir endereco e forma de pagamento; nao
envie dados de cartao ou outras informacoes que nao queira compartilhar com o
Google. Veja a
[documentacao oficial da API Gemini](https://ai.google.dev/api/generate-content).
`GEMINI_TIMEOUT` configura o limite por requisicao em segundos (padrao: `30`).
Respostas HTTP 429/503 e timeouts recebem uma unica nova tentativa apos
1,5 segundo; `GEMINI_FALLBACK_MODEL` pode definir outro modelo a tentar se o
principal falhar. O log `[ERRO GEMINI]` informa o modelo e o timeout usados.

## Executar

```powershell
python main.py
```

Para iniciar a API e abrir o painel em `http://127.0.0.1:8000/painel`:

```powershell
python -m uvicorn api:app --reload
```

O painel atualiza automaticamente a cada 10 segundos e permite acompanhar e
avançar o status dos pedidos. A API e o painel ainda não têm autenticação;
mantenha-os em localhost ou em uma rede privada confiável, sem exposição direta
à internet.

Cada mensagem de atendimento usa o formato `cliente_id: mensagem`. Exemplo:

```text
ana: catalogo
ana: adicionar gas_p13 1 sem_vasilhame
ana: adicionar agua_20l 2
ana: endereco Rua A, 123
ana: pagamento pix
ana: resumo
ana: confirmar
ana: status
status
sair
```

Os clientes podem alternar mensagens: cada identificador mantém um pedido e
historico independentes na memoria. `confirmar` e `cancelar` gravam o pedido e
encerram sua sessao; falhas de persistencia deixam a sessao ativa. `status`
mostra sessoes ativas e os pedidos recentes do banco. `sair` nao grava pedidos
que ainda estejam em andamento. Pelo formato `cliente_id: mensagem`, o cliente
pode enviar `status` para consultar o numero, total e situacao do ultimo pedido
confirmado, mesmo sem uma sessao ativa.

Para gas e agua, informe `com_casco` ou `sem_vasilhame` ao adicionar. Se omitir
a opcao, o atendimento perguntara se ha botijao/galao vazio; essa confirmacao e
necessaria antes de fechar o pedido. O catalogo aplica R$ 180,00 pelo vasilhame
de gas e R$ 30,00 pelo galao de agua quando nao ha recipiente para troca. Para
clientes com historico, a sessao
oferece `usar endereco salvo` e `repetir` (ultimo pedido confirmado). Ao usar
`repetir`, confira os itens e informe novamente o troco caso escolha dinheiro.
Pagamento em dinheiro exige `troco <valor>` (por exemplo,
`pagamento dinheiro troco 150`) ou `sem_troco` antes da confirmacao. O valor
informado e o valor da nota/quantia entregue, nao altera o total do pedido.

Os precos de refil e o desconto de combo em `data/catalogo.json` ainda sao
valores iniciais; a taxa de entrega esta em R$ 0,00 por enquanto. A tabela
`bairros_entrega` e criada vazia, com taxa padrao de R$ 0,00, ate serem
cadastrados os bairros atendidos e seus valores.

## Estrutura e persistencia

- `src/pedido.py`: `ItemPedido` e `Pedido`, com calculos monetarios em `Decimal`.
- `src/catalogo.py`: troca a fonte JSON por PostgreSQL atraves do contrato
  `FonteCatalogo`.
- `src/database.py`: cria as tabelas `clientes`, `produtos`,
  `regras_comerciais`, `bairros_entrega`, `pedidos` e `itens_pedido`, incluindo
  migracoes idempotentes para endereco padrao, troco e status de entrega. O
  pedido e seus itens sao gravados na mesma transacao; chaves estrangeiras e
  restricoes protegem a consistencia.
- `api.py` e `templates/painel.html`: API HTTP e painel responsivo de pedidos
  sem framework front-end.
- `src/hub.py`: gerencia sessoes efemeras e as descarta somente depois de
  persistir a confirmacao ou o cancelamento.
- `main.py`: interface de terminal e consulta de status.

Os valores recebidos do usuario sao enviados ao PostgreSQL por parametros
`%s` do psycopg. Eles nao sao concatenados ao SQL, evitando que texto do usuario
seja interpretado como parte de uma consulta.

O Gemini apenas converte linguagem natural para uma intencao JSON limitada. O
Hub executa os comandos localmente, valida produtos e quantidades e exige os
dados obrigatorios antes de aceitar uma confirmacao; o modelo nao recebe acesso
ao banco nem ferramentas para executar operacoes.

## Testes

```powershell
python -m unittest discover -s tests -v
```
