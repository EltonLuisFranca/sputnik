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

Cada módulo lê a sua seção (um dicionário) da configuração em `~/.config/sputnik/config.toml` e funciona com o dicionário vazio.

## Acréscimos ao protocolo de `03`

| Mensagem | Sentido | Para quê |
|---|---|---|
| `{"t":"fechar"}` | card → cérebro | a pessoa fechou a resposta |
| `{"t":"acao_erro"}` | card → cérebro | clicou no botão do erro |
| `{"t":"tarefa","situacao":"rodando\|pronta\|falhou\|cancelada\|interrompida\|removida"}` | cérebro → card | situações possíveis |
| `{"t":"fala","ligado":true}` | cérebro → card | o assistente está falando |

A confirmação chega antes do `estado` "confirmar". Quem aplica a prioridade dos estados é o cérebro.

## Claude Code

Pedido do usuário em 28/12/2026: o modelo local é o assistente. Quando a tarefa é complexa, ele a detalha e entrega ao Claude Code instalado na máquina.

- Ferramenta `chamar_claude(tarefa, pasta)`, demorada, sempre em tarefa de fundo.
- Usa a internet e a conta do usuário no Claude. Antes de enviar, o card mostra o **texto inteiro** que vai e a pasta. Risco `muda`, então pode ser liberada pelo usuário, menos com conteúdo externo no contexto.
- O que o Claude Code quiser fazer além de ler passa pelo card, com a ação exata. Nunca usar o modo que ignora permissões.
- Root continua só pelo executor.
- A resposta dele volta marcada como conteúdo externo.
- Dá para continuar a mesma sessão, para acompanhar um trabalho.

## Servidores MCP

Cliente MCP genérico, por HTTP, com servidores definidos só na configuração local (`[mcp.<nome>]`, com `url`). Endereços e chaves não entram no repositório: o token fica no cofre de senhas do sistema.

- Um servidor pode ter dezenas de ferramentas, e um modelo pequeno se perde. O núcleo recebe poucas ferramentas de entrada, e as específicas são escolhidas por busca.
- O que o servidor anuncia como somente leitura é `leitura`. Todo o resto é `muda`. Apagar é `sempre`.
- Respostas voltam marcadas como conteúdo externo.
