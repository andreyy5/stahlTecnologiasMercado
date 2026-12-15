/*
 * Campo de produto com sugestões (InputProduto, components/form/widgets/produto.html).
 *
 * - Digitou 2+ letras: busca (150 ms de pausa) e mostra a lista. ↑/↓ navegam, Enter escolhe.
 * - Leitor USB: digita números rápido e manda Enter. Com só números, nada fica marcado, então
 *   o Enter manda o código como sempre (o servidor resolve código, fardo e "3*código").
 * - Escolher uma sugestão troca o texto pelo código do produto (mantendo o "3*" do
 *   multiplicador) e dispara `codigo-lido`, como se tivesse bipado.
 * Nada de regra de negócio aqui: só ajuda a achar o produto.
 */
(function () {
  "use strict";

  const ATRASO_MS = 150;
  const MULTIPLICADOR = /^\s*(\d+(?:[.,]\d+)?)\s*\*\s*/;

  function moeda(valor) {
    return Number(valor).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  function quantidade(valor) {
    return Number(valor).toLocaleString("pt-BR", { maximumFractionDigits: 3 });
  }

  document.addEventListener("alpine:init", () => {
    window.Alpine.data("campoProduto", (url) => ({
      itens: [],
      ativo: -1,
      aberto: false,
      carregando: false,
      termo: "",
      espera: null,
      controle: null,

      partes() {
        const texto = this.$refs.campo.value;
        const achou = texto.match(MULTIPLICADOR);
        return { prefixo: achou ? achou[0].replace(/\s+/g, "") : "", termo: texto.replace(MULTIPLICADOR, "").trim() };
      },

      digitou(foco = false) {
        const { termo } = this.partes();
        clearTimeout(this.espera);
        if (termo.length < 2) {
          this.fechar();
          return;
        }
        if (foco && this.itens.length && termo === this.termo) {
          this.aberto = true;
          return;
        }
        if (foco) return; // ao voltar o foco não refaz a busca
        this.espera = setTimeout(() => this.buscar(termo), ATRASO_MS);
      },

      async buscar(termo) {
        if (this.controle) this.controle.abort();
        this.controle = new AbortController();
        this.carregando = true;
        try {
          const resposta = await fetch(`${url}?formato=json&q=${encodeURIComponent(termo)}`, {
            headers: { Accept: "application/json" },
            signal: this.controle.signal,
          });
          if (!resposta.ok) return;
          const dados = await resposta.json();
          // Resposta atrasada (o texto já mudou ou o campo foi confirmado/limpo): ignora.
          if (dados.termo !== this.partes().termo) return;
          this.termo = dados.termo;
          this.itens = dados.produtos.map((p) => ({
            ...p,
            preco: moeda(p.preco_venda),
            estoque: quantidade(p.estoque_atual),
          }));
          // Digitou nome: a 1ª sugestão já vem marcada. Só números (leitor): nada marcado.
          this.ativo = this.itens.length && !/^\d+$/.test(termo) ? 0 : -1;
          this.aberto = document.activeElement === this.$refs.campo;
        } catch (erro) {
          if (erro.name !== "AbortError") this.fechar();
        } finally {
          this.carregando = false;
        }
      },

      mover(passo) {
        if (!this.aberto) {
          if (this.itens.length && this.partes().termo === this.termo) this.aberto = true;
          return;
        }
        const total = this.itens.length;
        if (!total) return;
        this.ativo = (this.ativo + passo + total) % total;
        this.$nextTick(() => {
          const opcao = this.$root.querySelector('[role="option"][aria-selected="true"]');
          if (opcao) opcao.scrollIntoView({ block: "nearest" });
        });
      },

      enter() {
        if (this.aberto && this.ativo >= 0 && this.partes().termo === this.termo) {
          this.escolher(this.ativo);
          return;
        }
        this.confirmar();
      },

      escolher(indice) {
        const produto = this.itens[indice];
        if (!produto) return;
        const campo = this.$refs.campo;
        campo.value = this.partes().prefixo + produto.codigo;
        this.$dispatch("produto-escolhido", { produto });
        this.confirmar();
      },

      confirmar() {
        clearTimeout(this.espera);
        if (this.controle) this.controle.abort();
        this.fechar();
        const campo = this.$refs.campo;
        campo.dispatchEvent(
          new CustomEvent("codigo-lido", { bubbles: true, detail: { codigo: campo.value.trim() } }),
        );
      },

      fechar() {
        this.aberto = false;
        this.ativo = -1;
      },

      async abrirCamera() {
        const codigo = await window.Stahl.lerCodigo();
        if (!codigo) return;
        const campo = this.$refs.campo;
        campo.value = codigo;
        campo.focus();
        this.confirmar();
      },
    }));
  });
})();
