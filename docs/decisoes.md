# Decisões

Registro do que foi visto na máquina, do que foi escolhido e por quê. O repositório é público: aqui não entram nomes de usuário, seriais, caminhos pessoais nem configurações completas.

Situação: perguntas respondidas pelo usuário em 28/12/2026 (fase 0).

## O que a máquina tem

| Item | Encontrado | Consequência |
|---|---|---|
| Sessão | Wayland, Hyprland 0.57 | há `wlr-layer-shell`, com a camada *overlay* |
| Configuração do Hyprland | em Lua (o formato antigo foi removido no 0.57) | atalhos e regras devem ser escritos em Lua |
| Monitores | dois ligados, um deles girado, 160 Hz e 60 Hz, escala 1. Um terceiro entra às vezes | posição por monitor e monitor que some são casos reais, não teóricos |
| Interface | Quickshell 0.3.2 já instalado e em uso por outros painéis | fase 1 não precisa instalar nada |
| Placa de vídeo | AMD, 12 GB (uns 10,7 GB livres no momento da medição) | sem CUDA: o `faster-whisper` só rodaria em CPU |
| Processador e memória | 8 núcleos, 16 GB | VAD, ativação e voz cabem em CPU |
| Som | PipeWire 1.6, com o módulo de cancelamento de eco (WebRTC) presente. Fone em uso como saída, microfone USB separado | eco é menos crítico com fone, mas há caixas disponíveis |
| Ollama | 0.31 instalado à mão, serviço parado e desabilitado. Há modelos de 8B já baixados | é preciso ligar e atualizar: a versão atual é a 0.40 |
| Python | 3.14 no sistema, sem `uv` | ambiente isolado, com versão própria do Python |
| Agente de senha | `polkit-gnome` ativo na sessão | o `pkexec` tem quem peça a senha |
| Base de pacotes | última atualização no começo de novembro | instalar pacote sem atualizar pode falhar ou quebrar |
| Acesso ao Docker | o usuário está no grupo `docker` | veja o aviso abaixo |

**Aviso sobre o grupo `docker`:** quem está nele consegue virar root sem senha, montando o disco num contêiner. Ou seja, o modo "senha" protege contra o caminho normal, mas `executar` não pode ter acesso livre ao Docker: comandos `docker` serão tratados com o mesmo risco de root.

## Escolhas

| Decisão | Escolha | Motivo |
|---|---|---|
| Interface | Quickshell (QML) | já instalado, cobre *overlay*, área clicável recortada, socket Unix e comandos externos |
| Ficar por cima | `wlr-layer-shell`, camada *overlay* | feita para isso. Falta provar sobre tela cheia (fase 1) |
| Arrastar | superfície transparente do tamanho do monitor, com máscara no card | arraste sem tremor. Medir o consumo parado e o efeito em jogos. Se pesar, trocar pela superfície do tamanho do card |
| Processo do card | próprio, separado dos painéis que já existem | se um cair, o outro continua |
| Cérebro | Python 3.13 com `asyncio`, em ambiente do `uv` | as bibliotecas de voz foram testadas juntas no 3.13. Nada vai para o Python do sistema |
| Transcrição | comparar `whisper.cpp` (Vulkan) com `faster-whisper` (CPU) na fase 3 | na AMD, só o primeiro usa a placa. Decidir medindo, porque ele disputa memória com o modelo |
| Detector de voz | Silero VAD em ONNX, CPU | trecho já testado em `04` |
| Ativação | `livekit-wakeword`: "hey jarvis" provisório, depois "Sputnik" | não trava o projeto |
| Fala | Piper, em CPU | rápido e já testado |
| Modelo | começar pelo modelo sem restrições que o usuário já tem (`qwen3-vl-abliterated`, 8B), a pedido dele. Candidatos para comparar: `qwen3.5:9b`, `gemma4:12b-it-qat` | se ele não passar na bateria de `07`, mostrar os números antes de trocar |
| Tarefas complexas | delegadas ao Claude Code (`docs/modulos.md`) | pedido do usuário |
| Serviços próprios do usuário | cliente MCP genérico, configurado só na máquina | pedido do usuário. Nada de endereço ou chave no repositório |
| Dependências | `uv` num ambiente próprio em `~/.local/share/sputnik/`, `.venv` no projeto | nada instalado no Python do sistema |
| Root | programa pequeno por `pkexec`, com ação própria no polkit | nenhum serviço root ligado o tempo todo |
| Início automático | serviços do usuário no systemd, ligados à sessão gráfica, com limite de reinícios | a sessão já ativa `graphical-session.target` |

