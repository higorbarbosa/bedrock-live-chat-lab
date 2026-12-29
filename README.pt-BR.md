# Hands-on | Chat em tempo real com Amazon Bedrock ConverseStream e WebSockets no API Gateway

[English](README.md) · **Português (Brasil)**

Quando você faz uma pergunta em um chat, dá para começar a ler assim que aparece a primeira linha. Às vezes, logo ali você já percebe que quer mudar o pedido. O que acontece se você clicar em **Stop generating** enquanto o modelo ainda escreve?

Neste lab, a resposta percorre dois trechos. O Amazon Bedrock entrega partes do texto à aplicação, que decide quando repassá-las ao navegador. Com um WebSocket, o navegador também pode enviar um pedido de cancelamento pela mesma conexão.

**Intermediário · 30–45 min · us-east-1**

## O caso de uso

Imagine que você trabalha em um site de viagens. Um cliente pede um roteiro de uma semana pela Itália e só depois lembra de avisar que vai viajar com duas crianças. O assistente **Wayline** precisa adaptar o passeio sem perguntar pelas cidades de novo. Se o cliente interromper um rascunho, a próxima resposta deve levar em conta apenas as trocas concluídas.

Você vai colocar o chat no ar, medir quando chega o primeiro trecho de texto, interromper uma resposta e conferir o que a aplicação recupera após uma reconexão. Este repositório contém o lab completo. Os roteiros são exemplos sem consulta a horários reais.

## Arquitetura e fluxo das mensagens

![Acompanhe a solicitação do navegador até o Nova Lite e o caminho de volta.](architecture/chat-pt.png)

*Acompanhe a solicitação do navegador até o Nova Lite e o caminho de volta.* · [SVG editável](architecture/chat-pt.svg)

1. **Login.** O Amplify Hosting entrega a página estática. O navegador autentica o usuário no Amazon Cognito e mantém o token de acesso em memória.

2. **Conexão.** A API HTTP valida o JWT em `POST /ticket`. O navegador abre o WebSocket com o tíquete de uso único recebido. O token de acesso fica fora da URL do socket.

3. **Roteamento.** O API Gateway invoca a função Router. Em `$connect`, ela verifica a origem e consome o tíquete, válido por 45 segundos. Nas mensagens seguintes, a ação determina a rota.

4. **Estado compartilhado.** As duas funções usam o DynamoDB. O ID da conexão indica para onde enviar o texto. O usuário autenticado e o ID da sessão identificam a conversa. Cada geração tem seu próprio ID de requisição.

5. **Execução.** A Router invoca a Worker de forma assíncrona. Assim, uma nova execução da Router pode tratar um evento `cancel` enquanto a Worker lê a resposta.

6. **Geração.** A Worker envia até três trocas completas anteriores e a pergunta atual ao Nova Lite por meio de um perfil de inferência dos EUA. O modo protegido adiciona uma verificação síncrona de palavras.

7. **Entrega.** A Worker chama `PostToConnection` na API de gerenciamento do API Gateway. O navegador trata o evento `start`, as mensagens `delta` numeradas e o evento final `end`.

8. **Observabilidade.** Compare métricas do Lambda, rastros amostrados e logs da Worker com o relógio do navegador. Cada um mede um trecho diferente.

<details><summary>Sequência de mensagens</summary>

```mermaid
sequenceDiagram
    participant UI as Wayline
    participant API as API Gateway
    participant R as Router
    participant W as Worker
    participant B as Bedrock
    UI->>API: POST /ticket (JWT)
    API->>R: POST /ticket
    R-->>API: ticket
    API-->>UI: ticket
    UI->>API: WebSocket
    API->>R: $connect
    UI->>API: sendMessage
    API->>R: sendMessage
    R-)W: Invoke (Event)
    W->>B: ConverseStream
    loop delta
        B-->>W: contentBlockDelta
        W->>API: PostToConnection
        API-->>UI: delta
    end
    W->>API: end
    API-->>UI: end
```

</details>

## Pré-requisitos

- Uma conta AWS de testes em **US East (N. Virginia)** com CloudShell, Git, Python 3 e Boto3. Use o ambiente padrão do CloudShell. Você pode começar do zero, sem instalar nada na sua máquina.

