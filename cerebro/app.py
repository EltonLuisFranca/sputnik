"""Liga os módulos: socket, estados, modelo, conversa, tarefas, confirmação e voz."""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import re
import signal
import time
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

from cerebro import config as cfg
from cerebro import visao
from cerebro.anotacoes import Anotacoes
from cerebro.capacidades import contar, perguntou
from cerebro.capacidades import ferramenta as o_que_eu_faco
from cerebro.contratos import ErroDeFerramenta, Ferramenta, Voz
from cerebro.ditado import Ditado, quer_ditar
from cerebro.ferramentas.copiados import Copiados
from cerebro.ferramentas.processos import rodar as rodar_programa
from cerebro.ferramentas.programas import simples
from cerebro.memoria import Memoria
from cerebro.memoria import pediu as pediu_para_lembrar
from cerebro.memoria import perguntou as perguntou_da_memoria
from cerebro.nomes import do_momento
from cerebro.navegador import Navegador
from cerebro.nucleo.contexto import limite_de_contexto
from cerebro.nucleo.estados import Estados
from cerebro.nucleo.historico import Historico
from cerebro.nucleo.maestro import Maestro
from cerebro.nucleo.modelo import ErroDoModelo, Modelo, Ollama, ServidorForaDoAr
from cerebro.nucleo.placa import Placa
from cerebro.nucleo.politica import Confirmacoes, Executor
from cerebro.nucleo.resposta import Saida
from cerebro.nucleo.servidor import Cliente, Servidor
from cerebro.nucleo.tarefas import Gerente, Tarefa, gravar_privado
from cerebro.nucleo.vigia import Vigia
from cerebro.precos import Precos
from cerebro.relogio import Relogios
from cerebro.rotina import Rotina
from cerebro.tela_cheia import TelaCheia, entender

log = logging.getLogger("sputnik.app")

VERSAO_PROTOCOLO = 1
ERRO_NA_TELA = 12           # segundos
NAO_ENTENDI_NA_TELA = 4
ERRO_FALADO_ATE = 90        # segundos depois do pedido
REPETIR_ATE = 2             # quantas vezes seguidas pede para repetir e continua ouvindo
OUVIR_CLICADO = 10          # segundos para começar a falar depois do clique
DITADO_PARADO = 90          # segundos sem falar nada: encerra o ditado
OUVINDO_MAXIMO = 40         # rede de segurança, caso a voz não avise que terminou
FALA_MAXIMA = 60
PAUSA_ANTES_DE_AVISAR = 4
PARAR = re.compile(r"^(?:sputnik )?(?:(?:pode |ja )?(?:para|parar|pare|cancela|cancelar|chega|esquece|deixa)"
                   r"(?: (?:isso|de|com|pra|para|la|o|a|procurar|buscar|procura|busca|investigar|por favor))*)$")
REFAZER_ATE = 60            # pedido perdido mais velho que isso não é refeito sozinho


def importar(modulo: str, criador: str, *argumentos: Any) -> Any:
    """Cria a peça de outro módulo. Se ele falta ou quebra, o cérebro segue sem ele."""
    try:
        return getattr(importlib.import_module(modulo), criador)(*argumentos)
    except Exception as e:
        log.error("módulo %s indisponível: %s: %s", modulo, type(e).__name__, e)
        return None


def modo_root_do_sistema() -> str:
    """O modo em vigor, lido a cada decisão do arquivo que só o root escreve. A configuração do
    usuário não entra nisso. Módulo ausente ou leitura com erro valem como `senha`."""
    try:
        from cerebro.root_cliente import modo_root
        return modo_root()
    except Exception as e:
        log.error("modo de root desconhecido, usando senha: %s", type(e).__name__)
        return "senha"


