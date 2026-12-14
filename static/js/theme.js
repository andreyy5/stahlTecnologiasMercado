/*
 * Tema claro/escuro. O script inline no <head> (base_raiz.html) já aplicou o tema antes da
 * pintura; aqui fica a troca pelo usuário, que salva no localStorage e no servidor.
 * Evento disparado a cada troca: window "tema-alterado" { detail: { escuro } } (gráficos).
 */
(function () {
  "use strict";

  const CHAVE = "stahl:tema";
  const html = document.documentElement;
  const midiaEscura = window.matchMedia("(prefers-color-scheme: dark)");

  function ehEscuro(tema) {
    return tema === "escuro" || (tema === "sistema" && midiaEscura.matches);
  }

  function aplicar(tema) {
    const escuro = ehEscuro(tema);
    html.classList.add("trocando-tema");
    html.classList.toggle("dark", escuro);
    html.dataset.tema = tema;
    requestAnimationFrame(() => requestAnimationFrame(() => html.classList.remove("trocando-tema")));
    window.dispatchEvent(new CustomEvent("tema-alterado", { detail: { tema, escuro } }));
    return escuro;
  }

  function salvarNoServidor(tema) {
    const url = document.body && document.body.dataset.urlTema;
    const token = document.querySelector('meta[name="csrf-token"]');
    if (!url || !token) return;
    fetch(url, {
      method: "POST",
      headers: { "X-CSRFToken": token.content },
      body: new URLSearchParams({ tema }),
      credentials: "same-origin",
    }).catch(() => {});
  }

  document.addEventListener("alpine:init", () => {
    window.Alpine.store("tema", {
      valor: html.dataset.tema || "sistema",
      escuro: html.classList.contains("dark"),

      init() {
        midiaEscura.addEventListener("change", () => {
          if (this.valor === "sistema") this.escuro = aplicar("sistema");
        });
      },

      definir(tema) {
        this.valor = tema;
        try {
          localStorage.setItem(CHAVE, tema);
        } catch (e) {
          /* modo privado: segue sem guardar */
        }
        this.escuro = aplicar(tema);
        salvarNoServidor(tema);
      },

      alternar() {
        this.definir(this.escuro ? "claro" : "escuro");
      },
    });
  });
})();
