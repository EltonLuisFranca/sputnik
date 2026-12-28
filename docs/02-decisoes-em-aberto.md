# 02. Decisões em aberto

Quem escreveu este documento não conhece a máquina. Ambiente gráfico, compositor, versões, placa de vídeo e bibliotecas são escolhas suas. Registre cada uma em `docs/decisoes.md`: o que viu, o que escolheu e por quê.

## Examine a máquina primeiro

Só leitura:

```bash
echo "$XDG_SESSION_TYPE | $XDG_CURRENT_DESKTOP | $WAYLAND_DISPLAY | $DISPLAY"
uname -r; free -h; nproc; df -h / /home
lspci -k | grep -EA3 'VGA|3D|Display'
nvidia-smi 2>/dev/null
wpctl status
systemctl --failed; systemctl --user --failed
command -v ollama uv python node cargo
ps -eo comm | grep -iE 'polkit|portal'
```

Descubra também quantos monitores há, a escala de cada um, os atalhos já usados e qual agente de senha gráfica (polkit) está ativo, se houver algum.

## Perguntas ao usuário

Faça todas de uma vez, com a sua recomendação em cada uma. Pule a que a máquina já respondeu.

1. **Root:** pedir senha e lembrar por alguns minutos (recomendado), só um clique no card, ou liberado sem perguntar? Explique o risco com as palavras de `06`.
2. **Internet:** a pesquisa pode usar um serviço com conta e chave, ou deve ser sem cadastro?
3. **Palavra de ativação:** será "Sputnik", já decidido. Pergunte só como chegar lá: treinar um modelo (recomendado, usa um serviço na nuvem com conta) ou evitar a nuvem, com as limitações descritas em `04`.
4. **Voz do assistente:** ligada por padrão ou só texto? Voz masculina ou feminina?

## O que você decide

### Como o card fica por cima

É a decisão que mais condiciona o resto, então prove com um protótipo antes de qualquer outra coisa (fase 1). A solução precisa de:

- ficar acima de tela cheia;
- fundo transparente, com cliques atravessando a parte vazia;
- posição livre, controlada pelo programa;
- não tomar o teclado sem pedir.

Caminhos por tipo de sessão:

- **Wayland com `wlr-layer-shell`:** a camada *overlay* do protocolo foi feita para isso.
- **Wayland sem esse protocolo:** talvez seja preciso uma extensão do próprio ambiente. Uma janela comum não consegue escolher a posição nem garantir que fica por cima.
- **X11:** janela sem gerenciamento ou do tipo *dock*, com forma de entrada recortada.

Se o ambiente não permitir algum dos sete pedidos, **pare e conte ao usuário**, com as alternativas. Não entregue uma versão que fica por baixo da tela cheia sem avisar.

### Como arrastar sem tremer

Mover a janela enquanto o cursor é medido em relação à própria janela costuma causar tremor. Duas saídas:

- **Superfície do tamanho do monitor, transparente**, com o card se movendo dentro dela e a área clicável limitada ao card. O arraste fica perfeito. O custo a medir: consumo em repouso e efeito sobre jogos em tela cheia.
- **Superfície do tamanho do card**, reposicionada pelo sistema. É mais leve, mas exige cuidado com o cálculo do cursor.

Meça as duas se a primeira pesar.

### Demais escolhas

| Decisão | Critério |
|---|---|
| Ferramenta da interface | animação fluida, transparência real, acesso ao recurso de sobreposição da sessão, baixo consumo parado |
| Linguagem do cérebro | boas bibliotecas de áudio e IA, concorrência simples. Python é a opção óbvia, mas não obrigatória |
| Isolamento das dependências | nada instalado com `pip` no Python do sistema |
| Modelo de linguagem | veja a seção abaixo |
| Motor de transcrição | qualidade em português e velocidade na placa que existir |
| Início automático | sobe com a sessão gráfica, reinicia se cair e não entra em laço de reinício |
| Empacotamento | script de instalação e desinstalação basta. PKGBUILD é um extra |
| Licença das dependências | registre. Importa se o usuário quiser distribuir o projeto |

### Como escolher o modelo

1. Veja a memória livre da placa **com a transcrição já carregada**.
2. Reserve espaço para o contexto. Ele se multiplica pelo número de pedidos simultâneos.
3. Entre os modelos que cabem inteiros, com suporte a ferramentas, teste dois ou três com a bateria de `07`.
4. Escolha pelo **acerto no uso de ferramentas em português**, depois pela velocidade. Um modelo maior que transborda para a memória comum fica lento demais para voz.

Sem placa de vídeo adequada, diga isso ao usuário com números medidos e ofereça modelo pequeno ou uso misto com um modelo na nuvem, que só pode ser ligado com autorização dele.
