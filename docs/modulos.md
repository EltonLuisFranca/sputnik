# Módulos

Como o trabalho foi dividido. O contrato em código está em `cerebro/contratos.py`: os módulos só dependem dele, e o núcleo os liga.

| Módulo | Pasta | Entrega |
|---|---|---|
| Card | `card/` | interface em QML |
| Núcleo | `cerebro/nucleo/`, `cerebro/app.py`, `cerebro/__main__.py`, `cerebro/config.py` | socket, estados, modelo, maestro, tarefas, política de confirmação |
| Voz | `cerebro/voz/` | `criar_voz(config) -> Voz` |
| Ferramentas | `cerebro/ferramentas/` | `criar_ferramentas(config) -> list[Ferramenta]`, com pesquisa e leitura de páginas |
| Conexões | `cerebro/conexoes/` | `criar_conexoes(config) -> Conexoes`: Claude Code e servidores MCP |
| Root e sistema | `root/`, `cerebro/root_cliente.py`, `sistema/` | executor, política do polkit, serviços, instalar e desinstalar |

Cada módulo recebe a configuração inteira, um dicionário lido de `~/.config/sputnik/config.toml`, usa só as suas seções e funciona com o dicionário vazio.

## Acréscimos ao protocolo de `03`

| Mensagem | Sentido | Para quê |
|---|---|---|
| `{"t":"fechar"}` | card → cérebro | a pessoa fechou a resposta |
| `{"t":"acao_erro"}` | card → cérebro | clicou no botão do erro |
| `{"t":"parar_tudo"}` | terminal ou atalho → cérebro | cancela tudo, recusa confirmações, cala a fala e corta o microfone |
| `{"t":"tarefa","situacao":"rodando\|pronta\|falhou\|cancelada\|interrompida\|removida"}` | cérebro → card | situações possíveis |
| `{"t":"fala","ligado":true}` | cérebro → card | o assistente está falando |
| `{"t":"pedido","texto":"...","voz":false}` | cérebro → card | eco imediato do que a pessoa pediu, antes de o modelo começar |
| `{"t":"ouvir"}` | card → cérebro | clicou para falar: a próxima fala dispensa o nome. Se estava no mudo, volta ao mudo depois |
| `{"t":"volume","de":40,"para":50,"mudo":false}` | cérebro → card | anima a barra de volume por uns 2 s. Passageira, fica fora do `sincronizar` |
| `{"t":"relogio","id":"k1","nome":"Café","situacao":"rodando\|pausado\|fim\|removido","inicio":epoch,"duracao":300,"decorrido":0}` | cérebro → card | cronômetro (`duracao` nula) ou contagem regressiva. O card conta a partir de `inicio` |
| `{"t":"relogio","id":"k1","acao":"pausar\|continuar\|parar"}` | card → cérebro | botões da contagem |

A confirmação chega antes do `estado` "confirmar". Quem aplica a prioridade dos estados é o cérebro.

## Claude Code

Pedido do usuário em 28/12/2026: o modelo local é o assistente. Quando a tarefa é complexa, ele a detalha e entrega ao Claude Code instalado na máquina.

- `abrir_claude(projeto, tarefa, tela)` é o caminho normal desde 29/12/2026, a pedido do usuário: abre o Claude Code num terminal, na pasta do projeto, já com o pedido. É o Claude da pessoa, com as configurações e permissões dela, e ela acompanha por lá. O card confirma uma vez o projeto e o texto; sem pedido, só abre. O texto passa por um arquivo em `$XDG_RUNTIME_DIR`, apagado ao ser lido. 
- O fim é avisado por ganchos do próprio Claude Code (`cerebro/conexoes/claude_avisos.py`), passados por `--settings` só naquela execução. O primeiro fim é sempre contado, em voz alta se o pedido foi por voz; os seguintes, só se o terminal não estiver na frente. Quando ele para pedindo autorização, o aviso é silencioso.
- `cerebro/ferramentas/projetos.py` acha o projeto pelo nome falado: procura pastas de projeto até três níveis abaixo da pessoal e compara pelo som, porque a transcrição escreve nome próprio de ouvido. Empate vira pergunta. Também vale para `abrir`, `investigar` e `chamar_claude`.
- Os itens abaixo são do segundo plano, sem terminal: `chamar_claude(tarefa, pasta, continuar)`, grupo `claude`, demorada, sempre em tarefa de fundo.
- Usa a internet e a conta do usuário no Claude. Antes de enviar, o card mostra o **texto inteiro** que vai e a pasta. Risco `muda`, então pode ser liberada pelo usuário, menos com conteúdo externo no contexto.
- O que o Claude Code quiser fazer além de ler passa pelo card, com a ação exata. Nunca usar o modo que ignora permissões.
- Root continua só pelo executor.
- A resposta dele volta marcada como conteúdo externo.
- Dá para continuar a mesma sessão, para acompanhar um trabalho.

