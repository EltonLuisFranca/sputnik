# 01. Produto

## Em uma frase

Uma pílula preta que flutua por cima de tudo, mostra que está ouvindo, faz o que você pede e só ocupa espaço quando tem algo a dizer.

## Estados do card

| Estado | O que aparece | Tamanho de partida |
|---|---|---|
| **Repouso** | pílula pequena com um ponto que respira devagar | 120 × 34 |
| **Percebeu voz** (ainda sem ativação) | uma onda discreta no lugar do ponto | 150 × 34 |
| **Ouvindo** (ativado) | a onda inteira e o texto parcial, se houver | 300 × 56 |
| **Pensando** | brilho suave percorrendo a pílula | 180 × 40 |
| **Trabalhando** | uma bolinha por tarefa, com anel de progresso | 200 × 40 |
| **Respondendo** | card aberto com o texto em streaming, fontes e botões | 420 × até 480 |
| **Confirmar** | a ação exata que será feita, com Confirmar e Cancelar | 420 × conforme o texto |
| **Erro** | mensagem curta e o que fazer | 340 × 72 |
| **Mudo** | ícone de microfone cortado, sempre visível | 120 × 34 |

**Dentro da barra (opcional):** com `sistema/barra-waybar` na Waybar e `barra` (altura em pixels) em `~/.config/sputnik/card.json`, a barra mostra repouso, onda, pensando, trabalhando, cronômetro e mudo, com o botão ■. O card some; quando há texto, confirmação, erro ou volume, a própria barra parece crescer: uma ilha nasce em cima dela, colada no topo, com os olhos grandes e o estado à esquerda e a conversa à direita. Uma segunda aba mostra a música do Spotify e uma terceira, o calendário: hoje em destaque e o mês, que a roda do mouse e as setas trocam. A quarta são as notificações do mako, com "Não perturbe" e "Limpar tudo". Depois delas vêm as páginas da própria pessoa, se houver (`03`). A ilha abre com um clique no módulo e fecha com Esc ou com um clique fora; nunca só por passar o mouse. Com uma janela em tela cheia por cima da barra, a pílula volta a aparecer.

Os tamanhos são em pixels lógicos e servem de ponto de partida: ajuste no olho.

**Prioridade quando há mais de um ao mesmo tempo:** Confirmar, Ouvindo, Erro, Respondendo, Pensando, Trabalhando, Percebeu voz, Repouso. As bolinhas das tarefas continuam visíveis, menores, em qualquer estado expandido. Mudo não esconde tarefas em andamento.

## A onda da voz

É o detalhe mais importante da experiência.

- Reage ao **som real do microfone**. Nunca use animação falsa.
- Aparece quando o detector de voz percebe fala, não com qualquer barulho. Teclado e ventilador não devem acendê-la.
- Antes da ativação, a onda é pequena: mostra que o microfone está vivo, mas nada é transcrito nem guardado.
- Depois da ativação, ocupa o card.
- Some com suavidade cerca de 300 ms depois que a pessoa para de falar.
- A voz do próprio assistente não acende essa onda. Quando ele fala, a animação é outra (cor ou forma diferente), para nunca haver dúvida sobre quem está falando.
- Atraso entre a voz e o movimento: imperceptível, com meta abaixo de 100 ms.

O cálculo está em `04`.

## Arrastar

- Clicar e segurar em qualquer ponto sem botão, e mover. O card acompanha o cursor sem atraso nem tremor.
- Um movimento menor que uns 6 px conta como clique, não como arraste.
- Ao soltar, pode deslizar com efeito de mola. Perto de uma borda (uns 24 px), encosta nela com uma folga pequena. Longe das bordas, fica onde foi solto.
- Ao expandir, cresce para o lado que tem espaço e nunca sai da tela.
- A posição é lembrada por monitor e sobrevive a reinício.
- Se o monitor sumir ou a resolução mudar, o card volta para uma posição visível.
- Vários monitores: o mínimo é haver um jeito fácil de mandar o card para outro. Atravessar arrastando é desejável.

## Sobreposto a tudo

- Fica acima de janelas comuns, painéis e aplicativos em tela cheia.
- Aparece em todas as áreas de trabalho.
- Clique fora da pílula **passa** para o que está embaixo. Uma área transparente nunca pode bloquear o mouse.
- Não rouba o foco do teclado ao aparecer ou mudar de estado. Só recebe teclado quando a pessoa abre o campo de texto ou precisa responder a algo.
- **Não** aparece na tela de bloqueio.
- Desejável: opção de esconder nas gravações e no compartilhamento de tela, se o ambiente permitir.

## Interação

| Ação | Resultado |
|---|---|
| Dizer a palavra de ativação | começa a ouvir |
| Clique | abre ou fecha o card |
| Atalho global | abre o campo de texto |
| Atalho global segurado | fala enquanto segura (dispensa a palavra de ativação) |
| Clique do meio, ou botão no card aberto | liga e desliga o mudo |
| Clicar numa bolinha | mostra a tarefa, com botão de cancelar |
| Botão ■, visível enquanto ele pensa, trabalha ou fala | para tudo o que está em andamento; o microfone continua ligado |
| Falar enquanto ele responde | ele se cala e ouve |
| Esc | fecha o card. Durante uma confirmação, equivale a Cancelar |

Os atalhos exatos são escolhidos sem colidir com os que o usuário já tem.

## Aparência

- Preto sólido, cantos totalmente redondos na pílula e raio de uns 28 px no card aberto. Uma borda clara muito sutil garante contraste sobre fundo escuro.
- Uma cor de destaque só, configurável. Vermelho fica reservado para erro e ação perigosa.
- Movimento de mola com pouca oscilação, entre 250 e 400 ms. Conteúdo entra depois que a forma começou a abrir e sai antes de ela fechar.
- A forma **se transforma**. Não some e reaparece.
- Respeitar a preferência de reduzir movimento, com transições curtas e sem mola.
- Em repouso, a animação deve ser barata: a meta é o card parado não aparecer entre os processos que mais gastam CPU ou GPU.

## Fala do assistente

- Resposta por voz curta, de uma ou duas frases. O detalhe vai no card.
- Se o pedido veio por texto, responde por texto.
- Não narra cada passo. Avisa quando termina, quando precisa de decisão ou quando falhou.
- Diz "não consegui" quando não conseguiu. Nunca afirma que fez algo que a ferramenta não confirmou.

## Exemplos que precisam funcionar

1. "Sputnik, pesquisa o preço do dólar hoje." Pesquisa, fala o valor e mostra as fontes.
2. "Abre o navegador e aumenta o volume." Faz as duas coisas.
3. "Procura três notebooks até quatro mil reais e, enquanto isso, me diz quanto espaço tem no disco." A segunda resposta chega antes, e a pesquisa continua na bolinha.
4. "Instala o htop." Mostra o comando exato, pede autorização, executa como root e conta o resultado.
5. "Cancela a pesquisa." Cancela só ela.
6. "O que você está fazendo?" Lista as tarefas em andamento.

## Fora da primeira versão

Reconhecer quem está falando, memória de longo prazo, controle da casa, ver a tela o tempo todo e criar as próprias ferramentas. Deixe espaço para isso, mas não construa agora.
