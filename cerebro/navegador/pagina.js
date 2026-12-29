// Roda num mundo isolado: enxerga a página, mas a página não vê nem altera nada daqui.
(() => {
  if (globalThis.sputnik) return;
  const INTERATIVO = 'a[href],button,input:not([type=hidden]),textarea,select,summary,[contenteditable=""],[contenteditable=true],' +
    '[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=option],[role=combobox],' +
    '[role=searchbox],[role=textbox],[onclick]';
  const limpo = (t, n) => (t || '').replace(/\s+/g, ' ').trim().slice(0, n);
  let vistos = [];

  function* todos(raiz) {
    for (const e of raiz.querySelectorAll('*')) { yield e; if (e.shadowRoot) yield* todos(e.shadowRoot); }
  }
  const caixa = e => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, l: r.width, a: r.height }; };
  const naTela = c => c.l > 3 && c.a > 3 && c.y < innerHeight && c.y + c.a > 0 && c.x < innerWidth && c.x + c.l > 0;
  const centro = c => [(Math.max(0, c.x) + Math.min(innerWidth, c.x + c.l)) / 2, (Math.max(0, c.y) + Math.min(innerHeight, c.y + c.a)) / 2];

  function noPonto(x, y) {
    let e = document.elementFromPoint(x, y);
    while (e && e.shadowRoot) { const d = e.shadowRoot.elementFromPoint(x, y); if (!d || d === e) break; e = d; }
    return e;
  }
  const dentro = (e, pai) => { for (; e; e = e.parentNode || e.host) if (e === pai) return true; return false; };
  function alcanca(e, c) {
    const t = noPonto(...centro(c));
    return !!t && (dentro(t, e) || dentro(e, t) && t !== document.body && t !== document.documentElement ||
      [...(e.labels || [])].some(l => dentro(t, l)));
  }

  function nome(e) {
    const por = (e.getAttribute('aria-labelledby') || '').split(' ').map(i => i && document.getElementById(i)?.innerText).filter(Boolean).join(' ');
    const campo = /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName);
    const botao = e.tagName === 'INPUT' && /^(submit|button|reset)$/.test(e.type);
    return limpo(e.getAttribute('aria-label') || por || (botao && e.value) || [...(e.labels || [])].map(l => l.innerText).join(' ') ||
      (!campo && e.innerText) || e.placeholder || e.title || e.querySelector?.('img[alt]')?.alt || e.querySelector?.('svg title')?.textContent ||
      e.getAttribute('name') || '', 90);
  }

  function tipo(e) {
    const p = e.getAttribute('role'), t = e.tagName;
    if (t === 'SELECT') return 'lista';
    if (t === 'TEXTAREA' || e.isContentEditable || p === 'textbox') return 'texto';
    if (t === 'INPUT') return /^(submit|button|reset|image)$/.test(e.type) ? 'botao' : /^(checkbox|radio)$/.test(e.type) ? 'opcao' : 'campo';
    if (p === 'searchbox' || p === 'combobox') return 'campo';
    if (/^(checkbox|radio|switch)$/.test(p)) return 'opcao';
    return t === 'A' && !p || p === 'link' ? 'link' : 'botao';
  }

  function dados(e) {
    const f = e.form || e.closest?.('form'), t = tipo(e), auto = (e.autocomplete || '').toLowerCase();
    const marcas = [e.type, e.name, e.id, e.getAttribute('role'), f?.getAttribute('role'), f?.action, e.placeholder, e.getAttribute('aria-label')].join(' ');
    const busca = /search|busca|pesquis|procur|query/i.test(marcas) || e.name === 'q' || !!e.closest?.('[role=search],search');
    return {
      tipo: t, nome: nome(e), busca, destino: e.tagName === 'A' ? e.href : '',
      secreto: e.type === 'password' || /^cc-|one-time-code|password/.test(auto) || /cvv|cvc|card.?number|numero.?do.?cart/i.test(marcas),
      valor: e.type === 'password' ? '' : limpo(t === 'lista' ? e.selectedOptions?.[0]?.text : t === 'opcao' ? '' : e.isContentEditable ? e.innerText : e.value, 80),
      marcado: t === 'opcao' ? !!(e.checked || e.getAttribute('aria-checked') === 'true') : null,
      opcoes: t === 'lista' ? [...e.options].slice(0, 15).map(o => limpo(o.text, 40)) : [],
      parado: !!e.disabled || e.getAttribute('aria-disabled') === 'true',
      // Mandar um formulário que não é de busca grava alguma coisa do outro lado.
      envia: !!f && !busca && (f.method !== 'get' || !!f.querySelector('input[type=password]')) &&
        (t === 'botao' ? (e.type === 'submit' || e.type === 'image') : t === 'campo'),
    };
  }

  function ver() {
    vistos = [];
    const lista = [], repetidos = new Set();
    for (const e of todos(document)) {
      if (!e.matches(INTERATIVO)) continue;
      const c = caixa(e);
      if (!naTela(c) || getComputedStyle(e).visibility === 'hidden' || !alcanca(e, c)) continue;
      const d = dados(e);
      if (!d.nome && d.tipo !== 'campo' && d.tipo !== 'texto') continue;
      if (vistos.some(v => v !== e && v.contains(e) && nome(v) === d.nome)) continue;     // o botão dentro do link
      const chave = d.tipo + d.nome + d.destino;
      if (d.tipo === 'link' && repetidos.has(chave)) continue;
      repetidos.add(chave);
      vistos.push(e);
      lista.push(d);
      if (vistos.length >= 70) break;
    }
    const pedacos = [], anda = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
    let total = 0, bloco = null;
    for (let n; total < 2200 && (n = anda.nextNode());) {
      const t = limpo(n.textContent, 400), p = n.parentElement;
      if (!t || !p || /^(SCRIPT|STYLE|NOSCRIPT)$/.test(p.tagName) || p.closest('s,del') ||     // preço antigo, riscado
        vistos.some(v => v.contains(p) && (v.tagName !== 'A' || !p.closest('p,li,td,dd,h1,h2,h3,h4') || p.closest('nav,header,footer')))) continue;
      if (pedacos.at(-1)?.trim() === t) continue;
      const r = document.createRange(); r.selectNodeContents(n);
      if (!naTela(caixa(r)) || getComputedStyle(p).visibility === 'hidden') continue;
      const dono = p.closest('p,li,td,h1,h2,h3,h4,div,section,article') || p;
      pedacos.push((dono === bloco || !pedacos.length ? ' ' : '\n') + t); bloco = dono; total += t.length;
    }
    const alto = document.documentElement.scrollHeight, inteiro = ler(0).trim();
    return {
      titulo: limpo(document.title, 120), endereco: location.href, itens: lista, texto: pedacos.join('').trim(),
      inteiro: inteiro.length <= 3000 ? inteiro : '',      // curta: vai toda, para comparar sem rolar
      acima: scrollY > 40, abaixo: scrollY + innerHeight < alto - 40, senha: !!document.querySelector('input[type=password]'),
    };
  }

  function miolo() {       // num catálogo, cada produto é um article: só vale o que está sozinho na página
    const m = document.querySelector('main,[role=main]'), a = document.querySelectorAll('article');
    return m && m.innerText.trim().length > 200 ? m : a.length === 1 && a[0].innerText.length > 200 ? a[0] : document.body;
  }
  function ler(de) {
    const m = miolo();
    let t = m.innerText, ate = 0;
    for (const r of m.querySelectorAll('s,del')) {      // preço antigo, riscado: sem aviso, parece o preço
      const v = r.innerText.trim(), onde = v ? t.indexOf(v, ate) : -1;
      if (onde < 0) continue;
      const novo = `(riscado: ${v})`;
      t = t.slice(0, onde) + novo + t.slice(onde + v.length);
      ate = onde + novo.length;
    }
    return t.replace(/\n{3,}/g, '\n\n').slice(de, de + 5500);
  }
  const parecenca = () => document.readyState + location.href + (document.body?.innerText.length || 0) + document.querySelectorAll('*').length;

  function alvo(i) {
    const e = vistos[i];
    if (!e || !e.isConnected) return null;
    let c = caixa(e);
    if (!naTela(c) || c.y < 0 || c.y + c.a > innerHeight) { e.scrollIntoView({ block: 'center', behavior: 'instant' }); c = caixa(e); }
    const [x, y] = centro(c);
    return { ...dados(e), x, y, campos: preenchidos(e) };
  }
  function preenchidos(e) {
    const f = e.form || e.closest?.('form');
    return f ? [...f.elements].filter(c => /^(INPUT|TEXTAREA|SELECT)$/.test(c.tagName) && !/hidden|submit|button|password/.test(c.type)).map(dados)
      .filter(d => d.valor && !d.secreto).slice(0, 15).map(d => `${d.nome || 'campo'}: ${d.valor}`) : [];
  }
  function escolher(i, texto) {
    const e = vistos[i], n = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
    const o = [...(e?.options || [])].find(o => n(o.text) === n(texto)) || [...(e?.options || [])].find(o => n(o.text).includes(n(texto)));
    if (!o) return false;
    e.value = o.value;
    for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, { bubbles: true }));
    return true;
  }
  // Há campo de busca que ignora o Enter de fora. Só para formulário que apenas consulta.
  function buscar(i) {
    const f = vistos[i]?.form;
    if (!f || f.method !== 'get' || !dados(vistos[i]).busca) return false;
    f.requestSubmit();
    return true;
  }
  const limpar = i => { const e = vistos[i]; e.focus(); if (e.select) e.select(); else getSelection().selectAllChildren(e); };
  // Para o motor da extensão, que não tem como mandar um clique ou tecla de verdade: os mesmos avisos, na mesma ordem.
  function tocar(i, x, y) {
    const e = vistos[i], ali = noPonto(x, y), alvo = ali && dentro(ali, e) ? ali : e;
    const o = { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, button: 0, detail: 1 };
    const p = { ...o, pointerId: 1, pointerType: 'mouse', isPrimary: true };
    for (const n of ['over', 'move']) { alvo.dispatchEvent(new PointerEvent('pointer' + n, p)); alvo.dispatchEvent(new MouseEvent('mouse' + n, o)); }
    alvo.dispatchEvent(new PointerEvent('pointerdown', { ...p, buttons: 1 }));
    if (alvo.dispatchEvent(new MouseEvent('mousedown', { ...o, buttons: 1 }))) e.focus({ preventScroll: true });
    alvo.dispatchEvent(new PointerEvent('pointerup', p));
    alvo.dispatchEvent(new MouseEvent('mouseup', o));
    const link = e.closest('a[href]');
    if (link && link.target && !/^_(self|top|parent)$/.test(link.target)) {
      let barrado = false;
      const ver = c => { barrado = c.defaultPrevented; c.preventDefault(); };
      addEventListener('click', ver, { once: true });
      alvo.click();
      removeEventListener('click', ver);
      return barrado ? null : link.href;
    }
    alvo.click();
    return null;
  }
  function digitar(i, texto) {
    const e = vistos[i];
    limpar(i);
    if (document.execCommand('insertText', false, texto) && (e.isContentEditable || e.value === texto)) return;
    const molde = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
    if (e.isContentEditable) e.textContent = texto; else Object.getOwnPropertyDescriptor(molde.prototype, 'value').set.call(e, texto);
    for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, { bubbles: true }));
  }
  function enter(i) {
    const e = vistos[i], o = { bubbles: true, cancelable: true, composed: true, key: 'Enter', code: 'Enter', keyCode: 13, which: 13 };
    const seguiu = e.dispatchEvent(new KeyboardEvent('keydown', o)) && e.dispatchEvent(new KeyboardEvent('keypress', o));
    e.dispatchEvent(new KeyboardEvent('keyup', o));
    if (!seguiu || !e.isConnected || !e.form || e.tagName !== 'INPUT') return;
    const botao = [...e.form.elements].find(b => b.type === 'submit' && !b.disabled);
    if (botao) botao.click(); else e.form.requestSubmit();
  }
  function rolar(quanto) {
    const mexe = e => e.scrollHeight > e.clientHeight + 40 && /auto|scroll/.test(getComputedStyle(e).overflowY);
    let e = noPonto(innerWidth / 2, innerHeight / 2);
    while (e && !mexe(e)) e = e.parentElement;
    const quem = e && e !== document.body && e !== document.documentElement ? e : document.scrollingElement;
    const antes = quem.scrollTop;
    quem.scrollBy({ top: quanto * innerHeight * 0.85, behavior: 'instant' });
    return quem.scrollTop !== antes;
  }

  // Os vídeos de uma página do YouTube, na ordem da tela, sem anúncios. Viram a lista numerada.
  function videos() {
    const por = new Map();
    for (const e of document.querySelectorAll('a[href*="/watch?v="]')) {
      const c = caixa(e), id = new URL(e.href).searchParams.get('v');
      if (!id || c.l < 4 || c.a < 4 || /^\d+(:\d+)+/.test(nome(e)) || e.closest('ytd-ad-slot-renderer,ytd-in-feed-ad-layout-renderer,ytd-promoted-video-renderer')) continue;
      if (!por.has(id) || nome(e).length > nome(por.get(id)).length) por.set(id, e);
    }
    vistos = [...por.values()].filter(e => nome(e)).slice(0, 30);
    return vistos.map(dados);
  }
  const tocando = () => { const v = document.querySelector('video'); return !!v && !v.paused && v.readyState > 2; };

  // O ponteiro do Sputnik: um desenho por cima da página, que não recebe clique.
  let seta;
  function ponteiro(x, y, clicou) {
    if (!seta || !seta.isConnected) {
      const casa = document.createElement('div');
      casa.style.cssText = 'all:initial;position:fixed;inset:0;pointer-events:none;z-index:2147483647';
      const dentroDela = casa.attachShadow({ mode: 'closed' });
      const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), p = document.createElementNS(NS, 'path');
      seta = document.createElement('div');
      seta.style.cssText = `position:absolute;left:0;top:0;transform:translate(${x}px,${y}px);transition:transform .35s cubic-bezier(.3,.7,.2,1)`;
      svg.setAttribute('width', 26); svg.setAttribute('height', 30); svg.setAttribute('viewBox', '0 0 26 30');
      svg.style.cssText = 'display:block;filter:drop-shadow(0 2px 4px rgba(0,0,0,.45))';
      p.setAttribute('d', 'M2 2 L2 23 L8 18 L12 27 L16 25 L12 16.5 L20 16 Z');
      p.setAttribute('fill', '#7c5cff'); p.setAttribute('stroke', '#fff'); p.setAttribute('stroke-width', 1.8); p.setAttribute('stroke-linejoin', 'round');
      const nome = document.createElement('div');
      nome.textContent = 'Sputnik';
      nome.style.cssText = 'position:absolute;left:20px;top:22px;padding:2px 7px;border-radius:9px;background:#7c5cff;color:#fff;font:600 11px system-ui,sans-serif';
      svg.append(p); seta.append(svg, nome); dentroDela.append(seta); document.documentElement.append(casa);
      seta.getBoundingClientRect();
    }
    seta.style.transform = `translate(${x}px,${y}px)`;
    if (clicou) {
      const o = document.createElement('div');
      o.style.cssText = `position:absolute;left:${x - 16}px;top:${y - 16}px;width:32px;height:32px;border-radius:50%;border:3px solid #7c5cff;box-sizing:border-box`;
      seta.parentNode.append(o);
      o.animate([{ transform: 'scale(.2)', opacity: 1 }, { transform: 'scale(1.5)', opacity: 0 }], 450).onfinish = () => o.remove();
    }
  }
  globalThis.sputnik = { videos, tocando, onde: () => location.href, ver, ler, alvo, escolher, buscar, limpar, tocar, digitar, enter, rolar, ponteiro, parecenca };
})()