## Servidores MCP

Cliente MCP genérico, por HTTP, com servidores definidos só na configuração local (`[mcp.<nome>]`, com `url`). Endereços e chaves não entram no repositório: o token fica no cofre de senhas do sistema.

- Um servidor pode ter dezenas de ferramentas, e um modelo pequeno se perde. O núcleo recebe só `buscar_acao` e `usar_acao` (grupo `mcp`): a primeira acha as ações adequadas, a segunda executa.
- O que o servidor anuncia como somente leitura é `leitura`. Todo o resto é `muda`. Apagar é `sempre`.
- Respostas voltam marcadas como conteúdo externo.

## Root

- O comando vai ao executor pela entrada padrão, e não como argumento, porque o `pkexec` grava os argumentos no log do sistema. A janela de senha mostra uma descrição com segredos mascarados, e o executor confere se ela corresponde ao comando.
- O modo vale pelo que está em `/etc/sputnik/modo-root`, que só o root escreve. A configuração do usuário não pode afrouxá-lo.
- A senha é lembrada por alguns minutos só para o processo do cérebro. A confirmação no card continua sendo pedida a cada comando.

## Ferramentas

- `descrever` pode levantar `ErroDeFerramenta`, para recusar uma ação sem abrir confirmação.
- **Exceção à tabela de `06`:** `ler_pagina` pede confirmação quando já há conteúdo externo na conversa e o endereço não veio da pessoa nem da pesquisa. Sem isso, uma página poderia fazer o modelo mandar dados para fora dentro de um endereço.
- `executar` não pode ser liberada por inteiro: a confirmação é a única barreira contra um script que fale com o Docker.
- A pesquisa roda em `127.0.0.1:18780` (`sistema/searxng/searxng.sh subir|parar|remover|situacao`).

## Cronômetro e volume

Pedidos do usuário em 28/12/2026. `cerebro/relogio.py` guarda a hora de início em disco, então as contagens sobrevivem a um reinício. "Parar tudo" não as apaga.

## Voz

- `desistiu(motivo)` leva um motivo quando a pessoa chamou de propósito, e o card mostra: "Não entendi. Pode repetir?". Sem motivo, encerra calado.
- `desistiu()` também avisa que a janela de conversa expirou, ou que pediram para ouvir com o microfone desligado.
- `ativou()` também vem quando a pessoa começa a falar dentro da janela.
- "Sputnik" é reconhecido pela transcrição do começo de cada fala (até 3 s), sem modelo treinado. Tudo acontece na máquina, e o que não começa pelo nome é descartado sem registro. Desliga com `chamar_pelo_texto = false` em `[voz]`.
- `esperar(nomes)` diz à transcrição que nomes a pessoa pode falar agora: projetos mexidos por último, programas abertos, artista do Spotify e nomes próprios da memória (`cerebro/nomes.py`). O núcleo manda ao iniciar e a cada `ativou()`. Do que está aberto vai só o nome do programa, nunca o título da janela.
- `abrir_janela` durante a fala só começa a contar quando ela termina. `abrir_janela(0)` fecha.
- A transcrição usa `whisper.cpp` com Vulkan, compilado por `python -m cerebro.voz.compilar` sem instalar nada no sistema. Sem ele, usa `faster-whisper` na CPU.

| Motor (36 frases, 3 vozes sintéticas) | Mediana | Erro por palavra |
|---|---|---|
| **whisper.cpp Vulkan, large-v3-turbo q5** | 380 ms | 12,3% |
| faster-whisper small, CPU | 1.097 ms | 22,8% |
| faster-whisper medium, CPU | 3.508 ms | 17,4% |
| faster-whisper turbo, CPU | 4.680 ms | 10,5% |

Com os nomes do momento na dica (medido em 30/12/2026, 20 comandos sintéticos em 3 condições de ritmo e ruído): erro por palavra de 33,9% para 27,9%; em 12 frases comuns, de 12,2% para 9,9%; nenhum ruído virou pedido em 24. Busca mais larga (`beam_size` 5) não ajudou. Corrigir o texto depois, com o modelo de linguagem, foi descartado: consertou 3 de 31 frases erradas e estragou 4 de 35 certas (trocou o nome de um serviço por outro).

