# 04. Voz

## Caminho do áudio

```
microfone ─► cancelamento de eco ─► captura 16 kHz, mono, 16 bits, blocos de 512 amostras (32 ms)
                                         │
             ┌───────────────┬───────────┼─────────────────┐
             ▼               ▼           ▼                 ▼
          onda         detector de voz  palavra de     buffer circular
       (para o card)       (VAD)        ativação       (2 s, só na memória)
                             │           │                 │
                             └─────► gravação da frase ◄───┘
                                         │ fim da fala
                                         ▼
                                    transcrição ─► maestro ─► fala
```

Blocos de 512 amostras servem ao detector de voz e dão cerca de 31 quadros por segundo à onda.

## Captura

- Use o servidor de som que a máquina tiver. No PipeWire, ler a saída bruta do `pw-record` num processo filho é simples e evita dependência extra: o mudo passa a ser matar o processo.
- Trate leitura parcial: junte bytes até completar o bloco.
- Quem lê o microfone **nunca** pode esperar pela transcrição ou pelo modelo. Processamento pesado vai para outra thread ou processo.
- Reabra sozinho se o dispositivo mudar.

## Cancelamento de eco

Sem isso, o assistente ouve a própria voz, se ativa sozinho e não dá para interrompê-lo.

- O PipeWire tem um módulo próprio. O modo que usa o monitor da saída padrão (`monitor.mode`) cancela tudo o que sai pelas caixas, sem trocar a saída do usuário.
- Confirme que a captura usa a fonte **com** eco cancelado, e não o microfone direto.
- Com fone de ouvido é dispensável. Se a qualidade piorar, deixe desligar.
- Reserva, se não funcionar: enquanto ele fala, aumente o limiar da ativação e aceite interromper só pela palavra de ativação ou por clique.

## Onda

A cada bloco de 32 ms:

1. Aplique uma janela de Hann sobre os últimos 1024 pontos e calcule a FFT.
2. Agrupe em 24 faixas, em escala logarítmica, de 80 Hz a 6 kHz.
3. Converta para decibéis e normalize entre o piso de ruído (média móvel dos momentos sem voz) e um teto que se adapta ao volume da pessoa.
4. Suavize com subida rápida (uns 30 ms) e descida lenta (uns 180 ms).
5. Envie valores de 0 a 1, com `voz` vindo do detector.

O card interpola entre as mensagens para animar na taxa do monitor. Espelhe as faixas a partir do centro, com os graves no meio: fica mais natural do que um equalizador.

Sem voz, não envie `onda` continuamente. Mande um quadro zerado e pare.

## Detector de voz

Sugestão: Silero VAD, rodando em CPU.

**Armadilha confirmada em teste:** ao usar o arquivo ONNX direto, cada bloco de 512 amostras precisa ir precedido das **64 últimas amostras do bloco anterior**, num total de 576, e o estado devolvido tem de voltar na chamada seguinte. Sem as 64 amostras não há erro: o modelo só responde perto de zero para sempre. Trecho testado:

```python
import numpy as np, onnxruntime as ort

class DetectorDeVoz:
    def __init__(self, caminho):
        self.sessao = ort.InferenceSession(caminho, providers=["CPUExecutionProvider"])
        self.zerar()

    def zerar(self):
        self.estado = np.zeros((2, 1, 128), np.float32)
        self.contexto = np.zeros(64, np.float32)

    def probabilidade(self, bloco):  # 512 amostras float32, 16 kHz, de -1 a 1
        entrada = np.concatenate([self.contexto, bloco])[None]
        saida, self.estado = self.sessao.run(
            None, {"input": entrada, "state": self.estado, "sr": np.array(16000, np.int64)})
        self.contexto = bloco[-64:].copy()
        return float(saida[0, 0])
```

Pontos de partida: começa a falar acima de 0,5 por 2 blocos. Para de falar abaixo de 0,35 por 700 ms. Ajuste com a voz do usuário.

## Palavra de ativação

- Roda o tempo todo em CPU, local, com uma fração pequena de um núcleo.
- Sugestão: `livekit-wakeword`, que tem o modelo "hey jarvis" pronto. O `openWakeWord`, muito citado em tutoriais, tem problema de instalação em Python recente (veja `08`).
- Ajuste o limiar com a pronúncia do usuário. No teste com voz sintética brasileira, "hey jarvis" lido à moda portuguesa marcou 0,68, e a grafia "rei djárvis", 0,96. Frase comum e silêncio ficaram abaixo de 0,01. Comece em 0,5 e grave 20 tentativas reais antes de decidir.
- Depois de ativar, ignore novas ativações por 2 segundos.
- Um som curto ou a abertura do card confirma que ele ouviu.

## Frase e transcrição

- Inclua o áudio do buffer circular a partir do fim da palavra de ativação. Quem fala tudo emendado ("hey jarvis abre o navegador") não pode perder o começo.
- Deixe uns 300 ms de folga antes do início e depois do fim. No teste, um modelo pequeno transcreveu "Pesquisa" como "Esquisa".
- Tire a palavra de ativação do começo do texto, se ela aparecer.
- Limite de 30 segundos por frase. Ativou e ninguém falou em 5 segundos: volta ao repouso.
- Fixe o idioma em português. A detecção automática erra em frases curtas.
- Modelos de transcrição inventam texto em silêncio e ruído. Só transcreva trechos com voz confirmada e descarte resultado de baixa confiança.
- Passe um vocabulário inicial com nomes de programas do usuário, se o motor aceitar.
- Texto parcial durante a fala é desejável, não obrigatório.

**Janela de conversa:** depois de uma resposta, ele aceita uma continuação por 8 segundos sem a palavra de ativação, e o card mostra que está ouvindo. Precisa dar para desligar.

## Fala

- Sugestão: Piper, com voz em português do Brasil. Gerou 2,9 segundos de áudio em 0,14 segundo, em CPU. Kokoro é alternativa a comparar.
- Fale por frases, assim que cada uma fica pronta. Não espere a resposta inteira.
- Limpe antes de falar: sem Markdown, sem endereços, sem blocos de código. Números, datas e valores por extenso, se a voz ler mal.
- **Interrupção:** com voz detectada por uns 250 ms durante a fala, pare na hora, esvazie o que estava na fila e ouça.
- Respeite a saída e o volume que o usuário já usa.

## Privacidade

- Antes da ativação, o áudio existe só no buffer de 2 segundos, na memória.
- Nenhum áudio é salvo, nem para depuração, sem o usuário ligar isso de propósito.
- **Mudo encerra a captura de verdade.** O indicador de microfone do sistema deve apagar.
- O texto do que foi dito não vai para o log por padrão.
- No README de uso, lembre que outras pessoas no ambiente também são ouvidas.

## Tempos a perseguir

Metas para uma máquina com placa de vídeo razoável. Meça e registre os números reais.

| Trecho | Meta |
|---|---|
| Voz até a onda se mover | 100 ms |
| Palavra de ativação até o card abrir | 300 ms |
| Fim da fala até o texto pronto | 700 ms |
| Fim da fala até a primeira palavra da resposta simples | 2 s |
| Interromper a fala do assistente | 300 ms |
