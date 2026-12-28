# Sputnik

*Do russo спутник, "companheiro de viagem".*

Assistente de IA local para Arch Linux que vive num card flutuante, no estilo da Dynamic Island do iPhone. Ele ouve pelo microfone, mostra a onda da voz, pesquisa na internet, executa ações no computador (inclusive como root) e toca várias tarefas ao mesmo tempo.

Esta pasta tem **só a documentação**. O código ainda não existe: quem vai criar é o Claude Code na máquina com Arch.

## Como começar

1. Na máquina com Arch Linux: `git clone https://github.com/EltonLuisFranca/sputnik.git && cd sputnik`
2. Abra o Claude Code dentro dela, na sua sessão gráfica e com o seu usuário normal (não como root).
3. Cole:

```text
Leia o CLAUDE.md e todos os arquivos de docs/ antes de escrever código.
Depois examine esta máquina, me faça só as perguntas da seção "Perguntas ao usuário"
de docs/02-decisoes-em-aberto.md, registre as decisões e construa o projeto
fase por fase, seguindo docs/07-plano.md. Mostre cada fase funcionando antes da próxima.
```

## Documentos

| Arquivo | Conteúdo |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Missão e regras para o Claude que vai construir |
| [docs/01-produto.md](docs/01-produto.md) | O que é, como se comporta e como deve parecer |
| [docs/02-decisoes-em-aberto.md](docs/02-decisoes-em-aberto.md) | O que ele decide vendo a máquina, e as perguntas a fazer |
| [docs/03-arquitetura.md](docs/03-arquitetura.md) | Partes do sistema, mensagens e tarefas em paralelo |
| [docs/04-voz.md](docs/04-voz.md) | Microfone, onda, ativação, transcrição e fala |
| [docs/05-ia-e-internet.md](docs/05-ia-e-internet.md) | Modelo local, ferramentas e pesquisa |
| [docs/06-root-e-seguranca.md](docs/06-root-e-seguranca.md) | Como ter poder de root sem abrir a máquina |
| [docs/07-plano.md](docs/07-plano.md) | Fases, critérios de aceite e testes |
| [docs/08-pistas.md](docs/08-pistas.md) | Fatos conferidos em 28/12/2026, com fontes |