class Cerebro:
    """Também é o `OuvinteVoz`: recebe o que o módulo de voz percebe."""

    def __init__(self, config: dict[str, dict[str, Any]], *, pasta_socket: Path, pasta_estado: Path,
                 modelo: Modelo | None = None, ferramentas: list[Ferramenta] | None = None,
                 voz: Voz | None = None, modo_root: Callable[[], str] = modo_root_do_sistema):
        """`modelo`, `ferramentas`, `voz` e `modo_root` substituem as peças de verdade nos testes."""
        self.config = config
        self.servidor = Servidor(pasta_socket, self._receber,
                                 lambda c: c.enviar({"t": "ola", "v": VERSAO_PROTOCOLO}))
        enviar = self.servidor.transmitir
        self.estados = Estados(enviar)
        self.historico = Historico(pasta_estado / "historico.jsonl", guardar=config["historico"]["guardar"],
                                   limite_kb=config["historico"]["limite_kb"])
        self._pasta_estado = pasta_estado
        self._arquivo_estado = pasta_estado / "nucleo.json"
        self.confirmacoes = Confirmacoes(enviar, self._confirmando)
        self.executor = Executor(self.confirmacoes, modo_root=modo_root, liberadas=config["seguranca"]["liberadas"],
                                 corte=config["tarefas"]["corte_resultado"], mostrar=enviar,
                                 acompanhar=self._acompanhar)
        folga = config["modelo"]["folga_da_placa_mb"]
        placa = self._placa = Placa(folga) if folga else None
        self._ollama: Ollama | None = None
        self.vigia: Vigia | None = None
        if modelo is None:
            self._ollama = Ollama(config["modelo"], placa=placa)
            self._ollama.ao_carregar = lambda: self._acompanhar("carregando o modelo na placa, pode demorar")
            modelo = self.vigia = Vigia(self._ollama, ao_cair=lambda m: self.errar(m, "Tentar de novo"),
                                        ao_voltar=self._modelo_voltou)
        self.saida = Saida(enviar, frases_faladas=config["conversa"]["frases_faladas"], ao_mudar=self._saida_mudou)
        self.gerente = Gerente(config["tarefas"], modelo, self.executor, pasta_estado / "tarefas.json",
                               limite_contexto=limite_de_contexto(config["modelo"], "maximo_tarefas"),
                               transmitir=enviar, ao_terminar=lambda t: self.maestro.avisar(t), ao_mudar=self._atualizar)
        self.memoria = Memoria(pasta_estado / "memoria") if config["memoria"]["ativa"] else None
        self.maestro = Maestro(config, modelo, self.executor, self.gerente, self.saida, ao_mudar=self._atualizar,
                               ao_errar=self.errar, anotar=self.historico.anotar, pausa=self._pausa, memoria=self.memoria)
        self.relogios = Relogios(pasta_estado / "relogios.json", enviar, self._acabou_o_tempo)
        self.ditado = Ditado()
        self.copiados = Copiados()
        self.precos: Precos | None = None
        self.tela_cheia = TelaCheia(config.get("tela_cheia") or {}, (config.get("ferramentas") or {}).get("telas") or {},
                                    self._tela_mudou, placa.apertada if placa else lambda: False)
        self._ferramentas = ferramentas
        self._conexoes: Any = None
        self._navegador: Navegador | None = None
        self.voz = voz
        self._erro: dict | None = None
        self._erro_do_microfone = False
        self._parcial = ""
        self._pedido: dict | None = None    # o último, para o card mostrar
        self._nao_entendidos = 0
        self._ouvir_de_novo = False     # pediu para repetir: escuta assim que terminar de falar
        self._mudo_depois = False       # estava no mudo e clicou para falar: volta ao mudo em seguida
        self._falando = False
        self._por_voz = False           # o último pedido veio por voz
        self._pediu_em = float("-inf")
        self._relogios: dict[str, asyncio.TimerHandle] = {}
        self._soltas: set[asyncio.Task] = set()
        self._servicos: list[asyncio.Task] = []

    # ── ciclo de vida ──

    async def iniciar(self) -> None:
        await self.servidor.iniciar()       # antes de tudo: é o que garante uma instância só
        self.estados.mudo = self._ler_mudo()
        self.gerente.recuperar()
        if self._ferramentas is None:
            self._ferramentas = await self._juntar_ferramentas()
        self._ferramentas = [*self._ferramentas, *self.relogios.ferramentas()]
        if self.memoria:
            self.memoria.iniciar()
        self._ferramentas.append(o_que_eu_faco(self._ferramentas))
        # Tarefa de fundo grava o resultado em disco: conversa de outras pessoas fica fora dela.
        self.gerente.oferecer([f for f in self._ferramentas if not f.privada])
        self.maestro.oferecer(self._ferramentas)
        self._servico(self.saida.falar())
        self._servico(self.maestro.contar_novidades())
        await self.relogios.iniciar()
        if self._conexoes:
            self._conexoes.avisos.por_voz = lambda: self._por_voz
            self._servico(self._conexoes.avisos.vigiar(self._claude_terminou, self._claude_espera))
        if self.vigia:
            self._servico(self.vigia.vigiar())
            self._servico(self._ollama.vigiar_placa())
        if self.voz is None and self.config["voz"]["ativa"]:
            self.voz = importar("cerebro.voz", "criar_voz", self.config)
        if self.voz:
            self._fazer(self._ligar_voz(self.voz))
        self._atualizar()

    async def _juntar_ferramentas(self) -> list[Ferramenta]:
        c = self.config
        todas = list(importar("cerebro.ferramentas", "criar_ferramentas", {**c, **c.get("ferramentas", {})}) or [])
        self._conexoes = importar("cerebro.conexoes", "criar_conexoes", c)
        if self._conexoes:
            await self._conexoes.iniciar()
            todas += self._conexoes.ferramentas()
        await self.copiados.iniciar()
        self.precos = Precos(self._pasta_estado / "precos.json", avisar=self._avisar_calado, buscar=self._buscar_lojas,
                             copiado=self.copiados.ultimo_endereco)
        await self.precos.iniciar()
        todas += self.copiados.ferramentas() + self.precos.ferramentas() + self.tela_cheia.ferramentas()
        if self._conexoes:
            todas += Rotina(c, self._conexoes.ler, self.precos.novidades).ferramentas()
            if (c.get("anotacoes") or {}).get("servidor"):
                todas += Anotacoes(c["anotacoes"], self._conexoes.ler, self._conexoes.escrever,
                                   self._pasta_estado / "anotacoes.json").ferramentas()
        if self._ollama:
            todas += visao.ferramentas(self._olhar, (c.get("ferramentas") or {}).get("telas") or {},
                                       self._placa.livre if self._placa else lambda: None)
        if (c.get("navegador") or {}).get("ativo", True):
            self._navegador = Navegador(c.get("navegador") or {}, (c.get("ferramentas") or {}).get("telas") or {},
                                        olhar=self._olhar if self._ollama else None)
            try:
                await self._navegador.iniciar()
            except OSError as e:
                log.error("a extensão do navegador não terá como se ligar: %s", type(e).__name__)
            todas += self._navegador.ferramentas()
        todas += importar("cerebro.root_cliente", "criar_ferramentas_root", {**c, **c.get("root", {})}) or []
        unicas: dict[str, Ferramenta] = {}
        for f in todas:
            if unicas.setdefault(f.nome, f) is not f:
                log.error("ferramenta repetida ignorada: %s", f.nome)
        log.info("%d ferramentas", len(unicas))
        return list(unicas.values())

    async def _olhar(self, imagem: bytes, pergunta: str) -> str:
        try:
            return await self._ollama.olhar(imagem, pergunta)
        except (ErroDoModelo, ServidorForaDoAr) as e:
            raise ErroDeFerramenta(str(e) or "O modelo está fora do ar. Não consegui olhar.") from e

    async def _buscar_lojas(self, consulta: str) -> list[str]:
        from cerebro.ferramentas.internet import PROVEDORES
        ajustes = {**self.config, **self.config.get("ferramentas", {})}
        provedor = PROVEDORES[ajustes.get("provedor", "searxng")](ajustes)
        return [a.url for a in (await provedor.buscar(consulta, 12, False)).achados]

    def _claude_terminou(self, p: Any, resposta: str) -> None:
        """Um Claude aberto no terminal terminou. Foi pedido, então conta em voz alta se o pedido foi por voz."""
        self.maestro.avisar(Tarefa(p.id, f"Claude Code em {p.projeto}: {p.tarefa[:120]}", externo=True, por_voz=p.por_voz,
                                   situacao="pronta", resultado=resposta or "Terminou sem escrever resposta.", direta=True))
        self._fazer(self._notificar(f"O Claude Code terminou em {p.projeto}."))

    def _claude_espera(self, p: Any) -> None:
        self._avisar_calado(f"O Claude Code em {p.projeto} está esperando você autorizar algo no terminal.")

    def _avisar_calado(self, frase: str) -> None:
        """Aviso que ninguém pediu naquela hora: aparece, mas nunca fala. Pode ter gente dormindo."""
        r = self.saida.nova(por_voz=False)
        r.acrescentar(frase)
        r.terminar()
        self._fazer(self._notificar(frase))

    @staticmethod
    async def _notificar(frase: str) -> None:
        await rodar_programa(["notify-send", "--app-name=Sputnik", "--", "Sputnik", frase], limite_s=5)

    async def _ligar_voz(self, voz: Voz) -> None:
        try:
            if self.estados.mudo:       # antes de iniciar: mudo não abre o microfone nem por um instante
                await voz.mudo(True)
            await voz.iniciar(self)
            self._fazer(self._esperar_nomes())
            self.saida.voz = voz
        except Exception as e:
            log.error("a voz não iniciou: %s: %s", type(e).__name__, e)
            self.voz = None
            self.errar("A voz não iniciou. O texto continua funcionando")

    async def encerrar(self) -> None:
        self.confirmacoes.recusar_todas()
        await self.parar_ditado()
        # A lista de tarefas em andamento fica no disco: no próximo início, aparecem interrompidas.
        self.gerente.congelar()
        await self.maestro.parar()
        await self.gerente.cancelar_todas()
        for t in [*self._servicos, *self._soltas]:
            t.cancel()
        await asyncio.gather(*self._servicos, *self._soltas, return_exceptions=True)
        for r in self._relogios.values():
            r.cancel()
        for peca in (self.relogios, self.precos, self.copiados, self.voz, self._navegador, self._conexoes, self._ollama):
            if peca:
                try:
                    async with asyncio.timeout(5):
                        await peca.encerrar()
                except Exception as e:
                    log.error("encerramento incompleto: %s", type(e).__name__)
        await self.servidor.encerrar()

    def _servico(self, c: Coroutine) -> None:
        t = asyncio.create_task(c)
        t.add_done_callback(self._servico_caiu)
        self._servicos.append(t)

    @staticmethod
    def _servico_caiu(t: asyncio.Task) -> None:
        if not t.cancelled() and (e := t.exception()):
            log.critical("um serviço interno parou: %s", type(e).__name__)

    def _fazer(self, c: Coroutine) -> None:
        """Dispara algo curto sem esperar."""
        t = asyncio.create_task(c)
        self._soltas.add(t)

        def fim(t: asyncio.Task) -> None:
            self._soltas.discard(t)
            if not t.cancelled() and (e := t.exception()):
                log.error("ação interna falhou: %s", type(e).__name__)
        t.add_done_callback(fim)

    def _daqui_a(self, nome: str, segundos: float, acao: Callable[[], None]) -> None:
        """Um relógio por nome: marcar de novo substitui o anterior."""
        self._parar_relogio(nome)
        self._relogios[nome] = asyncio.get_running_loop().call_later(segundos, acao)

    def _parar_relogio(self, nome: str) -> None:
        if r := self._relogios.pop(nome, None):
            r.cancel()

    # ── mensagens do card ──

    def _receber(self, msg: dict, cliente: Cliente) -> None:
        ligado = msg.get("ligado") is True
        match msg["t"]:
            case "sincronizar":
                self._sincronizar(cliente)
            case "pedido":
                if isinstance(msg.get("texto"), str):
                    self.pedir(msg["texto"], por_voz=False)
            case "resposta":
                self.confirmacoes.responder(msg.get("id"), msg.get("ok"))
            case "cancelar":
                self._fazer(self.gerente.cancelar(str(msg.get("id"))))
            case "ouvir":
                self._fazer(self.ouvir_agora())
            case "ditado":
                self._fazer(self.comecar_ditado() if ligado else self.parar_ditado())
            case "tela_cheia":
                self._fazer(self._em_tela_cheia("abrir" if ligado else "fechar", str(msg.get("tela") or "")))
            case "mudo":
                self._mudo_depois = False
                self._fazer(self.mudar_mudo(ligado))
            case "falar":
                if self.voz:
                    self._fazer(self.voz.falar_segurando(ligado))
                elif ligado:
                    self.errar("A voz não está disponível. Escreva o pedido")
            case "parar":
                self._fazer(self.parar_execucao())
            case "parar_fala":
                self._fazer(self.saida.calar())
            case "fechar":
                self._fazer(self.saida.calar())
                self._parar_relogio("resposta")
                self._por_voz = False       # fechou: não abre a janela de conversa
                self.estados.mudar(respondendo=False)
            case "acao_erro":
                self._limpar_erro()
                if not self.maestro.tentar_de_novo() and self.vigia:
                    self.vigia.tentar_agora()
            case "relogio":
                self.relogios.mandar(msg.get("id"), msg.get("acao"))
            case "parar_tudo":
                self._fazer(self._responder_feito(self.parar_tudo(), cliente, msg["t"]))
            case "nova_conversa":
                self.maestro.esquecer()
                cliente.enviar({"t": "feito", "de": msg["t"]})
            case "apagar_historico":
                self.historico.apagar()
                self.maestro.esquecer()
                cliente.enviar({"t": "feito", "de": msg["t"]})
            case outro:
                log.warning("mensagem desconhecida ignorada: %.30r", outro)

    @staticmethod
    async def _responder_feito(acao: Coroutine, cliente: Cliente, de: str) -> None:
        await acao
        cliente.enviar({"t": "feito", "de": de})

    def _sincronizar(self, cliente: Cliente) -> None:
        """Tudo para o card se desenhar do zero. O `ola` na frente manda esquecer o que ele tinha."""
        mensagens = [{"t": "ola", "v": VERSAO_PROTOCOLO}]
        mensagens += self.relogios.mensagens()
        mensagens += [t.mensagem() for t in self.gerente.tarefas.values()]
        if self._pedido:
            mensagens.append(self._pedido)
        if self.saida.em_curso or not self.maestro.pensando:   # pensando: a resposta que existe é a do pedido anterior
            mensagens += self.saida.mensagens()
        if self._erro:
            mensagens.append(self._erro)
        if self.confirmacoes.pendente:
            mensagens.append(self.confirmacoes.pendente)
        mensagens += [{"t": "fala", "ligado": self._falando}, {"t": "ditado", "ligado": self.ditado.ligado},
                      self.tela_cheia.mensagem(), self.estados.mensagem()]
        if self._parcial:
            mensagens.append({"t": "parcial", "texto": self._parcial})
        for m in mensagens:
            cliente.enviar(m)

    # ── ações ──

    async def comecar_ditado(self) -> None:
        if self.ditado.ligado:
            return
        if not self.voz:
            self.errar("A voz não está disponível para o ditado")
            return
        await self.saida.calar()
        if self.estados.mudo:
            self._mudo_depois = True
            await self.voz.mudo(False)
            self.estados.mudar(mudo=False)
        self.copiados.pausado = True        # o que é ditado passa pela área de transferência
        await self.ditado.comecar()
        self._fechar_janela()
        self.estados.mudar(respondendo=False, ouvindo=True)
        self.servidor.transmitir({"t": "ditado", "ligado": True})
        self._parar_relogio("ouvindo")
        self._daqui_a("ditado", DITADO_PARADO, lambda: self._fazer(self.parar_ditado()))
        if not await self.voz.ditar(True):
            await self.parar_ditado()
            self.errar("O microfone não abriu para o ditado")

    async def parar_ditado(self) -> None:
        if not self.ditado.ligado:
            return
        self._parar_relogio("ditado")
        await self.ditado.parar()
        if self.voz:
            await self.voz.ditar(False)
        await asyncio.sleep(0.2)            # o aviso da última cópia ainda está chegando
        self.copiados.pausado = False
        self.servidor.transmitir({"t": "ditado", "ligado": False})
        self._parou_de_ouvir()
        self._voltar_ao_mudo()

    async def _ditou(self, texto: str) -> None:
        self._daqui_a("ditado", DITADO_PARADO, lambda: self._fazer(self.parar_ditado()))
        try:
            if not await self.ditado.frase(texto):
                await self.parar_ditado()
        except ErroDeFerramenta as e:
            await self.parar_ditado()
            self.errar(str(e))

    def _acompanhar(self, linha: str) -> None:
        """Uma linha do modo debug. Só vai para a tela, e só com ele aberto: nunca para disco ou registro."""
        if self.tela_cheia.ligada and self.tela_cheia.debug:
            self.servidor.transmitir({"t": "debug", "texto": linha})

    def ouviu(self, texto: str, comigo: bool) -> None:
        self._acompanhar(f"ouvi \"{texto[:200]}\"" + (", é comigo" if comigo else ", não era comigo"))

    def _tela_mudou(self, msg: dict) -> None:
        self.saida.so_voz = msg["ligado"]       # em tela cheia nada é escrito
        self.servidor.transmitir(msg)

    async def _em_tela_cheia(self, acao: str, tela: str, senao: Callable[[], None] | None = None) -> None:
        try:
            await self.tela_cheia.fazer(acao, tela)
        except ErroDeFerramenta as e:
            if senao:
                senao()
            else:
                self.errar(str(e))

    def pedir(self, texto: str, *, por_voz: bool, direto: bool = True) -> None:
        """`direto`: comandos claros são atendidos na hora, sem passar pelo modelo."""
        if direto and (certo := entender(texto, self.tela_cheia.ligada)):
            self._parou_de_ouvir()
            # "Vai para…" pode ser outra coisa: se não for uma tela, segue como pedido comum.
            outro = (lambda: self.pedir(texto, por_voz=por_voz, direto=False)) if certo[0] == "mover" else None
            self._fazer(self._em_tela_cheia(*certo, outro))
            return
        if self.maestro.pensando and PARAR.match(" ".join(re.findall(r"\w+", simples(texto)))):
            self._parou_de_ouvir()
            self._fazer(self._parar_pedidos(por_voz))
            return
        if self.voz and quer_ditar(texto):
            self._parou_de_ouvir()
            self._fazer(self.comecar_ditado())
            return
        if self.ditado.ligado:
            self._fazer(self.parar_ditado())
        log.info("pedido por %s, %d caracteres", "voz" if por_voz else "texto", len(texto))     # nunca o conteúdo
        por_voz = por_voz or (self.tela_cheia.ligada and self.voz is not None)
        self._por_voz, self._pediu_em = por_voz, time.monotonic()
        self._ouvir_de_novo = False
        self._pedido = {"t": "pedido", "texto": texto, "voz": por_voz}
        self.servidor.transmitir(self._pedido)      # aparece na hora, antes de o modelo começar
        self._limpar_erro()
        if self.estados.janela and self.voz and not por_voz:
            self._fazer(self.voz.abrir_janela(0))       # escreveu em vez de falar: não precisa mais ouvir
        self._fechar_janela()
        self._parar_relogio("resposta")
        self.estados.mudar(respondendo=False, ouvindo=False)
        if self.saida.dizendo or self._falando:
            self._fazer(self.saida.calar())
        da_memoria = direto and self.memoria is not None and perguntou_da_memoria(texto)
        if da_memoria or direto and perguntou(texto):
            dito, lista = self.memoria.contar() if da_memoria else contar(self._ferramentas or (), sem_card=self.tela_cheia.ligada)
            r = self.saida.nova(por_voz)
            r.acrescentar(dito)
            r.so_no_card(lista)
            r.terminar()
            return
        if direto and self.memoria and pediu_para_lembrar(texto):
            self._fazer(self._lembrar(texto, por_voz))
            return
        self.maestro.pedir(texto, por_voz=por_voz)

    async def _lembrar(self, texto: str, por_voz: bool) -> None:
        """Guarda ou apaga um fato, com as palavras da pessoa e só depois do sim dela."""
        try:
            pedido, fazer = self.memoria.preparar(texto)
            dito = fazer() if await self.confirmacoes.pedir(pedido) else "Tudo bem, deixei como estava."
        except ErroDeFerramenta as e:
            dito = str(e)
        except OSError as e:
            log.error("não deu para gravar a memória: %s", type(e).__name__)
            dito = "Não consegui gravar na memória."
        r = self.saida.nova(por_voz)
        r.acrescentar(dito)
        r.terminar()

    async def _parar_pedidos(self, por_voz: bool) -> None:
        self.confirmacoes.recusar_todas()
        await self.maestro.parar()
        r = self.saida.nova(por_voz or self.tela_cheia.ligada)
        r.acrescentar("Parei.")
        r.terminar()

    async def parar_execucao(self) -> None:
        """O botão de parar do card: larga pedidos, tarefas, confirmações e fala. O microfone fica como está.
        Uma resposta que já estava sendo escrita ou lida continua na tela."""
        pensando = self.maestro.pensando
        self._por_voz = self._ouvir_de_novo = False     # clicou para parar: não abre a janela de conversa
        self.confirmacoes.recusar_todas()
        await asyncio.gather(self.saida.calar(), self.maestro.parar(), self.gerente.cancelar_todas(),
                             return_exceptions=True)
        if pensando and not self.maestro.pensando:
            r = self.saida.nova(por_voz=False)
            r.discreta = True       # o card fecha sozinho; a frase só aparece se a pessoa o abriu
            r.acrescentar("Parei.")
            r.terminar()

    async def parar_tudo(self) -> None:
        """Cancela tarefas e ferramentas em uso, recusa confirmações, cala e corta o microfone.
        Cronômetros continuam."""
        self.confirmacoes.recusar_todas()
        await self.parar_ditado()
        await asyncio.gather(self.mudar_mudo(True), self.saida.calar(), self.maestro.parar(),
                             self.gerente.cancelar_todas(), return_exceptions=True)
        self.estados.mudar(respondendo=False, ouvindo=False, percebeu=False)

    async def ouvir_agora(self) -> None:
        """Clicou para falar: escuta uma fala sem precisar chamar, mesmo no mudo."""
        if not self.voz:
            self.errar("A voz não está disponível. Escreva o pedido")
            return
        if self.estados.mudo:
            self._mudo_depois = True
            await self.voz.mudo(False)
            self.estados.mudar(mudo=False)
        await self.voz.ouvir(OUVIR_CLICADO)

    def _voltar_ao_mudo(self) -> None:
        if self._mudo_depois:
            self._mudo_depois = False
            self._fazer(self.mudar_mudo(True))

    async def mudar_mudo(self, ligado: bool) -> None:
        if ligado:
            await self.parar_ditado()
        if self.voz:
            await self.voz.mudo(ligado)
        if ligado:
            self._fechar_janela()
            self._parou_de_ouvir()
            self.onda([], False)
        self.estados.mudar(mudo=ligado, **({"percebeu": False} if ligado else {}))
        try:
            gravar_privado(self._arquivo_estado, json.dumps({"mudo": ligado}))
        except OSError as e:
            log.error("não deu para guardar o mudo: %s", type(e).__name__)

    def _ler_mudo(self) -> bool:
        try:
            return json.loads(self._arquivo_estado.read_text("utf-8")).get("mudo") is True
        except FileNotFoundError:
            return False
        except (OSError, ValueError, AttributeError):
            return True     # na dúvida, microfone fechado

    def errar(self, texto: str, acao: str = "", segundos: float = ERRO_NA_TELA, falar: bool = True) -> None:
        self._erro = {"t": "erro", "texto": texto, "acao": acao}
        self._erro_do_microfone = False
        self.servidor.transmitir(self._erro)
        self.estados.mudar(erro=True)
        # Em tela cheia o erro não aparece escrito: é dito, se responde a um pedido. Sozinho, fica calado.
        if falar and self.tela_cheia.ligada and time.monotonic() - self._pediu_em < ERRO_FALADO_ATE:
            self.saida.dizer(texto)
        self._daqui_a("erro", segundos, self._limpar_erro)

    def _limpar_erro(self) -> None:
        self._parar_relogio("erro")
        self._erro = None
        self.estados.mudar(erro=False)

    async def _modelo_voltou(self) -> None:
        self._limpar_erro()
        if not self.maestro.tentar_de_novo(mais_novo_que=REFAZER_ATE) and self._ollama \
                and self.config["modelo"]["aquecer"]:
            self._fazer(self._ollama.aquecer())

    # ── mudanças internas ──

    def _atualizar(self) -> None:
        self.estados.mudar(pensando=self.maestro.pensando, trabalhando=bool(self.gerente.ativas()))

    def _saida_mudou(self) -> None:
        if self.saida.em_curso:
            self._parar_relogio("resposta")
            self.estados.mudar(respondendo=not self.saida.atual.discreta)
            return
        self._descansar()

    def _descansar(self) -> None:
        """Resposta completa: dá tempo de ler e, se foi por voz, abre a janela de conversa."""
        r = self.saida.atual
        if self.saida.em_curso or not r:
            return
        if self.saida.dizendo:          # `falando(False)` volta aqui; o relógio cobre uma voz que não avisa
            self._daqui_a("fala", FALA_MAXIMA, lambda: self.falando(False))
            return
        self._daqui_a("resposta", max(10, min(60, len(r.texto) / 12)),
                      lambda: self.estados.mudar(respondendo=False))
        segundos = self.config["voz"]["janela_s"]
        if self._por_voz and self.voz and segundos > 0 and not self.estados.mudo and not self.maestro.atendimentos \
                and not self.estados.janela and not self.estados.ativo("ouvindo"):
            self._abrir_janela(segundos)

    def _abrir_janela(self, segundos: float) -> None:
        self.estados.mudar(janela=True)
        self._fazer(self.voz.abrir_janela(segundos))
        self._daqui_a("janela", segundos, self._fechar_janela)

    def _fechar_janela(self) -> None:
        self._parar_relogio("janela")
        self.estados.mudar(janela=False)

    def _confirmando(self, ligado: bool) -> None:
        self.estados.mudar(confirmar=ligado)
        if ligado and self._por_voz:
            self.saida.dizer("Preciso da sua autorização. Confirme no card.")

    def _acabou_o_tempo(self, frase: str) -> None:
        """A pessoa pediu este aviso: aparece e é falado, menos no mudo. Não abre a janela de conversa."""
        self._por_voz = False
        r = self.saida.nova(por_voz=not self.estados.mudo)
        r.acrescentar(frase)
        r.terminar()

    def _pausa(self) -> bool:
        """Dá para falar sem atropelar ninguém?"""
        ocupado = any(map(self.estados.ativo, ("confirmar", "ouvindo", "percebeu")))
        return not (ocupado or self.maestro.atendimentos or self.saida.em_curso or self.saida.dizendo
                    or self._falando or self.estados.janela) \
            and time.monotonic() - self.saida.fim > PAUSA_ANTES_DE_AVISAR

    # ── o que a voz percebe (OuvinteVoz). Nada daqui chega às confirmações. ──

    def onda(self, bandas: list[float], voz: bool) -> None:
        self.servidor.transmitir({"t": "onda", "b": [round(float(b), 3) for b in bandas], "voz": bool(voz)})

    def percebeu(self, falando: bool) -> None:
        self.estados.mudar(percebeu=falando)

    def ativou(self) -> None:
        self._ouvir_de_novo = False
        self._parcial = ""
        self._fechar_janela()
        self._limpar_erro()
        self.maestro.interromper()
        self._fazer(self.saida.calar())
        self.estados.mudar(ouvindo=True)
        self._daqui_a("ouvindo", OUVINDO_MAXIMO, self.desistiu)
        if self._ollama and self.config["modelo"]["aquecer"]:
            self._fazer(self._ollama.adiantar())
        self._fazer(self._esperar_nomes())      # fica pronto enquanto a pessoa ainda fala

    async def _esperar_nomes(self) -> None:
        if self.voz:
            self.voz.esperar(await do_momento(self.memoria.sobre() if self.memoria else ""))

    def parcial(self, texto: str) -> None:
        self._parcial = texto
        self.servidor.transmitir({"t": "parcial", "texto": texto})

    def frase(self, texto: str) -> None:
        if self.ditado.ligado:
            self._parcial = ""
            self.servidor.transmitir({"t": "parcial", "texto": texto})
            self._fazer(self._ditou(texto))
            return
        self._parou_de_ouvir()
        self._nao_entendidos = 0
        if texto.strip():
            self.pedir(texto, por_voz=True)
        self._voltar_ao_mudo()

    def desistiu(self, motivo: str = "") -> None:
        if self.ditado.ligado:          # o microfone fechou no meio
            self._fazer(self.parar_ditado())
            return
        log.info("a escuta terminou sem pedido")
        self._acompanhar("parei de escutar sem entender um pedido" + (f": {motivo}" if motivo else ""))
        self._fechar_janela()
        self._parou_de_ouvir()
        if motivo:
            self.errar(motivo, segundos=NAO_ENTENDI_NA_TELA, falar=False)
            if self.saida.voz and not self.estados.mudo:
                self._nao_entendidos += 1
                self._ouvir_de_novo = self._nao_entendidos <= REPETIR_ATE
                self.saida.dizer(motivo)
                if self._ouvir_de_novo:
                    return              # o mudo, se for o caso, volta depois da nova tentativa
        self._nao_entendidos = 0
        self._voltar_ao_mudo()

    def continua(self, segundos: float) -> None:
        self._parou_de_ouvir()
        self.estados.mudar(janela=True)
        self._daqui_a("janela", segundos, self._fechar_janela)

    def _parou_de_ouvir(self) -> None:
        self._parar_relogio("ouvindo")
        self._parcial = ""
        self.estados.mudar(ouvindo=False)

    def falando(self, ligado: bool) -> None:
        self._parar_relogio("fala")
        if ligado != self._falando:
            self._falando = ligado
            self.servidor.transmitir({"t": "fala", "ligado": ligado})
        if not ligado:
            self.saida.dizendo = False
            if self._ouvir_de_novo:
                self._ouvir_de_novo = False
                if not self.estados.mudo and not self.estados.ativo("ouvindo"):
                    self._abrir_janela(OUVIR_CLICADO)
                    return
            self._descansar()

    def interrompido(self) -> None:
        """Falou por cima: a voz já está gravando a frase, e depois vem `frase` ou `desistiu`."""
        self._acompanhar("parei de falar: ouvi voz por cima")
        self.ativou()

    def microfone(self, disponivel: bool, motivo: str) -> None:
        if disponivel:
            if self._erro_do_microfone:
                self._limpar_erro()
        elif not self.estados.mudo:
            self.errar(motivo or "Microfone desconectado. O texto continua funcionando")
            self._erro_do_microfone = True


async def rodar(config: dict[str, dict[str, Any]]) -> None:
    cerebro = Cerebro(config, pasta_socket=cfg.pasta_socket(), pasta_estado=cfg.pasta_estado())
    fim = asyncio.Event()
    for sinal in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sinal, fim.set)
    await cerebro.iniciar()
    log.info("pronto")
    try:
        await fim.wait()
    finally:
        await cerebro.encerrar()