## Ordens de conversa e ajustes

- O card ou a linha de comando podem mandar `{"t":"nova_conversa"}` e `{"t":"apagar_historico"}`. As duas, e também `parar_tudo`, respondem `{"t":"feito","de":"..."}`.
- `estado` traz `janela: true` enquanto dá para continuar falando sem chamar o assistente.
- Ajustes das ferramentas ficam em `[ferramentas]` e os de root em `[root]`, no `config.toml`.

Quando não entende uma fala que era com ele, o assistente diz "Não entendi. Pode repetir?" e volta a ouvir sem precisar do nome, até duas vezes seguidas.

## Conversa sem repetir o nome

- Depois de cada resposta falada, a pessoa tem 15 s (`janela_s` em `[voz]`) para continuar sem dizer "Sputnik". Um ruído não encerra esse tempo: a escuta avisa `continua(segundos)`. Enquanto dura, os olhos e o aviso do campo ficam verdes.
- Por 3 minutos depois de um pedido (`ordens_sem_nome_s`), uma fala que começa por uma ordem clara ("abre", "fecha", "aumenta", "pesquisa") também vale sem o nome.
- `abrir` aceita `com` (programa) e `tela` (monitor). `janela` também move entre telas. Os apelidos dos monitores ficam em `[ferramentas.telas]`, no `config.toml` de cada máquina.

## WhatsApp

- `[whatsapp] script` aponta para um programa da própria pessoa, que fala com o serviço dela. O repositório não tem endereço, chave nem contato. O que o programa precisa entender está em `cerebro/conexoes/whatsapp.py`.
- `whatsapp_ler` lê uma conversa por vez. `whatsapp_enviar` sempre pede autorização no card, com o número e o texto exato, e nenhum ajuste dispensa isso.
- Ferramenta com `privada=True` fica fora das tarefas de fundo, e a resposta que vem dela não entra no histórico.
- Próximo passo previsto: trocar o programa por ações de WhatsApp no servidor MCP, que dispensam a chave do servidor.

## Rotina, preços, copiados e ditado

| Módulo | O que faz |
|---|---|
| `cerebro/rotina.py` | `resumo_do_dia` (só quando a pessoa diz "bom dia" ou pede) e `posso_comprar`. As contas são feitas no código; o modelo só conta o resultado. Cidade em `[rotina]`, consultas do servidor MCP em `[financas]` (exemplo no topo do arquivo), sempre de leitura. |
| `cerebro/precos.py` | `vigiar_preco`: confere uma vez por dia, pelos dados que a loja publica na página. Avisa no card e numa notificação, **nunca por voz**. Lista em `precos.json`, na pasta de estado. |
| `cerebro/ferramentas/copiados.py` | `copiados`: textos copiados nas últimas 24 h. Fica só na memória do programa e pula o que parece senha, chave ou cartão. |
| `cerebro/ditado.py` | Reconhecido antes do modelo, em `Cerebro.pedir`. Cada fala é colada na janela em uso (`ferramentas/teclado.py`) e a área de transferência volta como estava. Para com "para de escrever", o botão Parar, o mudo ou 90 s de silêncio. |

Mensagem nova no socket: `{"t":"ditado","ligado":bool}`, nos dois sentidos.

`ferramentas/som.py`: `aparelho_de_som` troca o microfone e a saída padrão do sistema. A escuta e a voz acompanham, a não ser que `[voz] microfone` ou `saida` fixem um aparelho. Apelidos em `[ferramentas.som]`.

`conexoes/whatsapp.py` nunca repete um envio: por 10 minutos, recusa texto parecido para o mesmo contato e qualquer pedido que já estivesse correndo junto com o primeiro.

`cerebro/anotacoes.py`: `anotacoes` anota, consulta e apaga numa nota só dele, num servidor MCP (`[anotacoes]`), criada na primeira anotação. Recusa senhas; apagar sempre pede confirmação.

Se todas as últimas chamadas falham e a resposta do modelo não conta isso, `desmentido` (`nucleo/contexto.py`) acrescenta a correção.

## Modo tela cheia

"Usar o modo fullscreen" (ou "modo tela cheia") abre a figura de partículas num monitor inteiro; "sai do modo fullscreen" fecha; "vai para a outra tela" muda de monitor. Frases claras são atendidas antes do modelo (`cerebro/tela_cheia.py`); o resto chega pela ferramenta `tela_cheia`. "Coloca o vídeo em tela cheia" não é com ele.

