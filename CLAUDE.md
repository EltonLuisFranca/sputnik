# Sputnik: instruções para quem vai construir

Você vai criar este projeto do zero, numa máquina com Arch Linux. Nada foi implementado. Leia `docs/` inteiro, na ordem dos números, antes de escrever código.

## Missão

Um card flutuante, no estilo da Dynamic Island do iPhone, que é a cara de um assistente de IA local. Pedidos do usuário, que não são negociáveis:

1. Fica **sobreposto a tudo**, inclusive a janelas em tela cheia.
2. Pode ser **arrastado para qualquer lugar** da tela.
3. A **onda de áudio aparece no card quando o usuário fala**, reagindo à voz real.
4. Ouve pelo microfone o tempo todo e **roda várias tarefas ao mesmo tempo**, no espírito do Jarvis.
5. Usa **modelo local** (Ollama ou equivalente).
6. Tem **acesso à internet** e pesquisa o que o usuário pedir.
7. Tem **poder de root** na máquina.

O nome é **Sputnik**, escolhido pelo usuário: "companheiro de viagem", em russo. É também como ele quer chamar o assistente ("Sputnik, abre o navegador"). Use `sputnik`, em minúsculas, em pastas, serviços e comandos.

## O que está decidido e o que está aberto

- **Decidido:** os sete pedidos acima, o comportamento em `01`, a separação entre interface, cérebro e root (`03`, `06`) e as regras de segurança de `06`.
- **Aberto, você decide:** ambiente gráfico e compositor, como o card fica por cima, linguagem, bibliotecas, versões, modelos e empacotamento. Veja os critérios em `02`.
- Nomes de ferramentas nos documentos são sugestões, a não ser que o texto diga o contrário. `08` traz fatos com data: confira de novo antes de depender deles.

## Como trabalhar

- **Examine antes de escolher.** Rode os comandos de diagnóstico de `02` e registre o resultado e o motivo de cada escolha em `docs/decisoes.md` (crie o arquivo).
- **Pergunte pouco.** Só as perguntas listadas em `02`. O resto você resolve e registra.
- **Uma fase por vez** (`07`). Só passe adiante com os critérios de aceite cumpridos e demonstrados.
- **Consulte a documentação da versão instalada** de cada ferramenta. Seu conhecimento pode estar atrás do que o Arch entrega.
- **Teste de verdade.** Interface se confere vendo: tire uma captura da tela ou peça ao usuário para olhar. Som se confere gravando e ouvindo. Se algo não foi testado, diga.
- **Peça antes de mexer no sistema:** instalar pacotes, alterar a configuração do compositor ou do áudio, criar serviço ou regra de root. Faça cópia do arquivo de configuração antes de editar e deixe um jeito de desfazer.
- **Não rode a interface nem o cérebro como root.** O motivo e a alternativa estão em `06`.
- Não faça atualização geral do sistema por conta própria. No Arch, instalar pacote com a base desatualizada pode quebrar coisas: se for preciso atualizar, explique e deixe o usuário decidir.

## Conversa com o usuário

Português do Brasil, respostas curtas, sem jargão desnecessário. A interface e a voz também são em português do Brasil.

## Pronto quer dizer

- Os critérios de aceite de todas as fases obrigatórias (0 a 7) passam.
- `instalar` e `desinstalar` funcionam e podem ser repetidos sem estragar nada.
- Depois de reiniciar o computador, o card volta sozinho, na posição em que estava.
- Existe um README de uso com atalhos, configuração, como silenciar, como mudar o modo de root e como remover tudo.