## Respostas do usuário

| Pergunta | Resposta |
|---|---|
| Modo de root | **senha**: confirma no card, o sistema pede a senha e lembra por alguns minutos |
| Pesquisa | **SearXNG local** em contêiner, acessível só pela própria máquina. As consultas saem para os buscadores com o IP do usuário |
| Palavra de ativação | **treinar "Sputnik"** com serviço na nuvem. Conferir custo e pedir autorização antes de criar conta ou gastar |
| Voz | **ligada, masculina**: Piper, voz `faber` |

## Mudanças no sistema

Nenhum pacote do sistema instalado. Criadas só pastas do próprio projeto em `~/.local/share/sputnik/` e `~/.local/state/sputnik/`.

## Fase 1: o que foi medido e testado

Testado em 28/12/2026 num Hyprland aninhado, com ponteiro virtual, sobre uma janela em tela cheia.

| Critério | Resultado |
|---|---|
| Visível sobre janela em tela cheia | sim. Falta conferir com um jogo e um vídeo reais |
| Cliques e rolagem em volta passam | 40 de 40, nos oito estados. Sobre o card, nada vaza |
| Arraste até os quatro cantos | sim, e de um monitor para o outro. Se treme, só o olho do usuário diz |
| Trocar de estado não tira o foco | nenhum evento de foco, inclusive com o painel abrindo embaixo do mouse |
| Posição volta ao reiniciar o card e ao sumir um monitor | sim |
| Confirmar ignora clique nos primeiros 500 ms | sim |
| Consumo parado | 0,6% de um núcleo, GPU perto de zero, 280 MB de memória. O compositor gasta o mesmo com o card animado ou congelado |
| Consumo com a onda ativa | 17% de um núcleo, em 160 Hz |

- A superfície do tamanho do monitor ficou, porque não pesa em repouso. Falta medir o efeito em jogos.
- **Teclado:** o card só o recebe depois de um clique nele ou do atalho. Pedir foco "sob demanda" assim que o painel abria roubava o teclado quando ele surgia embaixo do mouse. Usa-se a captura de foco do Hyprland (`HyprlandFocusGrab`). Efeito colateral: com o campo em uso, o primeiro clique fora só devolve o teclado.

**Fundo em grade** (pedido do usuário em 28/12/2026): quadradinhos quase pretos com ondas roxas e azuis, em `card/grade.frag`. Anima a 30 quadros por segundo o tempo todo, e o consumo parado subiu de 0,6% para cerca de 3% de um núcleo. A GPU continua perto de zero. Com movimento reduzido, a grade fica parada.

**Olhos em repouso** (pedido do usuário em 28/12/2026): dois traços brancos que deslizam na direção do ponteiro e piscam. Sem cérebro ligado, ficam cinza e quase fechados. A posição do ponteiro vem do socket do Hyprland, 20 vezes por segundo, ou 4 com o mouse parado, e só enquanto os olhos aparecem. O card ficou sem borda, contrariando `01`, e a grade ganhou ondas maiores e mais claras. Consumo parado: cerca de 5% de um núcleo, contra 3% antes.

## Segundo efeito de fundo (28/12/2026)

`malha.frag` desenha um mar de hexágonos em perspectiva, a pedido do usuário. A escolha fica em `~/.config/sputnik/card.json`, chave `fundo`: `grade` (padrão, quadradinhos) ou `malha`. O card troca na hora, ou por `qs -p card ipc call sputnik fundo malha`. O botão de configuração previsto deve mudar essa mesma chave.

## Memória da placa de vídeo

Em 28/12/2026 o Hyprland caiu porque a memória de vídeo acabou: a mesma placa roda o modelo e desenha a tela, e o compositor encerra a sessão quando não consegue alocar. Desde então:

- o contexto do modelo é de 12288 tokens (era 16384): uns 600 MB a menos;
- `modelo.folga_da_placa_mb` (1200) é o que o modelo nunca ocupa ao carregar; se não couber, parte dele fica no processador;
- se a memória livre cair abaixo da metade da folga, o Sputnik solta o modelo, e o próximo pedido o carrega de novo com o que couber (`cerebro/nucleo/placa.py`).

## Carga do modelo (30/12/2026)

Os modelos do Ollama ficavam num HD, e pôr o do Sputnik na placa levava 112 s, depois de cada meia hora parado. Agora:

- o modelo em uso tem uma cópia no NVMe, em `~/.local/share/sputnik/modelos/ollama`. Os outros aparecem lá como atalhos para o HD. Quem aponta para essa pasta é `OLLAMA_MODELS`, em `~/.config/sputnik/ollama.env`; sem essa linha, vale de novo `~/.ollama/models`;
- modelo novo baixado com o Ollama do Sputnik vai para o NVMe;
- ao ouvir "Sputnik", se o modelo saiu da placa, ele começa a carregar enquanto a pessoa ainda fala (`Ollama.adiantar`). `modelo.aquecer = false` desliga.

## Dentro da Waybar (29/12/2026)

O usuário quis o Sputnik na barra. A Waybar não informa onde cada módulo está, e a barra dele muda de largura, então desenhar o card por cima do lugar certo não daria: ele sairia do lugar. Por isso são módulos de verdade (`sistema/barra-waybar`, com a configuração no começo do arquivo), ligados ao mesmo socket do card. O card encaixado vira uma ilha centralizada em cima da barra e não pode ser arrastado. `sistema/barra-mouse` é um módulo CFFI da Waybar, invisível, que informa a largura do pedaço da barra, de onde a ilha nasce. Ele já abriu a ilha só de passar o mouse; o usuário testou e preferiu o clique. A moldura e o cabeçalho da ilha continuam pretos, como a barra; a cor e as ondas ficam num quadro dentro dela: laranja (`corIlha`) no Sputnik, a cor da capa na música, azul (`corCalendario`) no calendário, roxo (`corNotificacoes`) nas notificações; com `barra: 0` ele volta a flutuar onde estava.

O mesmo complemento desenha a onda da voz no módulo da barra, na taxa do monitor: a Waybar só troca texto, e a onda de letras andava aos trancos. A cor vem do CSS da barra (verde quando ele ouve a pessoa). Sem o complemento, a onda de letras continua valendo.

Ele também anima o ícone da música (`custom/media`) enquanto toca: três barrinhas, a 25 quadros por segundo, que não ouvem o som. `barra-waybar musica` acompanha o `playerctl`, para a animação começar e parar na hora.

**Abertura da ilha** (pedido do usuário em 29/12/2026): ela estica para os lados e logo atrás desce, com mola; as ondas acendem, uma luz atravessa o quadro, e o conteúdo chega em sequência (`card/Entrada.js`). Os parâmetros das animações saem do `targetValue` do `Behavior`: olhando `naBarra`, a animação ainda via o estado anterior, e a ilha crescia invisível por 0,26 s. Com movimento reduzido, nada disso roda.

**Notificações na ilha:** quem as recebe continua sendo o mako; a ilha só lê, por `makoctl`, quando ele avisa no D-Bus que algo mudou. O mako não apaga o histórico nem diz a hora de cada uma: o que a pessoa limpou fica em `~/.local/state/sputnik/card.json`, preso àquela execução do mako (ele recomeça a numerar), e as que chegaram antes do card ficam sem hora. O corpo vira texto puro, porque uma imagem na marcação seria baixada da internet.

**Páginas extras (29/12/2026):** o usuário quis a central de controle dele (rede, VPN, webcam, medidores) e o painel do Docker com a cara da ilha. Eles dependem de programas e scripts só dele, então as páginas moram na pasta de configuração, e o card só aprendeu a carregar páginas de fora (`03`).

## Pesquisa que alguém parou (29/12/2026)

`docker stop` em todos os contêineres deixou o SearXNG desligado por horas: `unless-stopped` não religa o que foi parado à mão. Agora a primeira pesquisa que encontra a porta fechada liga o contêiner do Sputnik (só ele, e só no endereço padrão) e continua.

## Ligar e desligar (01/01/2027)

O usuário pediu um botão para deixar o Sputnik desligado, e que ele já comece assim quando o computador liga. Desligar para o cérebro (e com ele o microfone) e o Ollama próprio, que solta a placa de vídeo. O card continua: é ele que abre as outras páginas da barra, e é nele que se liga de novo. O botão fica ao lado do microfone; desligado, aparece "Ligar" no campo de texto. No terminal: `sputnik ligar` e `sputnik desligar`.

Para não ligar com a sessão: `sistema/instalar --ligar-com-a-sessao=nao`. Uma reinstalação mantém a escolha e não liga o que estava desligado. O Ollama próprio passou a ser chamado pelo cérebro, e não mais pela sessão.