- Permissões para criar e excluir os recursos do [template](code/stack.py), passar funções IAM, publicar no Amplify, administrar o usuário do lab e invocar o Amazon Nova Lite via `us.amazon.nova-lite-v1:0`. Confira se a organização permite inferência entre regiões dos EUA.

- Um navegador que permita WebSockets. Use dados fictícios e uma senha exclusiva e descartável. A página de login fica pública enquanto a stack existir.

**Custo.** Tokens, verificações do guardrail, hospedagem, minutos e mensagens do WebSocket, Lambda, DynamoDB e monitoramento podem gerar cobranças. Consulte os preços do [Bedrock](https://aws.amazon.com/bedrock/pricing/) e do [Amplify](https://aws.amazon.com/amplify/pricing/). A stack não tem limite automático de gastos. Exclua os recursos após os testes.

## Mão na massa

### 1. Crie a infraestrutura

#### Conhecendo a estrutura do projeto

📂 **bedrock-live-chat-lab/**<br>
├─ 📄 [`code/stack.py`](code/stack.py) — define as duas APIs<br>
├─ 📄 [`code/chat.py`](code/chat.py) — transmite respostas<br>
└─ 📄 [`lab.py`](lab.py) — implanta e publica o chat

☁️ **O que será criado** · `lab.py create` — O Cognito cuida do login. O API Gateway oferece rotas HTTP e WebSocket, a Lambda transmite texto e o DynamoDB guarda o estado. A etapa host publica a interface no Amplify.

Entre no console da AWS, selecione **N. Virginia** e abra o **CloudShell** na barra superior. Aguarde o terminal ficar disponível e execute os comandos abaixo.

```bash
git clone https://github.com/higorbarbosa/bedrock-live-chat-lab.git
cd bedrock-live-chat-lab
ls -1
```

Confira se a listagem inclui `code`. Se faltar, confira a pasta com `pwd` antes de continuar.

```bash
python3 lab.py create
```

O CloudFormation cria uma stack chamada `trip-xxxxxxxx`. Preserve o arquivo oculto `.live.json` até a limpeza. Ele identifica a stack usada pelos comandos. Se o terminal fechar, volte a esta pasta e execute `python3 lab.py status`.

![O inventário termina com 30 recursos. UPDATE_COMPLETE indica um ajuste durante os testes. Na primeira implantação, você verá CREATE_COMPLETE.](images/stack.png)

*O inventário termina com 30 recursos. UPDATE_COMPLETE indica um ajuste durante os testes. Na primeira implantação, você verá CREATE_COMPLETE.*

### 2. Acompanhe uma mensagem no API Gateway

```bash
python3 lab.py routes
```

![A API de tíquetes verifica o token. As rotas do WebSocket compartilham uma integração Lambda.](images/routes.png)

*A API de tíquetes verifica o token. As rotas do WebSocket compartilham uma integração Lambda.*

Em outra aba, abra **API Gateway → APIs**. Procure os dois nomes com o prefixo da sua stack. A API com o sufixo `-tickets` recebe a requisição HTTP antes de o navegador abrir a conexão persistente.

![A coluna Protocol diferencia os dois endpoints.](images/apis.png)

*A coluna Protocol diferencia os dois endpoints.*

Selecione a API **WebSocket** e abra **Routes → $connect**. Por que aparece `NONE` no terminal? A rota não usa um autorizador do API Gateway. A própria integração rejeita tíquetes ausentes, expirados ou já usados. Consulte a função [router](code/chat.py) antes de alterar o acesso.

![A integração precisa validar o tíquete para aceitar a conexão.](images/connect.png)

*A integração precisa validar o tíquete para aceitar a conexão.*

Escolha **sendMessage → Integration request**. Quando o navegador envia um JSON com `"action": "sendMessage"`, a expressão `$request.body.action` seleciona essa rota. A integração proxy entrega o evento à Router.

![O link Lambda function abre a função que recebe a solicitação.](images/integration.png)

*O link Lambda function abre a função que recebe a solicitação.*

![A Router recebe os eventos do API Gateway e delega a geração à Worker.](images/router.png)

*A Router recebe os eventos do API Gateway e delega a geração à Worker.*

### 3. Publique a aplicação e entre no chat

No CloudShell, execute o primeiro comando sozinho. Quando o terminal pedir a senha, digite pelo menos 16 caracteres com letras maiúsculas e minúsculas, um número e um símbolo. A senha fica oculta. Aguarde `traveler CONFIRMED`.

```bash
python3 lab.py user
```

```bash
python3 lab.py host
```

![Quando o Amplify exibir SUCCEED, abra a URL gerada na sua implantação.](images/host.png)

*Quando o Amplify exibir SUCCEED, abra a URL gerada na sua implantação.*

![Entre com traveler e a senha que acabou de criar. O cadastro público está desativado.](images/login.png)

*Entre com traveler e a senha que acabou de criar. O cadastro público está desativado.*

![Procure o ID da conexão, o ID da sessão e o histórico com zero mensagens.](images/ready.png)

*Procure o ID da conexão, o ID da sessão e o histórico com zero mensagens.*

### 4. Meça quando dá para começar a ler

Em **Response mode**, selecione **Buffered** e clique em **Compare three response modes**. Apesar do nome, o atalho envia uma única pergunta no modo selecionado. Ele pede três sugestões de passeios de trem saindo de Roma.

![O WebSocket já está aberto e o navegador ainda aguarda o texto.](images/waiting.png)

*O WebSocket já está aberto e o navegador ainda aguarda o texto.*

![Na primeira chamada após a atualização, o texto chegou em 2.436 ms. A tela registrou o início da Worker em 1.877 ms.](images/warmup.png)

*Na primeira chamada após a atualização, o texto chegou em 2.436 ms. A tela registrou o início da Worker em 1.877 ms.*

Separe essa primeira execução. Clique em **New chat** antes de cada uma das três rodadas seguintes. Selecione o modo indicado, use o mesmo atalho e aguarde **complete**. Confira se **History sent** está zerado em cada rodada. Assim você mantém a pergunta e o contexto constantes e reutiliza a conexão.

![Buffered usa Converse. Todo o texto chega em uma mensagem.](images/buffer.png)

*Buffered usa Converse. Todo o texto chega em uma mensagem.*

![WebSocket streaming usa ConverseStream. O primeiro dos três blocos chega em 719 ms.](images/stream.png)

*WebSocket streaming usa ConverseStream. O primeiro dos três blocos chega em 719 ms.*

![Stream + Guardrail avalia o conteúdo de forma síncrona antes de liberar o texto.](images/guard.png)

*Stream + Guardrail avalia o conteúdo de forma síncrona antes de liberar o texto.*

| Modo | Primeiro texto (ms) | Total (ms) | Blocos | Tokens de entrada / saída |
|---|---:|---:|---:|---:|
| Buffered | 921 | 957 | 1 | 53 / 47 |
| WebSocket streaming | 719 | 1073 | 3 | 53 / 57 |
| Stream + Guardrail | 1792 | 1856 | 2 | 53 / 54 |

Com streaming, a leitura começou **202 ms antes**, mas a resposta terminou **116 ms depois**. As três chamadas usaram o mesmo WebSocket. O que muda é como a Worker recebe e libera o texto. A execução protegida também usou um filtro de palavras. Uma amostra por modo, com respostas de tamanhos diferentes, não permite generalizar o ganho nem isolar o custo da moderação.

[O navegador](web/app.js) inicia o cronômetro logo antes do envio. **First text** marca o primeiro evento de texto recebido pela interface. **Total time** termina no evento final. A medida aproxima o TTFT percebido pelo usuário e exclui o login. Ela não mede a renderização da tela nem a latência isolada do modelo. A Worker envia o primeiro texto assim que chega, agrupa os próximos trechos em intervalos de aproximadamente 160 ms conforme chegam eventos e envia o restante no fim. Um bloco pode conter vários tokens.

### 5. Acione o guardrail

Abra uma nova conversa, mantenha **Stream + Guardrail** e envie **Plan a visit to ORBITBAN.** A stack inclui essa palavra inventada em um guardrail na versão DRAFT. A Worker usa `streamProcessingMode` com o valor `sync` apenas nesse modo.

![O único bloco traz a mensagem de bloqueio configurada. O status é blocked e os contadores de tokens indicam zero.](images/blocked.png)

*O único bloco traz a mensagem de bloqueio configurada. O status é blocked e os contadores de tokens indicam zero.*

### 6. Recupere uma conversa

Escolha **New chat → WebSocket streaming → Seven days in Italy**. Aguarde a conclusão do roteiro.

![A primeira pergunta menciona Roma, Florença e Veneza.](images/italy.png)

*A primeira pergunta menciona Roma, Florença e Veneza.*

Na mesma conversa, digite **Adapt that same itinerary for two children aged 5 and 8. Keep the same cities and suggest one activity per city.**

![A segunda pergunta omite os nomes das cidades de propósito.](images/follow.png)

*A segunda pergunta omite os nomes das cidades de propósito.*

Pressione **Enter**. Observe **History sent** e os tokens de entrada. A Worker recuperou a pergunta e a resposta anteriores do DynamoDB e incluiu ambas na chamada.

![Uma troca anterior entrou no contexto. Com a nova pergunta e o histórico, a entrada passou de 55 para 226 tokens.](images/family.png)

*Uma troca anterior entrou no contexto. Com a nova pergunta e o histórico, a entrada passou de 55 para 226 tokens.*

Anote os dois IDs e clique em **Reconnect** no cabeçalho. Um novo tíquete abre outra conexão. O ID da sessão continua armazenado na aba. Confira as quatro mensagens na linha do tempo. Os cartões de tempo ainda mostram a última geração.

![A conexão mudou. A mesma sessão recuperou duas perguntas e duas respostas.](images/reconnect.png)

*A conexão mudou. A mesma sessão recuperou duas perguntas e duas respostas.*

### 7. Interrompa uma resposta em andamento

Clique em **New chat** e mantenha **WebSocket streaming**. Envie o pedido mais longo abaixo. Assim que aparecer texto, clique em **Stop generating**. Se a resposta terminar antes, repita em uma nova conversa.

> Write a detailed 14-day itinerary in Italy with 3 sentences for each day. Include meals, transport and sightseeing.

![O cancelamento foi solicitado em 774 ms. Outro bloco chegou em 914 ms antes da confirmação em 1.180 ms.](images/cancel.png)

*O cancelamento foi solicitado em 774 ms. Outro bloco chegou em 914 ms antes da confirmação em 1.180 ms.*

A Router marca a tarefa em andamento como cancelada. A Worker consulta a tarefa e a conexão antes de repassar mais texto e fecha o fluxo ao sair. O cancelamento é cooperativo. Dados em trânsito ainda podem chegar e a ausência de métricas de uso não permite deduzir a cobrança.

Clique novamente em **Reconnect**. Quantas mensagens voltaram?

![Zero mensagens. O rascunho cancelado apareceu na tela e ficou fora do histórico salvo.](images/empty.png)

*Zero mensagens. O rascunho cancelado apareceu na tela e ficou fora do histórico salvo.*

### 8. Recupere-se de uma interrupção durante a geração

Selecione **Interrupt after 5 chunks** e cole o mesmo pedido de 14 dias. Pressione **Enter** e aguarde a interrupção automática. Se a resposta couber em menos de cinco blocos, peça mais detalhes.

![A falha fica habilitada enquanto esse modo estiver selecionado.](images/fault.png)

*A falha fica habilitada enquanto esse modo estiver selecionado.*

![Três blocos chegaram. O tempo total ainda está em aberto.](images/partial.png)

*Três blocos chegaram. O tempo total ainda está em aberto.*

![A Worker parou após cinco blocos. O navegador mantém o texto parcial visível.](images/interrupted.png)

*A Worker parou após cinco blocos. O navegador mantém o texto parcial visível.*

A [Worker](code/chat.py) encerra a execução de propósito. Isso simula a experiência de uma interrupção sem provocar um erro no serviço da AWS. Uma exceção real segue o caminho de erro. Volte para **WebSocket streaming** e clique em **Regenerate** antes de reconectar.

![Uma nova requisição começa com a pergunta original e zero trocas anteriores.](images/retry.png)

*Uma nova requisição começa com a pergunta original e zero trocas anteriores.*

![A nova geração recomeçou do início e terminou em nove blocos.](images/complete.png)

*A nova geração recomeçou do início e terminou em nove blocos.*

### 9. Investigue o resultado na AWS

Volte ao CloudShell e examine a tabela. O comando mostra tipos de registro, expiração, estados das tarefas e contagens de mensagens sem exibir as conversas.

```bash
python3 lab.py state
```

![Procure as tarefas cancelled e interrupted. As mensagens ficam nos itens history. As linhas variam conforme os testes.](images/state.png)

*Procure as tarefas cancelled e interrupted. As mensagens ficam nos itens history. As linhas variam conforme os testes.*

A aplicação ignora itens expirados na leitura. A validade da conexão na tabela e a do histórico são de uma hora a partir da respectiva gravação. O TTL do DynamoDB remove os itens expirados de forma assíncrona. **New chat** cria outra chave de sessão e deixa o histórico anterior expirar.

```bash
python3 lab.py logs | tail -9
```

![Na comparação com streaming, o primeiro texto levou 377 ms dentro da Worker e 719 ms no navegador.](images/logs.png)

*Na comparação com streaming, o primeiro texto levou 377 ms dentro da Worker e 719 ms no navegador.*

A Worker mede o tempo até começar a enviar o primeiro bloco. Os 342 ms adicionais incluem roteamento, invocação e entrega. Só com esses dois relógios é impossível atribuir um tempo exato a cada etapa. Se os logs estiverem vazios, aguarde a ingestão e tente novamente.

Abra **CloudWatch → Dashboards**, escolha o painel com o nome da stack e selecione **1h**. Compare Router e Worker. Uma reconexão gera trabalho na Router mesmo sem chamar o modelo. Uma interrupção tratada pode aparecer como uma invocação Lambda bem-sucedida. Confira também o status da aplicação.

![Invocações, erros e duração média das duas funções. As métricas podem demorar a aparecer.](images/dashboard.png)

*Invocações, erros e duração média das duas funções. As métricas podem demorar a aparecer.*

Para explorar uma requisição amostrada, abra **CloudWatch → X-Ray traces → Traces** e filtre pelo nome da Worker. O rastreamento ativo do Lambda cobre a execução da função. Use a linha do tempo do navegador para ver a chegada das mensagens.

### 10. Remova os recursos

Saia do Wayline. Na pasta original do CloudShell, execute os comandos e aguarde **DELETE_COMPLETE**. O primeiro aguarda a exclusão. O segundo consulta a stack pelo ID original.

```bash
python3 lab.py delete
python3 lab.py verify
```

![A stack e seus recursos foram excluídos. A captura mostra as primeiras linhas da verificação.](images/clean.png)

*A stack e seus recursos foram excluídos. A captura mostra as primeiras linhas da verificação.*

Se a exclusão falhar, consulte **CloudFormation → Events** antes de tentar novamente. Guarde o inventário até concluir a limpeza. Para repetir o lab, use uma nova cópia em outra pasta. Métricas e rastros expiram conforme a retenção da AWS.

## Solução de problemas

- **Connected sem IDs.** Confira os logs da Router e a URL do estágio. Router e Worker precisam de `execute-api:ManageConnections` para enviar mensagens pelo estágio implantado.

- **Offline ou tíquete recusado.** Abra a URL exata do Amplify, entre novamente e confira o autorizador JWT da API HTTP. Evite compartilhar URLs com tíquetes ou tokens.

- **AccessDeniedException.** Confira a função IAM da Worker, o perfil de inferência dos EUA e as políticas da organização para as regiões de destino. No modo protegido, verifique também `bedrock:ApplyGuardrail`.

## Dicas para o exame · AIP-C01 · Skill 2.4.2

- Escolha **ConverseStream** quando precisar de uma interface comum de mensagens entre modelos compatíveis. **InvokeModelWithResponseStream** usa formatos específicos de cada modelo.

- **SSE** atende bem quando o servidor envia atualizações em uma direção. Aqui o navegador também envia comandos de cancelamento pelo mesmo canal, o que favorece **WebSockets**.

- Reconectar permite recuperar mensagens salvas. A geração não continua de um token arbitrário. Uma nova tentativa inicia outra inferência e pode gerar custos adicionais.

## Resumo

O viajante conseguiu começar a ler antes, mudar os planos e recuperar a conversa. Para isso, combinamos a geração em streaming, um canal que aceita comandos durante a resposta e um histórico que só guarda trocas completas. O exemplo pressupõe um cliente ativo por sessão. Em produção, limite consumo e concorrência por usuário, versione o guardrail e aplique as políticas obrigatórias no servidor.

## Referências

[ConverseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html) · [WebSocket callbacks](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-websocket-api-connection-callback.html) · [JWT](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-jwt-authorizer.html) · [Guardrails](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_GuardrailStreamConfiguration.html) · [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/)
