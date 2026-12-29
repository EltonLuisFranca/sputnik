# 03. Arquitetura

## Três partes, com privilégios diferentes

```
┌───────────────┐  mensagens  ┌──────────────────────────┐  pedido    ┌──────────────┐
│ CARD          │◄───────────►│ CÉREBRO                  │  pontual   │ EXECUTOR     │
│ interface     │ socket local│ áudio, IA, tarefas, rede │───────────►│ ROOT         │
│ usuário comum │             │ usuário comum            │◄───────────│ mínimo, sem  │
└───────────────┘             └───────────┬──────────────┘  resultado │ rede e sem IA│
                                          │                           └──────────────┘
                              ┌───────────┴───────────┐
                              │ servidor de modelos   │  internet
                              │ (Ollama, local)       │  (pesquisa e páginas)
                              └───────────────────────┘
```

- **Card:** só desenha e captura cliques. Não decide nada. Se cair e voltar, pede o estado e se redesenha.
- **Cérebro:** serviço do usuário. É dono do microfone, das tarefas e da conversa. Funciona sem o card aberto.
- **Executor root:** só existe para executar um comando autorizado. Detalhes em `06`.

Por que o cérebro é dono do microfone: a onda, a ativação e a transcrição saem do **mesmo** fluxo de áudio. Dois programas capturando em separado dessincronizam a onda da escuta.

## Mensagens entre card e cérebro

Proposta: socket Unix em `$XDG_RUNTIME_DIR/sputnik/`, com a pasta em permissão `0700`, um objeto JSON por linha, em UTF-8. Pode mudar, desde que o novo contrato fique documentado.

Do cérebro para o card:

```json
{"t":"ola","v":1}
{"t":"estado","estado":"ouvindo","mudo":false}
{"t":"onda","b":[0.12,0.40,0.77],"voz":true}
{"t":"parcial","texto":"pesquisa o preço do"}
{"t":"texto","id":"r1","acrescenta":"O dólar está em "}
{"t":"texto_fim","id":"r1","fontes":[{"titulo":"...","url":"https://..."}]}
{"t":"tarefa","id":"t1","titulo":"Procurar notebooks","situacao":"rodando","passo":"Lendo 3 páginas","progresso":null}
{"t":"confirmar","id":"c1","risco":"root","resumo":"Instalar o htop","detalhe":"pacman -S --needed htop","expira_s":60}
{"t":"confirmar_fim","id":"c1","motivo":"expirou"}
{"t":"erro","texto":"Sem conexão com o Ollama","acao":"Tentar de novo"}
```

Do card para o cérebro:

```json
{"t":"sincronizar"}
{"t":"falar","ligado":true}
{"t":"mudo","ligado":true}
{"t":"pedido","texto":"abre o navegador"}
{"t":"resposta","id":"c1","ok":true}
{"t":"cancelar","id":"t1"}
{"t":"parar"}
{"t":"parar_fala"}
```

Regras:

- `sincronizar` devolve tudo o que o card precisa para se desenhar do zero: estado, tarefas, texto atual e confirmação pendente.
- `parar` larga pedidos, tarefas, confirmações e fala, sem mexer no microfone. `parar_tudo`, do terminal, também o silencia.
- `onda` é descartável. Se o card estiver lento, jogue fora as antigas. As outras mensagens nunca são descartadas.
- `progresso` é `null` quando não se sabe. Não invente porcentagem.
- Mensagem desconhecida é ignorada, com registro no log.
- Uma `resposta` só vale para uma confirmação pendente, uma única vez.
- `v` permite detectar card e cérebro de versões diferentes.

## Caminho de um pedido

1. O áudio vira texto, ou a pessoa digita.
2. O **maestro** (modelo local) recebe a conversa, as ferramentas e a lista de tarefas em andamento.
3. Pedido simples: ele responde ou usa uma ferramenta rápida na hora.
4. Pedido demorado, ou vários num só: cria tarefas, responde logo ("estou procurando") e fica livre para ouvir.
5. Cada tarefa roda em separado, com contexto próprio e só as ferramentas de que precisa.
6. Ao terminar, a tarefa devolve um resultado curto. O maestro decide se fala agora ou espera uma pausa.

