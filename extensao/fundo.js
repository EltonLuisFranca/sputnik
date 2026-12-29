// Recebe ordens da ponte local e só mexe nas abas que abriu aqui. As outras janelas da pessoa não são tocadas.
let porta = null, janela = null, abas = [];
const atual = () => abas[abas.length - 1];
const dizer = m => porta?.postMessage(m);

async function noDocumento(codigo) {
  const aba = atual();
  if (aba === undefined) throw new Error('O navegador foi fechado.');
  const rodar = o => browser.tabs.executeScript(aba, { runAt: 'document_end', ...o });
  const [pronto] = await rodar({ code: 'typeof sputnik' });
  if (pronto === 'undefined') await rodar({ file: 'pagina.js' });
  return (await rodar({ code: codigo }))[0];
}

function navegar(aba, url) {
  return new Promise(fim => {
    const largar = erro => {
      clearTimeout(prazo);
      browser.webNavigation.onDOMContentLoaded.removeListener(chegou);
      browser.webNavigation.onErrorOccurred.removeListener(falhou);
      fim(erro);
    };
    const chegou = d => { if (d.tabId === aba && d.frameId === 0) largar(''); };
    // "Abortado" é só um redirecionamento, que continua sozinho.
    const falhou = d => { if (d.tabId === aba && d.frameId === 0 && !/2152398850|804b0002|ABORT/i.test(d.error)) largar(d.error || 'erro'); };
    const prazo = setTimeout(() => largar(''), 20000);
    browser.webNavigation.onDOMContentLoaded.addListener(chegou);
    browser.webNavigation.onErrorOccurred.addListener(falhou);
    browser.tabs.update(aba, { url });
  });
}

const ORDENS = {
  async abrir_janela() {
    const j = await browser.windows.create({ url: 'about:blank' });
    janela = j.id;
    abas = [(j.tabs || await browser.tabs.query({ windowId: j.id }))[0].id];
  },
  ir: m => navegar(atual(), m.url),
  js: m => noDocumento(m.codigo),
  async clicar(m) {
    // Um link que abre outra aba seria barrado como propaganda, porque o clique não vem do mouse: a aba é aberta daqui.
    const nova = await noDocumento(`sputnik.tocar(${Number(m.item)}, ${Number(m.x)}, ${Number(m.y)})`);
    if (typeof nova === 'string' && /^https?:/.test(nova)) await browser.tabs.create({ url: nova, windowId: janela, openerTabId: atual() });
  },
  async voltar() {
    if (await noDocumento('history.length') < 2) return false;
    await browser.tabs.goBack(atual());
    return true;
  },
  foto: () => browser.tabs.captureTab(atual(), { format: 'png' }),
  fechar: () => browser.windows.remove(janela),
};

async function receber(m) {
  try {
    dizer({ id: m.id, valor: await ORDENS[m.metodo](m) ?? null });
  } catch (e) {
    dizer({ id: m.id, erro: String(e?.message || e) });
  }
}

browser.tabs.onCreated.addListener(a => { if (a.openerTabId !== undefined && a.openerTabId === atual()) abas.push(a.id); });
browser.tabs.onRemoved.addListener(id => {
  if (!abas.includes(id)) return;
  abas = abas.filter(a => a !== id);
  if (!abas.length) { janela = null; dizer({ evento: 'fechou' }); }
});

function ligar() {
  porta = browser.runtime.connectNative('sputnik');
  porta.onMessage.addListener(receber);
  porta.onDisconnect.addListener(() => { porta = null; setTimeout(ligar, 30000); });
}
ligar();
