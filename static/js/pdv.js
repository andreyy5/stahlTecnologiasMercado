/*
 * PDV: monta o carrinho e os pagamentos. Sem regra de negócio: o servidor recalcula preço,
 * total, troco e taxa ao finalizar (apps/vendas/services.py::finalizar_venda).
 *
 * Dinheiro em centavos (inteiros) e quantidade em milésimos (inteiros): nada de float.
 * O carrinho fica no localStorage: se a página recarregar, a venda volta.
 */
(function () {
  "use strict";

  const DESKTOP = window.matchMedia("(min-width: 1024px)");
  const CEDULAS = [1000, 2000, 5000, 10000];

  // ------------------------------------------------------------ números (inteiros)
  function centavos(texto) {
    const [inteiro, fracao = ""] = String(texto || "0").replace(",", ".").split(".");
    return Number(inteiro || 0) * 100 + Number((fracao + "00").slice(0, 2));
  }
  function milesimos(texto) {
    const limpo = String(texto || "").trim().replace(",", ".");
    if (!/^\d*(\.\d{0,3})?$/.test(limpo) || limpo === "" || limpo === ".") return null;
    const [inteiro, fracao = ""] = limpo.split(".");
    return Number(inteiro || 0) * 1000 + Number((fracao + "000").slice(0, 3));
  }
  function decimal(valor, casas) {
    const base = 10 ** casas;
    return `${Math.floor(valor / base)}.${String(valor % base).padStart(casas, "0")}`;
  }
  function moeda(c) {
    return "R$ " + window.Stahl.formatarCentavos(String(Math.max(0, Math.round(c))));
  }
  function qtdTexto(mil) {
    const inteiro = Math.floor(mil / 1000);
    const resto = mil % 1000;
    const base = String(inteiro).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    return resto ? `${base},${String(resto).padStart(3, "0").replace(/0+$/, "")}` : base;
  }
  // "10,5" -> 1050 (centésimos de ponto percentual)
  function basePontos(texto) {
    const [inteiro, fracao = ""] = String(texto || "0").replace(",", ".").split(".");
    return Number(inteiro || 0) * 100 + Number((fracao + "00").slice(0, 2));
  }
  function novaChave() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  }
  function ler(chave) {
    try {
      return JSON.parse(localStorage.getItem(chave) || "null");
    } catch (e) {
      return null;
    }
  }
  function gravar(chave, valor) {
    try {
      if (valor === null) localStorage.removeItem(chave);
      else localStorage.setItem(chave, JSON.stringify(valor));
    } catch (e) {
      /* sem localStorage: segue sem guardar */
    }
  }

  // Reinicia a animação curta de um elemento (classe .pdv-pulo em input.css).
  function pular(elemento) {
    if (!elemento) return;
    elemento.classList.remove("pdv-pulo");
    void elemento.offsetWidth;
    elemento.classList.add("pdv-pulo");
  }

  // ------------------------------------------------------------ sons (WebAudio, sem arquivo)
  let audio = null;
  function bipe(ok) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      const osc = audio.createOscillator();
      const ganho = audio.createGain();
      osc.type = "square";
      osc.frequency.value = ok ? 1250 : 220;
      ganho.gain.value = 0.04;
      osc.connect(ganho).connect(audio.destination);
      osc.start();
      osc.stop(audio.currentTime + (ok ? 0.07 : 0.22));
    } catch (e) {
      /* sem áudio */
    }
  }

  document.addEventListener("alpine:init", () => {
    window.Alpine.data("pdv", () => ({
      cfg: JSON.parse(document.getElementById("dados-pdv").textContent),
      itens: [],
      pagamentos: [],
      descontoGeral: 0,
      chave: novaChave(),
      selecionado: -1,
      ultimo: null,
      termo: "",
      opcoes: [],
      termoOpcoes: "", // termo que gerou as opções (resultado atrasado não vale)
      indice: -1,
      naoAchado: null,
      buscando: false,
      cobrando: false,
      aba: "favoritos",
      categoria: null,
      enviando: false,
      som: true,
      sucesso: null,
      desconto: { alvo: "venda", modo: "valor", valor: "" },
      avulso: { descricao: "", preco: 0, quantidade: "1" },
      pin: "",
      cedulas: CEDULAS,
      cliente: null,
      cli: { termo: "", opcoes: [], indice: -1, buscou: false, novo: false, nome: "", telefone: "", erro: "", existente: null, enviando: false },
      _timer: null,
      _timerCli: null,
      _seq: 0,
      _seqCli: 0,

      // ---------------------------------------------------- ciclo de vida
      init() {
        this.chaveLocal = `stahl:pdv:${this.cfg.usuario}`;
        this.som = ler("stahl:pdv:som") !== false;
        const salvo = ler(this.chaveLocal);
        if (salvo && Array.isArray(salvo.itens)) {
          this.cliente = salvo.cliente || null;
          if (salvo.itens.length) {
            this.itens = salvo.itens;
            this.pagamentos = salvo.pagamentos || [];
            this.descontoGeral = salvo.descontoGeral || 0;
            this.chave = salvo.chave || novaChave();
            window.Stahl.toast("A venda em andamento foi recuperada.", "info");
          }
        }
        if (!this.cfg.favoritos.length) this.aba = "carrinho";
        window.Alpine.effect(() => this.salvar());
        // Efeito visual: o total dá um pulinho quando muda.
        this.$watch("total", () => [this.$refs.total, this.$refs.totalBarra].forEach(pular));
        this.$nextTick(() => this.focarBusca());
      },
      salvar() {
        const estado = {
          itens: this.itens,
          pagamentos: this.pagamentos,
          descontoGeral: this.descontoGeral,
          chave: this.chave,
          cliente: this.cliente,
        };
        const vazio = !this.itens.length && !this.cliente;
        gravar(this.chaveLocal, vazio ? null : JSON.parse(JSON.stringify(estado)));
      },
      focarBusca() {
        if (DESKTOP.matches && !document.querySelector("dialog[open]")) this.$refs.busca.focus();
      },
      alternarSom() {
        this.som = !this.som;
        gravar("stahl:pdv:som", this.som);
      },
      bip(ok) {
        if (this.som) bipe(ok);
      },

      // ---------------------------------------------------- formatação para o template
      moeda,
      qtdTexto,
      // Cor de cada forma de pagamento (tokens de categoria): só visual.
      corForma(tipo) {
        return { dinheiro: "verde", pix: "ciano", debito: "azul", credito: "roxo" }[tipo] || "cinza";
      },
      formaEscolhida(forma) {
        return this.pagamentos.some((p) => p.formaId === forma.id);
      },
      precoC(produto) {
        return centavos(produto.preco);
      },
      estoqueTexto(produto) {
        const texto = String(produto.estoque || "0");
        const negativo = texto.startsWith("-");
        const mil = milesimos(negativo ? texto.slice(1) : texto) || 0;
        return (negativo && mil ? "-" : "") + qtdTexto(mil);
      },
      bruto(item) {
        return Math.round((item.preco * item.qtd) / 1000);
      },
      totalItem(item) {
        return this.bruto(item) - (item.desc || 0);
      },
      get subtotal() {
        return this.itens.reduce((s, i) => s + this.bruto(i), 0);
      },
      get descontoItens() {
        return this.itens.reduce((s, i) => s + (i.desc || 0), 0);
      },
      get descontoTotal() {
        return this.descontoItens + this.descontoGeral;
      },
      get total() {
        return Math.max(0, this.subtotal - this.descontoTotal);
      },
      get quantidadeItens() {
        return this.itens.length;
      },
      get pago() {
        return this.pagamentos.reduce((s, p) => s + (p.valor || 0), 0);
      },
      get falta() {
        return Math.max(0, this.total - this.pago);
      },
      get troco() {
        return Math.max(0, this.pago - this.total);
      },
      get emDinheiro() {
        return this.pagamentos.filter((p) => p.troco).reduce((s, p) => s + (p.valor || 0), 0);
      },
      get trocoInvalido() {
        return this.troco > this.emDinheiro;
      },
      get podeFinalizar() {
        return this.itens.length && this.total > 0 && this.pago >= this.total && !this.trocoInvalido;
      },
      get descontoPct() {
        return this.subtotal ? (this.descontoTotal * 10000) / this.subtotal : 0;
      },
      get precisaPin() {
        return !this.cfg.admin && this.descontoPct > basePontos(this.cfg.descontoMax);
      },
      get favoritosVisiveis() {
        return this.categoria
          ? this.cfg.favoritos.filter((p) => p.categoria === this.categoria)
          : this.cfg.favoritos;
      },

      // ---------------------------------------------------- busca e leitura
      aoDigitar() {
        this.naoAchado = null;
        clearTimeout(this._timer);
        const busca = this.termo.replace(/^\s*\d+(?:[.,]\d+)?\s*\*/, "").trim();
        // Nome: lista a partir de 2 letras. Código: a partir de 4 dígitos (o leitor digita
        // tudo e manda Enter antes da pausa, então ele nunca espera a lista).
        if (busca.length < 2 || (/^\d+$/.test(busca) && busca.length < 4)) {
          this.opcoes = [];
          this.indice = -1;
          return;
        }
        this._timer = setTimeout(() => this.listar(), 150);
      },
      async listar() {
        const seq = ++this._seq;
        const url = `${this.cfg.urls.buscar}?modo=lista&q=${encodeURIComponent(this.termo)}`;
        try {
          const dados = await (await fetch(url, { headers: { Accept: "application/json" } })).json();
          if (seq !== this._seq) return;
          this.opcoes = dados.opcoes;
          this.termoOpcoes = this.termo;
          this.indice = this.opcoes.length ? 0 : -1;
        } catch (e) {
          /* sem rede: o Enter tenta de novo */
        }
      },
      moverOpcao(direcao) {
        if (!this.opcoes.length) return;
        this.indice = (this.indice + direcao + this.opcoes.length) % this.opcoes.length;
        this.$nextTick(() =>
          document.getElementById(`opcao-${this.indice}`)?.scrollIntoView({ block: "nearest" }),
        );
      },
      async confirmarBusca() {
        clearTimeout(this._timer);
        // Só vale a opção marcada se a lista é do que está digitado agora.
        if (this.opcoes.length && this.indice >= 0 && this.termoOpcoes === this.termo) {
          return this.escolher(this.opcoes[this.indice]);
        }
        const termo = this.termo.trim();
        if (!termo) return;
        await this.consultar(termo);
      },
      async consultar(termo, produtoId) {
        this._seq++;
        this.buscando = true;
        let url = `${this.cfg.urls.buscar}?q=${encodeURIComponent(termo)}`;
        if (produtoId) url += `&produto=${produtoId}`;
        try {
          const resposta = await fetch(url, { headers: { Accept: "application/json" } });
          const dados = await resposta.json();
          if (dados.produto) {
            this.adicionar(dados.produto, milesimos(dados.quantidade) || 1000);
          } else if (dados.opcoes.length) {
            this.opcoes = dados.opcoes;
            this.termoOpcoes = this.termo;
            this.indice = 0;
            this.bip(false);
          } else {
            this.bip(false);
            this.opcoes = [];
            this.naoAchado = { termo: dados.termo, codigo: dados.codigoNovo };
          }
        } catch (e) {
          this.bip(false);
          window.Stahl.toast("Sem conexão com o servidor. Tente de novo.", "erro");
        } finally {
          this.buscando = false;
        }
      },
      escolher(produto) {
        const mult = this.termo.match(/^\s*(\d+(?:[.,]\d+)?)\s*\*/);
        this.adicionar(produto, (mult && milesimos(mult[1])) || 1000);
      },
      async lerCamera() {
        const codigo = await window.Stahl.lerCodigo();
        if (!codigo) return;
        const mult = this.termo.match(/^\s*(\d+(?:[.,]\d+)?)\s*\*/);
        await this.consultar((mult ? `${mult[1]}*` : "") + codigo);
      },
      limparBusca() {
        this.termo = "";
        this.opcoes = [];
        this.termoOpcoes = "";
        this.indice = -1;
        this.naoAchado = null;
      },

      // ---------------------------------------------------- carrinho
      adicionar(produto, qtd) {
        const preco = centavos(produto.preco);
        let indice = this.itens.findIndex((i) => i.id === produto.id && !i.desc);
        if (indice >= 0) {
          this.itens[indice].qtd += qtd;
        } else {
          this.itens.push({
            k: novaChave(),
            id: produto.id,
            nome: produto.nome,
            unidade: produto.unidade,
            imagem: produto.imagem || null,
            cor: produto.cor || "cinza",
            preco,
            qtd,
            desc: 0,
          });
          indice = this.itens.length - 1;
        }
        const item = this.itens[indice];
        this.selecionado = indice;
        this.marcar(item.k);
        this.bip(true);
        this.limparBusca();
        if (milesimos(produto.estoque) !== null && milesimos(produto.estoque) < item.qtd) {
          window.Stahl.toast(`${produto.nome}: o estoque do sistema não cobre essa quantidade.`, "aviso");
        }
        this.$nextTick(() => {
          document.getElementById(`item-${item.k}`)?.scrollIntoView({ block: "nearest" });
          this.focarBusca();
        });
      },
      moverItem(direcao) {
        if (!this.itens.length) return;
        const total = this.itens.length;
        this.selecionado = this.selecionado < 0 ? total - 1 : (this.selecionado + direcao + total) % total;
        const item = this.itens[this.selecionado];
        this.$nextTick(() => document.getElementById(`item-${item.k}`)?.scrollIntoView({ block: "nearest" }));
      },
      marcar(k) {
        this.ultimo = null;
        this.$nextTick(() => (this.ultimo = k));
      },
      mudarQtd(indice, delta) {
        const item = this.itens[indice];
        const nova = item.qtd + delta * 1000;
        if (nova <= 0) return this.remover(indice);
        item.qtd = nova;
        this.limitarDesconto(item);
      },
      definirQtd(indice, texto) {
        const item = this.itens[indice];
        const nova = milesimos(texto);
        if (nova === null || nova <= 0) return;
        item.qtd = nova;
        this.limitarDesconto(item);
      },
      limitarDesconto(item) {
        item.desc = Math.min(item.desc || 0, this.bruto(item));
        this.descontoGeral = Math.min(this.descontoGeral, this.subtotal - this.descontoItens);
      },
      remover(indice) {
        if (indice < 0 || indice >= this.itens.length) return;
        this.itens.splice(indice, 1);
        this.selecionado = Math.min(indice, this.itens.length - 1);
        this.descontoGeral = Math.min(this.descontoGeral, this.subtotal - this.descontoItens);
        if (!this.itens.length) this.pagamentos = [];
        this.focarBusca();
      },
      novaVenda() {
        this.itens = [];
        this.pagamentos = [];
        this.descontoGeral = 0;
        this.chave = novaChave();
        this.cliente = null;
        this.selecionado = -1;
        this.cobrando = false;
        this.sucesso = null;
        this.pin = "";
        this.limparBusca();
        this.fechar("modal-limpar");
        this.$nextTick(() => this.focarBusca());
      },

      // ---------------------------------------------------- diálogos
      abrir(id) {
        const dialogo = document.getElementById(id);
        if (dialogo && !dialogo.open) dialogo.showModal();
      },
      fechar(id) {
        const dialogo = document.getElementById(id);
        if (dialogo && dialogo.open) dialogo.close();
        this.$nextTick(() => this.focarBusca());
      },
      abrirDesconto() {
        if (!this.itens.length) return this.bip(false);
        const item = this.itens[this.selecionado];
        this.desconto = { alvo: item ? "item" : "venda", modo: "valor", valor: "" };
        this.abrir("modal-desconto");
        this.$nextTick(() => document.getElementById("desconto-valor")?.focus());
      },
      aplicarDesconto() {
        const item = this.desconto.alvo === "item" ? this.itens[this.selecionado] : null;
        const base = item ? this.bruto(item) : this.subtotal - this.descontoItens;
        let valor =
          this.desconto.modo === "pct"
            ? Math.round((base * basePontos(this.desconto.valor)) / 10000)
            : centavos(this.desconto.valor);
        valor = Math.max(0, Math.min(valor, base));
        if (item) {
          item.desc = valor;
          this.descontoGeral = Math.min(this.descontoGeral, this.subtotal - this.descontoItens);
        } else {
          this.descontoGeral = valor;
        }
        this.fechar("modal-desconto");
        if (this.precisaPin) window.Stahl.toast("Desconto acima do limite: vai pedir o PIN do administrador.", "aviso");
      },
      abrirAvulso() {
        this.avulso = { descricao: "", preco: 0, quantidade: "1" };
        this.naoAchado = null;
        this.abrir("modal-avulso");
        this.$nextTick(() => document.getElementById("avulso-descricao")?.focus());
      },
      lancarAvulso() {
        const qtd = milesimos(this.avulso.quantidade);
        const descricao = this.avulso.descricao.trim();
        if (!descricao || this.avulso.preco <= 0 || !qtd) {
          this.bip(false);
          return window.Stahl.toast("Informe descrição, preço e quantidade.", "erro");
        }
        this.itens.push({
          k: novaChave(),
          id: null,
          nome: descricao,
          unidade: "UN",
          preco: this.avulso.preco,
          qtd,
          desc: 0,
          avulso: true,
        });
        this.selecionado = this.itens.length - 1;
        this.marcar(this.itens[this.selecionado].k);
        this.bip(true);
        this.limparBusca();
        this.fechar("modal-avulso");
      },

      // ---------------------------------------------------- cliente (F3, opcional)
      abrirCliente() {
        this.cli = { termo: "", opcoes: [], indice: -1, buscou: false, novo: false, nome: "", telefone: "", erro: "", existente: null, enviando: false };
        this.abrir("modal-cliente");
        this.$nextTick(() => document.getElementById("cliente-busca")?.focus());
      },
      digitarCliente() {
        clearTimeout(this._timerCli);
        if (this.cli.termo.trim().length < 2) {
          this.cli.opcoes = [];
          this.cli.indice = -1;
          this.cli.buscou = false;
          return;
        }
        this._timerCli = setTimeout(() => this.buscarCliente(), 150);
      },
      async buscarCliente() {
        const seq = ++this._seqCli;
        const url = `${this.cfg.urls.buscarCliente}?formato=json&q=${encodeURIComponent(this.cli.termo.trim())}`;
        try {
          const dados = await (await fetch(url, { headers: { Accept: "application/json" } })).json();
          if (seq !== this._seqCli) return;
          this.cli.opcoes = dados.clientes;
          this.cli.indice = dados.clientes.length ? 0 : -1;
          this.cli.buscou = true;
        } catch (e) {
          window.Stahl.toast("Sem conexão com o servidor. Tente de novo.", "erro");
        }
      },
      moverCliente(direcao) {
        const total = this.cli.opcoes.length;
        if (!total) return;
        this.cli.indice = (this.cli.indice + direcao + total) % total;
        this.$nextTick(() =>
          document.getElementById(`cliente-${this.cli.indice}`)?.scrollIntoView({ block: "nearest" }),
        );
      },
      async confirmarCliente() {
        clearTimeout(this._timerCli);
        if (!this.cli.buscou && this.cli.termo.trim().length >= 2) await this.buscarCliente();
        if (this.cli.indice >= 0) return this.escolherCliente(this.cli.opcoes[this.cli.indice]);
        this.novoCliente();
      },
      escolherCliente(cliente) {
        this.cliente = { id: cliente.id, nome: cliente.nome, apelido: cliente.apelido || "", telefone: cliente.telefone || "" };
        this.bip(true);
        this.fechar("modal-cliente");
      },
      removerCliente() {
        this.cliente = null;
        this.focarBusca();
      },
      novoCliente() {
        const termo = this.cli.termo.trim();
        const soNumeros = /^[\d\s()+-]+$/.test(termo);
        this.cli.novo = true;
        this.cli.erro = "";
        this.cli.existente = null;
        this.cli.nome = soNumeros ? "" : termo;
        this.cli.telefone = soNumeros ? termo : "";
        this.$nextTick(() => document.getElementById(this.cli.nome ? "cliente-telefone" : "cliente-nome")?.focus());
      },
      async salvarCliente() {
        if (this.cli.enviando) return;
        if (this.cli.nome.trim().length < 2) {
          this.cli.erro = "Informe o nome do cliente.";
          return document.getElementById("cliente-nome")?.focus();
        }
        this.cli.enviando = true;
        this.cli.erro = "";
        this.cli.existente = null;
        const corpo = new FormData();
        corpo.append("nome", this.cli.nome);
        corpo.append("telefone", this.cli.telefone);
        try {
          const resposta = await fetch(this.cfg.urls.clienteRapido, {
            method: "POST",
            headers: {
              Accept: "application/json",
              "X-CSRFToken": document.querySelector("meta[name=csrf-token]").content,
            },
            body: corpo,
          });
          if (!(resposta.headers.get("Content-Type") || "").includes("json")) throw new Error("sessao");
          const dados = await resposta.json();
          if (!dados.ok) {
            this.bip(false);
            this.cli.erro = dados.erro;
            this.cli.existente = dados.existente;
            return;
          }
          window.Stahl.toast(`Cliente “${dados.cliente.nome}” cadastrado.`, "sucesso");
          this.escolherCliente(dados.cliente);
        } catch (e) {
          this.bip(false);
          this.cli.erro = "Sem conexão com o servidor. Tente de novo.";
        } finally {
          this.cli.enviando = false;
        }
      },
      digitarCentavos(evento, alvo, campo) {
        const digitos = evento.target.value.replace(/\D/g, "").slice(0, 11);
        alvo[campo] = Number(digitos || 0);
        evento.target.value = window.Stahl.formatarCentavos(String(alvo[campo]));
      },
      cursorNoFim(evento) {
        const campo = evento.target;
        const fim = () => campo.setSelectionRange(campo.value.length, campo.value.length);
        fim();
        requestAnimationFrame(fim);
      },

      // ---------------------------------------------------- pagamento
      cobrar() {
        if (!this.itens.length) {
          this.bip(false);
          return this.focarBusca();
        }
        this.cobrando = true;
        this.$nextTick(() => {
          const alvo = this.pagamentos.length
            ? document.getElementById(`pag-${this.pagamentos[this.pagamentos.length - 1].k}`)
            : document.querySelector("[data-forma]");
          alvo?.focus();
        });
      },
      adicionarPagamento(forma) {
        if (!this.itens.length) return this.bip(false);
        const existente = this.pagamentos.find((p) => p.formaId === forma.id && !forma.cartao);
        const pagamento = existente || {
          k: novaChave(),
          formaId: forma.id,
          nome: forma.nome,
          tipo: forma.tipo,
          troco: forma.troco,
          cartao: forma.cartao,
          parcelasMax: forma.parcelasMax,
          valor: 0,
          parcelas: 1,
          bandeira: "",
        };
        if (!existente) {
          pagamento.valor = this.falta;
          this.pagamentos.push(pagamento);
          // Pix com QR ligado em Configurações: já mostra o QR com o valor que falta.
          if (pagamento.tipo === "pix" && this.cfg.pix && pagamento.valor > 0) {
            this.abrirPix(pagamento);
            return;
          }
        }
        this.cobrando = true;
        this.$nextTick(() => {
          const campo = document.getElementById(`pag-${pagamento.k}`);
          if (campo) {
            campo.focus();
            campo.select();
          }
        });
      },
      // QR do Pix (só exibição): o valor vem do pagamento; a venda é recalculada ao finalizar.
      async abrirPix(pagamento) {
        if (!this.cfg.pix || !(pagamento.valor > 0)) return;
        const corpo = document.getElementById("modal-pix-corpo");
        corpo.innerHTML = '<p class="py-12 text-center text-sm text-muted">Gerando o QR Code...</p>';
        this.abrir("modal-pix");
        try {
          const resposta = await fetch(`${this.cfg.urls.pix}?centavos=${Math.round(pagamento.valor)}`);
          if (!resposta.ok) throw new Error(String(resposta.status));
          corpo.innerHTML = await resposta.text();
        } catch {
          corpo.innerHTML =
            '<p class="py-12 text-center text-sm">Não foi possível gerar o QR Code. Confira a conexão e tente de novo.</p>';
        }
      },
      removerPagamento(indice) {
        this.pagamentos.splice(indice, 1);
      },
      cedula(pagamento, valor) {
        pagamento.valor = valor;
      },
      atalhoForma(evento) {
        const forma = this.cfg.formas.find((f) => f.atalho && f.atalho === evento.key);
        if (!forma) return false;
        evento.preventDefault();
        this.adicionarPagamento(forma);
        return true;
      },

      // ---------------------------------------------------- finalizar
      async finalizar() {
        if (this.enviando) return;
        if (!this.itens.length) return this.bip(false);
        if (!this.pagamentos.length) {
          // Atalho: sem pagamento escolhido, F10 cobra em dinheiro o valor exato.
          const dinheiro = this.cfg.formas.find((f) => f.troco);
          if (!dinheiro) return this.cobrar();
          this.adicionarPagamento(dinheiro);
        }
        if (!this.podeFinalizar) {
          this.bip(false);
          return window.Stahl.toast(
            this.trocoInvalido ? "Troco só sai do dinheiro." : `Faltam ${moeda(this.falta)}.`,
            "erro",
          );
        }
        if (this.precisaPin && !this.pin) return this.pedirPin();
        await this.enviar();
      },
      pedirPin() {
        this.pin = "";
        this.abrir("modal-pin");
        this.$nextTick(() => document.getElementById("pin-admin")?.focus());
      },
      async confirmarPin() {
        if (!this.pin) return;
        document.getElementById("modal-pin")?.close();
        await this.enviar();
      },
      async enviar() {
        this.enviando = true;
        const corpo = {
          chave: this.chave,
          cliente_id: this.cliente ? this.cliente.id : null,
          desconto: decimal(this.descontoGeral, 2),
          pin: this.pin,
          itens: this.itens.map((i) => ({
            produto_id: i.id,
            quantidade: decimal(i.qtd, 3),
            desconto: decimal(i.desc || 0, 2),
            descricao: i.id ? "" : i.nome,
            preco: i.id ? null : decimal(i.preco, 2),
          })),
          pagamentos: this.pagamentos.map((p) => ({
            forma_id: p.formaId,
            valor: decimal(p.valor || 0, 2),
            parcelas: p.parcelas,
            bandeira: p.bandeira,
          })),
        };
        try {
          const resposta = await fetch(this.cfg.urls.finalizar, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Accept: "application/json",
              "X-CSRFToken": document.querySelector("meta[name=csrf-token]").content,
            },
            body: JSON.stringify(corpo),
          });
          const tipo = resposta.headers.get("Content-Type") || "";
          if (!tipo.includes("json")) throw new Error("sessao");
          const dados = await resposta.json();
          if (!dados.ok) {
            this.pin = "";
            this.bip(false);
            window.Stahl.toast(dados.erro, "erro");
            if (dados.precisaPin) this.pedirPin();
            return;
          }
          this.bip(true);
          (dados.avisos || []).forEach((a) => window.Stahl.toast(a, "aviso"));
          this.sucesso = {
            numero: dados.venda.numero,
            total: centavos(dados.venda.total),
            troco: centavos(dados.venda.troco),
            urlCupom: dados.urlCupom,
            cliente: this.cliente ? this.cliente.nome : "",
          };
          this.itens = [];
          this.pagamentos = [];
          this.descontoGeral = 0;
          this.chave = novaChave();
          this.cliente = null;
          this.pin = "";
          this.cobrando = false;
          this.$nextTick(() => this.$refs.novaVenda?.focus());
        } catch (e) {
          this.bip(false);
          window.Stahl.toast(
            e.message === "sessao"
              ? "Sua sessão expirou. Entre de novo: o carrinho continua salvo."
              : "Sem conexão: a venda não foi registrada. Tente de novo (não duplica).",
            "erro",
          );
        } finally {
          this.enviando = false;
        }
      },
      imprimirCupom() {
        if (this.sucesso) window.open(`${this.sucesso.urlCupom}?imprimir=1`, "cupom", "width=420,height=700");
      },

      // ---------------------------------------------------- teclado
      teclado(evento) {
        const tecla = evento.key;
        const aberto = document.querySelector("dialog[open]");
        if (this.sucesso) {
          if (tecla === "Enter" && !aberto) {
            evento.preventDefault();
            this.novaVenda();
          }
          return;
        }
        if (aberto) return; // o diálogo cuida do próprio teclado (Esc fecha)
        const emCampo = evento.target.matches("input, textarea, select");
        const acoes = {
          F2: () => this.focarBuscaForcado(),
          F3: () => this.abrirCliente(),
          F4: () => this.abrirDesconto(),
          F6: () => this.abrir("modal-caixa"),
          F8: () => this.cobrar(),
          F10: () => this.finalizar(),
        };
        if (acoes[tecla]) {
          evento.preventDefault();
          return acoes[tecla]();
        }
        if (tecla === "Delete" && (evento.ctrlKey || evento.metaKey)) {
          evento.preventDefault();
          if (this.itens.length) this.abrir("modal-limpar");
          return;
        }
        if (tecla === "Delete" && (!emCampo || (evento.target === this.$refs.busca && !this.termo))) {
          evento.preventDefault();
          return this.remover(this.selecionado);
        }
        if (tecla === "Escape") {
          if (this.opcoes.length || this.naoAchado) return this.limparBusca();
          if (this.cobrando) {
            this.cobrando = false;
            return this.focarBusca();
          }
        }
        if (!emCampo && this.cobrando) this.atalhoForma(evento);
      },
      focarBuscaForcado() {
        this.cobrando = false;
        this.$refs.busca.focus();
        this.$refs.busca.select();
      },
    }));
  });
})();
