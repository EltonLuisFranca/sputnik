# 08. Pistas conferidas

Fatos verificados em **28/12/2026**. São atalhos para a sua pesquisa, não exigências. O Arch muda toda semana: confira de novo o que for usar.

**Testado** quer dizer que rodou de verdade, num Linux que não era o Arch de destino, em CPU e com voz sintética. **Lido** quer dizer que está na documentação oficial ou no registro do pacote, sem execução.

## Voz

| Fato | Origem |
|---|---|
| `piper-tts`, `livekit-wakeword`, `onnxruntime` e `faster-whisper` instalam e funcionam juntos no Python 3.13, sem PyTorch | testado |
| O pacote Python do Piper passou a se chamar `piper_tts` na versão 1.9.0. `import piper` está obsoleto | lido; `piper_tts` testado |
| Vozes `pt_BR` do Piper: cadu, edresson, faber e jeff. Só a faber foi testada. O código é GPL-3.0, e cada voz tem licença própria | lido |
| Kokoro tem três vozes em português do Brasil: `pf_dora`, `pm_alex` e `pm_santa` | lido |
| `livekit-wakeword` traz `hey_jarvis.onnx` pronto nas releases. Treinar outra frase usa serviço na nuvem deles e uma placa CUDA | download e uso testados; treino lido |
| O modelo pronto "hey jarvis" marcou de 0,68 a 0,96 com a frase certa em voz sintética brasileira, e no máximo 0,002 ao ouvir "Sputnik" | testado |
| A transcrição acerta mais o nome com a dica `hotwords`: 8 de 9, contra 5 de 9 sem ela (amostra pequena) | testado |
| `openWakeWord` 0.6.0 é de fevereiro de 2024 e depende do `tflite-runtime` no Linux, que só tem pacote até o Python 3.11 | lido no PyPI |
| O pacote `silero-vad` do PyPI puxa o PyTorch. O arquivo ONNX sozinho dispensa | lido; ONNX testado |
| Silero sem as 64 amostras de contexto: máximo de 0,03 numa fala clara. Com elas: 1,0 | testado |
| O `faster-whisper` documenta CUDA 12 e cuDNN 9 para usar a placa. O CUDA do sistema pode ser outro, e há como instalar essas bibliotecas só no ambiente do projeto | lido |
| O `pw-record` grava áudio bruto na saída padrão com `--raw`, `--rate`, `--channels`, `--format` e `--target`. A latência padrão é de 100 ms: reduza com `--latency` para a onda responder rápido | lido |
| O módulo `libpipewire-module-echo-cancel` tem a opção `monitor.mode` | lido |

## Modelos no Ollama

| Fato | Origem |
|---|---|
| Fora do Metal, o padrão é **um** pedido por vez por modelo. `OLLAMA_NUM_PARALLEL` muda isso, e a memória de contexto se multiplica junto | lido |
| `/api/show` informa as capacidades do modelo e as opções de raciocínio | lido |
| Há API de pesquisa e de leitura de página, na nuvem, com chave de conta | lido |

Candidatos com suporte a ferramentas no registro, por tamanho do download. O uso real de memória é maior, por causa do contexto:

| Modelo | Tamanho |
|---|---|
| `granite4:3b` | 2,1 GB |
| `qwen3.5:4b-q4_K_M` | 3,3 GB |
| `gemma4:e4b-it-qat` | 6,1 GB |
| `qwen3.5:9b-q4_K_M` | 6,6 GB |
| `gemma4:12b-it-qat` | 7,2 GB |
| `gpt-oss` | 14 GB |
| `gemma4:26b-a4b-it-qat` | 16 GB |
| `qwen3.6:27b-q4_K_M` | 17 GB |
| `qwen3.8:27b-q4_K_M` | 18 GB |

Nenhum foi testado para este projeto. Os rankings encontrados na internet discordam entre si, então confie na bateria de `07`.

## Interface

| Fato | Origem |
|---|---|
| O Quickshell (QML) está nos repositórios oficiais do Arch e cobre sobreposição em Wayland, área clicável recortada (`mask`), socket Unix, comandos externos (`qs ipc`) e agente do polkit | lido |
| No protocolo `wlr-layer-shell`, a camada *overlay* é a que normalmente aparece sobre tela cheia. A *top* fica abaixo | lido |
| O GNOME não oferece esse protocolo. KWin e os compositores baseados em wlroots oferecem | lido, fonte secundária |
| Há relato de um compositor em que pedir teclado **exclusivo** faz a superfície capturar o mouse inteiro, ignorando a área recortada. Prefira foco sob demanda, só com o campo de texto aberto, e teste os cliques nesse estado | lido, relato sem resposta oficial |
| Compositores mudam o formato de configuração entre versões. Leia a documentação da versão instalada antes de escrever regras ou atalhos | lido |

Não foi confirmado: se a camada *overlay* cobre tela cheia em todos os compositores, e quanto custa manter uma superfície transparente do tamanho do monitor. A fase 1 responde às duas perguntas.

## Fontes

- Quickshell: <https://quickshell.org/> (abra a documentação da versão instalada)
- Ollama, concorrência: <https://docs.ollama.com/faq>
- Ollama, ferramentas: <https://docs.ollama.com/capabilities/tool-calling>
- Ollama, pesquisa: <https://docs.ollama.com/capabilities/web-search>
- LiveKit WakeWord: <https://github.com/livekit/livekit-wakeword>
- Piper: <https://github.com/OHF-Voice/piper1-gpl>
- Vozes do Piper: <https://huggingface.co/rhasspy/piper-voices>
- Vozes do Kokoro: <https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md>
- Silero VAD: <https://github.com/snakers4/silero-vad>
- faster-whisper: <https://github.com/SYSTRAN/faster-whisper>
- PipeWire, cancelamento de eco: <https://docs.pipewire.org/page_module_echo_cancel.html>
- PipeWire, `pw-cat` e `pw-record`: <https://docs.pipewire.org/page_man_pw-cat_1.html>
- Relato sobre teclado exclusivo e mouse: <https://github.com/hyprwm/Hyprland/discussions/14136>
- Polkit: <https://wiki.archlinux.org/title/Polkit>