- Mensagem: `{"t": "tela_cheia", "ligado": bool, "tela": "nome do monitor ou vazio"}`, nos dois sentidos. O cérebro guarda a situação e a manda no `sincronizar`.
- `[tela_cheia] tela` em `config.toml` escolhe onde abre; vazio, na tela do card.
- `card/TelaCheia.qml` é a janela; `card/Cena.qml` traduz o estado em luz e gesto (a figura é sempre branca e o mar, sempre azul); `card/particulas/` tem o item nativo (`pontos.cpp`) e os sombreadores. O mar passa só por trás da figura.
- O item nativo é compilado por `sistema/compilar-particulas` e achado por `QML_IMPORT_PATH`. Sem ele, só este modo fica sem a figura.
- Depois de mexer num sombreador: `/usr/lib/qt6/bin/qsb --glsl "120,150,300 es,330" -o X.qsb X`.
- Para ver sem abrir janela nem usar a placa de vídeo: `QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=rhi LIBGL_ALWAYS_SOFTWARE=1` e `grabToImage`.
- A conversa é só por voz: nada é escrito, a resposta é falada inteira e o card some. Ele só volta para pedir uma autorização, que nunca vale por voz. Clicar na figura escuta uma fala, mesmo no mudo.
- Não abre se a memória de vídeo estiver no fim. Fechado, a cena é destruída.
- Modo debug (`[tela_cheia] debug = true`, ou "liga/tira o modo debug" com a tela aberta): um painel embaixo mostra o estado e há quanto tempo, a transcrição enquanto a pessoa fala, o que foi entendido, cada ferramenta usada e a resposta (`card/Debug.qml`). As linhas chegam por `{"t": "debug", "texto": "..."}`, só com o modo aberto, e nunca vão para disco ou registro. Inclui o que o microfone ouviu ao procurar o nome.

## Programas de terminal

"Abre o Claude Code" abre um terminal com ele, que continua aberto depois. A lista é fechada (`_DE_TERMINAL` em `cerebro/ferramentas/programas.py`): abrir qualquer comando pelo nome deixaria um engano da transcrição desligar o computador. "Abre a pasta X com o Claude Code" começa naquela pasta.

## Investigar por comandos

`investigar` (`cerebro/ferramentas/investigar.py`) deixa o modelo rodar comandos de consulta sem pedir autorização, quantas vezes precisar. O que muda algo continua em `executar`, que confirma sempre.

- A proteção não depende de reconhecer comandos perigosos. A linha roda num shell dentro do `bwrap` (pacote `bubblewrap`): disco inteiro em somente leitura, sem rede, sem soquetes, sem ver processos de fora, com as pastas de segredos vazias.
- Processos, serviços, contêineres e janelas não existem lá dentro. A lista `VIVOS` roda fora, sem shell e com os argumentos conferidos; o que vier depois do `|` volta para a caixa. Ao acrescentar um comando, cuidado com opção que recebe valor antes do verbo (`systemctl -t status restart x`).
- Senhas e chaves que apareçam na saída viram `[oculto]`. É uma rede de segurança, não uma garantia. A saída é conteúdo externo.
- O argumento `contar` é a frase dita enquanto ele trabalha. Se o modelo repete a frase, o código troca por outra (`OUTRA_VEZ`); se a voz ainda está na frase anterior, a nova só aparece escrita.
- Depois de cada comando o modelo raciocina por até `PENSAR_ATE` tokens para julgar o resultado (uns 7 s por passo). Sem isso ele aceitava saída vazia como resposta; sem limite, pensou quase dois minutos.
- Quando `executar` falha, o modelo também raciocina, e o aviso junto do erro manda corrigir e tentar de novo (`contexto.py::CORRIGIR`); antes mandava só contar à pessoa. Cada tentativa pede autorização. No quarto erro (`agente.py::TENTATIVAS`) ou num "não" da pessoa, ele para e conta. Em 30/12/2026, com o modelo de verdade e comandos simulados, corrigiu-se em 13 de 14 falhas; antes, em nenhuma de 6.
- O Ollama responde 500 quando o modelo escreve mal uma chamada. Isso conta como chamada malformada, que ele refaz, e não como falha do servidor.
- Anunciar "vou olhar" e parar não vale como resposta: o laço manda continuar, até duas vezes.
- "Para", "cancela" ou "deixa pra lá" no meio do trabalho interrompe.
- Com um modelo de 8B, a conclusão ainda pode sair errada, principalmente ao procurar algo em código.

## Memória

`cerebro/memoria.py` guarda lembranças em `~/.local/state/sputnik/memoria`, em arquivos de texto que a pessoa pode abrir, corrigir e apagar. Cada linha é uma lembrança; as que começam com `#` ou `>` são ignoradas. `[memoria] ativa = false` desliga.