O maestro **nunca fica bloqueado** por uma tarefa. É isso que dá a sensação de Jarvis.

## Várias tarefas ao mesmo tempo

- Rede, leitura de página, busca de arquivo e comandos correm em paralelo de verdade.
- O modelo é o gargalo, porque todas dividem a mesma placa. Use uma fila com prioridade: conversa ao vivo primeiro, tarefas de fundo depois.
- O servidor de modelos pode vir configurado para um pedido por vez. Veja `08` e meça antes de aumentar: cada pedido simultâneo consome mais memória.
- Limites iniciais, configuráveis: 4 tarefas simultâneas, 15 passos por tarefa, 5 minutos por tarefa, 60 segundos por comando.
- Cancelar encerra de verdade: a chamada ao modelo, os downloads e os processos filhos. O padrão é pedir para terminar e forçar depois de alguns segundos.
- Duas ações sobre a mesma coisa (dois comandos de pacote, dois acessos ao mesmo arquivo) entram em fila.
- Falha de uma tarefa não derruba as outras.

## Estado e arquivos

| O quê | Onde |
|---|---|
| Configuração | `~/.config/sputnik/` |
| Modelos de voz | `~/.local/share/sputnik/` |
| Posição do card, histórico | `~/.local/state/sputnik/` |
| Socket | `$XDG_RUNTIME_DIR/sputnik/` |
| Chaves de serviço | cofre de senhas do sistema ou arquivo `0600`. Nunca no repositório nem no log |

Histórico de conversa: só texto, com limite de tamanho e um comando para apagar. Áudio não é gravado.

Ao reiniciar, tarefas que estavam em andamento aparecem como interrompidas. Não recomece sozinho uma ação que muda algo no sistema.

## Estrutura sugerida

```
sputnik/
  card/            interface
  cerebro/         áudio, modelo, tarefas, ferramentas, protocolo
  root/            executor privilegiado e a política de autorização
  sistema/         serviços, instalar, desinstalar
  testes/
  docs/
```

## Páginas da própria pessoa

A ilha da barra aceita abas extras, que ficam fora do projeto. Em `~/.config/sputnik/card.json`:

```json
"paginas": [
    { "nome": "central", "arquivo": "~/.config/sputnik/paginas/Central.qml",
      "icone": "󰔡", "cor": "#1fa2b8", "modulo": "custom-controlcenter" }
]
```

`modulo` é o nome do módulo da Waybar que abre a página: o clique dele chama `sistema/barra-waybar abrir <modulo>`. O arquivo é um QML do Quickshell cujo item principal declara:

- `property var card`, `property bool ativa` e `property real entrada`: o card preenche. `entrada` vai de 0 a 1 enquanto a página aparece;
- `alturaIdeal` e, se quiser, `larguraIdeal`: o tamanho do conteúdo, e a ilha acompanha.

E, se precisar, também:

- `property string parte` e `function abrirParte(parte)`, para uma página com partes. `"partes": { "pulseaudio": "som" }` no `card.json` faz o clique nesse módulo abrir a página direto na parte `som`;
- `function voltar()`: o Esc chama antes de fechar a ilha. Devolva `true` se havia para onde voltar;
- `function tecla(e)`: recebe as outras teclas. Devolva `true` se usou.

A página roda dentro do card, com os poderes dele: só use arquivo seu. Se ela tiver um erro, a aba diz isso e o resto continua. Depois de criar um arquivo novo, reinicie o card (`systemctl --user restart sputnik-card`): o Qt guarda a lista da pasta.

## Quando algo falta

| Situação | Comportamento |
|---|---|
| Servidor de modelos fora do ar | card avisa e tenta de novo com intervalo crescente. A onda e o mudo continuam funcionando |
| Sem internet | pesquisas avisam. O resto segue |
| Microfone desconectado | avisa, volta sozinho quando ele reaparecer. O texto continua funcionando |
| Card fechado | o cérebro segue. Confirmações pendentes expiram como recusadas |
| Computador suspendeu | ao voltar, reabre o áudio e confere as conexões |
| Memória da placa cheia | erro claro e sugestão de modelo menor. Sem laço de tentativas |
