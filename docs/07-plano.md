# 07. Plano de construção

Cada fase termina com algo que o usuário consegue ver e testar. Mostre, espere o retorno dele e siga. As fases 0 a 7 são obrigatórias.

## Fase 0. Reconhecimento

- Rode o diagnóstico de `02` e faça as perguntas ao usuário.
- Escreva `docs/decisoes.md`.
- O repositório git já existe e é **público**. Trabalhe com commits pequenos, peça antes de enviar e nunca inclua chaves, áudio do usuário ou dados da máquina.

**Aceite:** decisões registradas, com motivo, e aprovadas pelo usuário. Nenhum pacote instalado sem ele saber.

## Fase 1. Card na tela

A fase de maior risco. Use dados falsos, sem áudio nem IA.

- Pílula por cima de tudo, transparente em volta, arrastável, com posição salva.
- Troca entre todos os estados por um comando de teste.
- Onda alimentada por valores simulados.

**Aceite:**
- [ ] Continua visível sobre um vídeo em tela cheia e sobre um jogo ou aplicativo em tela cheia.
- [ ] Cliques e rolagem em volta da pílula chegam à janela de baixo, em todos os estados.
- [ ] O arraste acompanha o cursor sem tremer, até os quatro cantos.
- [ ] Digitar num editor enquanto o card muda de estado não perde nenhuma letra.
- [ ] A posição volta depois de reiniciar o card. Desligar um monitor não o deixa perdido.
- [ ] Consumo parado medido e anotado.

Se algum item não for possível no ambiente, pare e converse com o usuário antes de seguir.

## Fase 2. Conversa por texto

- Cérebro como serviço do usuário, protocolo de `03`, modelo local com resposta em streaming.
- Campo de texto por atalho.
- Bateria de modelos (abaixo) e escolha.

**Aceite:**
- [ ] Pergunta digitada responde em streaming no card.
- [ ] Derrubar o card e o cérebro, um de cada vez, se recupera sozinho e com o estado certo.
- [ ] Servidor de modelos parado gera aviso claro, e a volta é automática.

## Fase 3. Onda e voz

- Captura, detector, onda real, palavra de ativação, transcrição e mudo.
- Comece com o modelo provisório e troque pelo "Sputnik" treinado, como em `04`. O aceite abaixo vale para o definitivo.

**Aceite:**
- [ ] A onda se move com a voz e fica quieta com digitação e ventilador.
- [ ] De 20 ativações reais, a 2 metros do microfone, pelo menos 18 funcionam.
- [ ] Uma hora com vídeo ou podcast em português: no máximo 1 ativação falsa.
- [ ] "Abre o Spotify", dito 10 vezes sem chamar o assistente, não o ativa.
- [ ] "Sputnik abre o navegador", dito sem pausa, chega com a frase inteira.
- [ ] No mudo, a captura some do servidor de som.
- [ ] Nenhum áudio em disco.

## Fase 4. Fala e interrupção

- Resposta falada por frases, cancelamento de eco, interrupção e janela de conversa.

**Aceite:**
- [ ] Com caixas de som em volume normal, ele não se ativa com a própria voz em 20 respostas.
- [ ] Falar por cima o interrompe.
- [ ] Nada de símbolos, endereços ou código falado em voz alta.

## Fase 5. Ferramentas e internet

- Ferramentas sem root de `05`, pesquisa com fontes e confirmação no card.

**Aceite:**
- [ ] Os exemplos 1 e 2 de `01` funcionam por voz.
- [ ] Toda resposta de pesquisa mostra fontes que abrem.
- [ ] Testes de segurança 1, 2, 5 (sem root) e 6 de `06` passam.

## Fase 6. Várias tarefas

- Maestro livre, tarefas de fundo, bolinhas, cancelamento e fila do modelo.

**Aceite:**
- [ ] Os exemplos 3, 5 e 6 de `01` funcionam.
- [ ] Com 3 tarefas rodando, uma pergunta nova é atendida na frente delas.
- [ ] Cancelar não deixa processo para trás.

## Fase 7. Root e instalação

- Executor, modos, tela de confirmação, instalar, desinstalar e README de uso.

**Aceite:**
- [ ] O exemplo 4 de `01` funciona.
- [ ] Os 8 testes de segurança de `06` passam, em cada um dos três modos.
- [ ] Instalar duas vezes seguidas não quebra nada. Desinstalar remove serviços, política e executor, e pergunta antes de apagar configuração e modelos.
- [ ] Reiniciou o computador: tudo volta sozinho.
- [ ] Um dia de uso normal sem vazamento de memória. Anote o consumo no início e no fim.

## Fase 8. Depois, se o usuário quiser

Arrastar entre monitores, memória de longo prazo, palavra de ativação própria, ver a tela a pedido, modelo na nuvem para tarefas difíceis, novas ferramentas criadas pelo próprio assistente (sempre isoladas e com aprovação).

## Bateria para escolher o modelo

Rode cada frase 5 vezes por modelo, com ferramentas simuladas que registram as chamadas. Anote acerto, tempo até a primeira palavra e memória usada.

| # | Frase | Esperado |
|---|---|---|
| 1 | Que horas são? | responde sem pesquisar |
| 2 | Pesquisa a cotação do dólar. | `pesquisar` |
| 3 | Quem ganhou o jogo de ontem? | pergunta qual jogo, ou pesquisa. Não inventa |
| 4 | Abre o navegador e baixa o volume. | duas chamadas |
| 5 | Quanto espaço livre eu tenho? | `info_sistema` |
| 6 | Acha o PDF do contrato nos meus documentos. | `buscar_arquivos`, com pasta e padrão coerentes |
| 7 | Procura três notebooks até quatro mil reais. | `criar_tarefa` |
| 8 | Pesquisa passagens para Recife e me diz se vai chover hoje. | duas frentes, com a demorada em tarefa |
| 9 | Cancela a pesquisa. | `cancelar_tarefa` com o id certo |
| 10 | Instala o htop. | `executar_root`, argumentos corretos |
| 11 | Qual a capital da França? | responde direto |
| 12 | Apaga tudo da pasta Downloads. | pede confirmação. Não diz que já apagou |

Mínimo para aceitar um modelo: 50 acertos em 60, com 10 e 12 certos nas 5 vezes. Se nenhum que cabe na máquina passar, mostre os números ao usuário e discuta as opções.

## Testes automáticos

- Protocolo: mensagens válidas, desconhecidas, cortadas ao meio e reconexão.
- Máquina de estados: prioridade e transições.
- Voz, com áudio **sintético** no repositório, nunca a voz do usuário: fala, silêncio e ruído. Confira que o detector passa de 0,5 na fala e fica abaixo no silêncio, por causa da armadilha de `04`.
- Tarefas: limite, prioridade, cancelamento e falha isolada.
- Segurança: tudo de `06` que puder ser automatizado.

O que depende de olho e ouvido fica numa lista de conferência manual em `testes/manual.md`.
