/*
 * Comportamentos gerais da interface: layout (menu/drawer), toasts, diálogos, atalhos e
 * campo de moeda. Sem regra de negócio aqui: o servidor sempre recalcula e valida.
 */
(function () {
  "use strict";

  const html = document.documentElement;

  function guardar(chave, valor) {
    try {
      if (valor === null) localStorage.removeItem(chave);
      else localStorage.setItem(chave, valor);
    } catch (e) {
      /* sem localStorage (modo privado): segue sem guardar */
    }
  }

  // ------------------------------------------------------------ dinheiro (sem float)
  // Trabalha com centavos em string de dígitos: "123456" -> "1.234,56" / "1234.56".
  function normalizarCentavos(digitos) {
    const limpo = String(digitos || "").replace(/\D/g, "").replace(/^0+/, "").slice(0, 13);
    return limpo || "0";
  }

  function centavosDeDecimal(texto) {
    const valor = String(texto || "").trim();
    if (!valor) return "0";
    const [inteiro, fracao = ""] = valor.replace(",", ".").split(".");
    return normalizarCentavos(inteiro + (fracao + "00").slice(0, 2));
  }

  function partes(centavos) {
    const s = centavos.padStart(3, "0");
    return [s.slice(0, -2), s.slice(-2)];
  }

  window.Stahl = {
    centavosDeDecimal,
    decimalDeCentavos(centavos) {
      const [inteiro, fracao] = partes(normalizarCentavos(centavos));
      return `${inteiro}.${fracao}`;
    },
    formatarCentavos(centavos) {
      const [inteiro, fracao] = partes(normalizarCentavos(centavos));
      return `${inteiro.replace(/\B(?=(\d{3})+(?!\d))/g, ".")},${fracao}`;
    },
    toast(texto, tipo = "info") {
      window.dispatchEvent(new CustomEvent("toast", { detail: { texto, tipo } }));
    },
  };

  // ------------------------------------------------------------ máscaras (só dígitos)
  function aplicarPadrao(digitos, padrao) {
    let saida = "";
    let i = 0;
    for (const c of padrao) {
      if (i >= digitos.length) break;
      saida += c === "9" ? digitos[i++] : c;
    }
    return saida;
  }

  const MASCARAS = {
    telefone(d) {
      d = d.slice(0, 11);
      if (d.length <= 2) return d.length ? `(${d}` : "";
      return aplicarPadrao(d, d.length === 11 ? "(99) 99999-9999" : "(99) 9999-9999");
    },
    cpf: (d) => aplicarPadrao(d.slice(0, 11), "999.999.999-99"),
    documento: (d) =>
      d.length <= 11
        ? aplicarPadrao(d, "999.999.999-99")
        : aplicarPadrao(d.slice(0, 14), "99.999.999/9999-99"),
  };

  // ------------------------------------------------------------ Alpine
  document.addEventListener("alpine:init", () => {
    const Alpine = window.Alpine;

    Alpine.data("layout", () => ({
      recolhido: html.dataset.menu === "recolhido",

      alternarMenu() {
        this.recolhido = !this.recolhido;
        if (this.recolhido) html.dataset.menu = "recolhido";
        else delete html.dataset.menu;
        guardar("stahl:menu", this.recolhido ? "recolhido" : null);
      },

      abrirBusca() {
        const dialogo = document.getElementById("busca-global");
        if (dialogo && !dialogo.open) {
          dialogo.showModal();
          dialogo.querySelector("input")?.focus();
        }
      },

      atalhos(evento) {
        if ((evento.ctrlKey || evento.metaKey) && evento.key.toLowerCase() === "k") {
          evento.preventDefault();
          this.abrirBusca();
        }
      },
    }));

    Alpine.store("toasts", {
      itens: [],
      sequencia: 0,
      mostrar({ texto, tipo = "info", duracao } = {}) {
        if (!texto) return;
        const id = ++this.sequencia;
        this.itens.push({ id, texto, tipo });
        const tempo = duracao ?? (tipo === "erro" ? 7000 : 4500);
        if (tempo > 0) setTimeout(() => this.fechar(id), tempo);
      },
      fechar(id) {
        this.itens = this.itens.filter((t) => t.id !== id);
      },
    });

    // Busca global (partials/busca_global.html): setas escolhem, Enter abre.
    // O leitor digita rápido e manda Enter antes da busca voltar: nesse caso a busca roda
    // na hora e o primeiro resultado abre assim que chegar.
    Alpine.data("buscaGlobal", () => ({
      indice: -1,
      abrirAoReceber: false,

      itens() {
        return [...this.$root.querySelectorAll("[data-resultado]")];
      },
      termoExibido() {
        const bloco = this.$root.querySelector("[data-termo]");
        return bloco ? bloco.dataset.termo : "";
      },
      destacar() {
        this.itens().forEach((item, i) => {
          const ativo = i === this.indice;
          item.setAttribute("aria-selected", ativo ? "true" : "false");
          if (ativo) item.scrollIntoView({ block: "nearest" });
        });
      },
      mover(direcao) {
        const total = this.itens().length;
        if (!total) return;
        this.indice = (this.indice + direcao + total) % total;
        this.destacar();
      },
      aoReceber() {
        this.indice = this.itens().length ? 0 : -1;
        this.destacar();
        if (this.abrirAoReceber) {
          this.abrirAoReceber = false;
          this.abrir();
        }
      },
      abrir() {
        const termo = this.$refs.campo.value.trim();
        if (!termo) return;
        if (termo !== this.termoExibido()) {
          this.abrirAoReceber = true;
          window.htmx.trigger(this.$refs.campo, "buscar");
          return;
        }
        const alvo = this.itens()[Math.max(this.indice, 0)];
        if (alvo) window.location.href = alvo.href;
      },
    }));

    // Abas com navegação por setas (components/abas.html).
    Alpine.data("abas", (inicial) => ({
      aba: inicial,
      mover(direcao) {
        const botoes = [...this.$el.querySelectorAll('[role="tab"]')];
        const atual = botoes.findIndex((b) => b.dataset.aba === this.aba);
        const proximo = botoes[(atual + direcao + botoes.length) % botoes.length];
        this.aba = proximo.dataset.aba;
        proximo.focus();
      },
    }));

    // Máscara de digitação: x-mascara="telefone" | "cpf" | "documento" (CPF ou CNPJ).
    // Só formata o que aparece; quem valida e normaliza é o servidor.
    Alpine.directive("mascara", (el, { expression }) => {
      const aplicar = () => {
        const fim = el.selectionStart === el.value.length;
        el.value = MASCARAS[expression](el.value.replace(/\D/g, ""));
        if (fim) el.setSelectionRange(el.value.length, el.value.length);
      };
      if (el.value) el.value = MASCARAS[expression](el.value.replace(/\D/g, ""));
      el.addEventListener("input", aplicar);
    });

    Alpine.data("campoMoeda", (inicial) => ({
      centavos: centavosDeDecimal(inicial),
      get valor() {
        return window.Stahl.decimalDeCentavos(this.centavos);
      },
      get exibicao() {
        return window.Stahl.formatarCentavos(this.centavos);
      },
      digitar(evento) {
        this.centavos = normalizarCentavos(evento.target.value);
        evento.target.value = this.exibicao;
      },
      // A digitação entra pela direita: cursor sempre no fim (senão "6000" antes de
      // "0,00" vira 60.000,00).
      cursorNoFim(evento) {
        const campo = evento.target;
        const fim = () => campo.setSelectionRange(campo.value.length, campo.value.length);
        fim();
        requestAnimationFrame(fim); // depois do mouseup, que reposiciona o cursor
      },
    }));
  });

  // ------------------------------------------------------------ toasts
  function mostrarToasts(lista) {
    const store = window.Alpine && window.Alpine.store("toasts");
    if (!store) return;
    (lista || []).forEach((m) => store.mostrar(m));
  }

  // Mensagens do Django em respostas HTMX (HX-Trigger: {"mensagens": {"itens": [...]}}).
  window.addEventListener("mensagens", (e) => mostrarToasts(e.detail && e.detail.itens));
  // Toast disparado pelo próprio front: Stahl.toast("Texto", "sucesso").
  window.addEventListener("toast", (e) => mostrarToasts([e.detail]));

  // Mensagens renderizadas com a página (json_script "mensagens-iniciais").
  document.addEventListener("alpine:initialized", () => {
    const fonte = document.getElementById("mensagens-iniciais");
    if (fonte) mostrarToasts(JSON.parse(fonte.textContent));
  });

  // Falha de rede/servidor em requisições HTMX.
  document.addEventListener("htmx:responseError", (e) => {
    const status = e.detail.xhr ? e.detail.xhr.status : 0;
    const texto =
      status === 403
        ? "Você não tem permissão para esta ação."
        : "Não foi possível concluir a ação. Tente de novo.";
    mostrarToasts([{ texto, tipo: "erro" }]);
  });
  document.addEventListener("htmx:sendError", () =>
    mostrarToasts([{ texto: "Sem conexão com o servidor.", tipo: "erro" }]),
  );

  // ------------------------------------------------------------ diálogos (<dialog>)
  // <button data-abrir-dialogo="id"> abre; [data-fechar-dialogo] fecha; clique no fundo fecha.
  document.addEventListener("click", (e) => {
    const abrir = e.target.closest("[data-abrir-dialogo]");
    if (abrir) {
      const dialogo = document.getElementById(abrir.dataset.abrirDialogo);
      if (dialogo && !dialogo.open) dialogo.showModal();
      return;
    }
    const fechar = e.target.closest("[data-fechar-dialogo]");
    if (fechar) {
      fechar.closest("dialog")?.close();
      return;
    }
    if (e.target instanceof HTMLDialogElement && e.target.open) {
      const r = e.target.getBoundingClientRect();
      const fora =
        e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      if (fora) e.target.close();
    }
  });

  // Gatilhos do servidor (HX-Trigger / HX-Trigger-After-Settle):
  //   {"abrir-dialogo": "id"}, {"fechar-dialogo": "id"}, {"focar": "id"} (foca e seleciona).
  const idDoEvento = (e) => (e.detail && (e.detail.value ?? e.detail.id)) || "";
  window.addEventListener("abrir-dialogo", (e) => {
    const dialogo = document.getElementById(idDoEvento(e));
    if (dialogo && !dialogo.open) dialogo.showModal();
  });
  window.addEventListener("fechar-dialogo", (e) => document.getElementById(idDoEvento(e))?.close());
  window.addEventListener("focar", (e) => {
    const campo = document.getElementById(idDoEvento(e));
    if (!campo) return;
    campo.focus();
    campo.select?.();
  });

  // Campos com data-proximo="id": Enter passa o foco adiante (o change já salva a linha).
  document.addEventListener("keydown", (e) => {
    const destino = e.key === "Enter" && e.target.dataset && e.target.dataset.proximo;
    if (!destino) return;
    e.preventDefault();
    const proximo = document.getElementById(destino);
    if (proximo) {
      proximo.focus();
      proximo.select?.();
    } else {
      e.target.blur();
    }
  });

  // Menu de seção no celular: rola até a aba atual, para ela não ficar escondida na borda.
  document.querySelectorAll(".nav-secao").forEach((menu) => {
    const atual = menu.querySelector(".ativo");
    if (atual && menu.scrollWidth > menu.clientWidth) {
      const esquerda = atual.getBoundingClientRect().left - menu.getBoundingClientRect().left;
      menu.scrollLeft += esquerda - (menu.clientWidth - atual.offsetWidth) / 2;
    }
  });

  // PWA: o service worker só existe fora do desenvolvimento (data-service-worker no <html>).
  // O navegador só aceita em https (Tailscale) ou em localhost; no http do Wi-Fi ele ignora.
  const urlServiceWorker = html.dataset.serviceWorker;
  if (urlServiceWorker && "serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register(urlServiceWorker, { scope: "/" }).catch(() => {});
    });
  }
})();