- `sobre-voce.md`: o que ela contou de si, nas palavras dela. Vai em todo pedido, até `SEMPRE` caracteres; o que passar disso é procurado, como os outros arquivos.
- `aprendi.md`: quando `executar` falha e a correção funciona no mesmo pedido, o par é guardado sozinho. Só em pedido que usou apenas ferramentas locais (`_LOCAIS`): nada vindo de site, mensagem ou arquivo alheio entra. O que parece segredo fica de fora.
- Outros `.md` postos na pasta também são consultados. O código procura o que combina com o pedido (`combina`) e põe só isso na nota que vai antes dele.
- O modelo recebe só o comando que funcionou. Com o errado à vista, ele o copiava outra vez.
- "Lembra que…", "me chama de…", "quando eu falar X, é Y" e "esquece que…" são reconhecidos em código (`pediu`), e nada muda sem autorização no card. "O que você sabe sobre mim?" também dispensa o modelo. Uma ferramenta para isso foi tentada e retirada: o modelo de 8B guardava "cansado", consultava a memória em pergunta comum e, ao ouvir "esquece", mandava guardar.
- Em 30/12/2026, com o modelo de verdade e comandos simulados, um pedido repetido depois de aprendido acertou de primeira em 8 de 8 vezes.

## "O que você consegue fazer?"

`cerebro/capacidades.py` responde sem o modelo, que de memória inventava. A resposta sai das ferramentas ligadas naquele momento: ao criar uma ferramenta nova, acrescente uma linha na lista.

## Ver a tela

`ver_tela` (`cerebro/visao.py`) fotografa uma janela (mesmo coberta) ou um monitor com o `grim` e pergunta ao modelo local. A foto não vai para disco, histórico nem internet, e só é tirada a pedido. O resultado é conteúdo externo e privado. A primeira imagem ocupa uns 300 MB a mais na placa de vídeo, que ficam até o modelo sair; com menos de 500 MB livres, a ferramenta se recusa.

## Navegar em sites

`navegar` (`cerebro/navegador/`) usa uma janela só do Sputnik, com um ponteiro desenhado na página. O mouse da pessoa não é tocado: os cliques vão direto para a página, e a janela abre sem tirar o foco.

- O modelo não mira na imagem. Recebe a página em texto, com um número em cada item visível (`pagina.js`), e diz o número. Esquecendo o número, o código deduz quando não há dúvida.
- `pagina.js` roda num mundo isolado: a página não o vê nem o altera.
- Confirmam no card, sempre: enviar formulário que não seja busca, enviar texto, botões de comprar, pagar, publicar, apagar, assinar e parecidos (`_SERIO`), abrir outro programa ou endereço da rede local. Depois da autorização o item é conferido de novo.
- Senha, código e cartão nunca são digitados: a pessoa preenche na janela.
- Endereço que não veio da pessoa segue a regra geral de conteúdo externo. Chamadas adiantadas com número são descartadas, porque o modelo ainda não viu a lista nova.
- Depois de navegar, a resposta só sai conferida: nome ou número que não está em nada do que foi lido faz o modelo voltar à página uma vez (`agente.py::sem_base`).
- YouTube tem ferramenta própria (`youtube`): caminho fixo de buscar, clicar no enésimo vídeo e conferir se está tocando.
- Com `usar = "extensao"` e a extensão desligada, cai para o Chrome e avisa a pessoa.
- Dois motores com a mesma interface, escolhidos por `[navegador] usar`: `extensao`, `chrome` ou `auto` (a extensão, se estiver ligada).
- Motor da extensão (`extensao.py`, `extensao/`): uma janela visível no navegador da própria pessoa, da família do Firefox, com os logins dela. Só mexe nas abas que abriu. O navegador inicia `sistema/ponte-navegador`, que liga a extensão a um soquete na pasta de execução da pessoa. `sistema/extensao-navegador` gera o arquivo e registra a ponte; a pessoa abre o `.xpi` e aceita. Sem assinatura da Mozilla, só instala com `xpinstall.signatures.required` desligado, em navegadores que respeitam essa opção (Zen, LibreWolf, Developer Edition). Os cliques são imitados por eventos, e downloads não são barrados como no Chrome.
- Motor Chrome: perfil próprio em `~/.local/share/sputnik/navegador`, sem os logins da pessoa, controlado por um cano (`canal.py`), sem porta aberta. Downloads são barrados. Roda com `--disable-gpu`, porque a placa já está ocupada pelo modelo.
