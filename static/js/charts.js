/*
 * Gráficos (ApexCharts, vendorizado). Cores vêm dos tokens do tema (CSS variables) e o
 * gráfico é refeito ao trocar de tema (evento "tema-alterado" do theme.js).
 *
 * Uso: <div data-grafico="fluxo" data-dados="id-do-json-script"></div>
 * Os números chegam prontos do servidor (texto decimal); aqui só se desenha.
 */
(function () {
  "use strict";

  const ativos = [];
  const semMovimento = window.matchMedia("(prefers-reduced-motion: reduce)");

  function token(nome) {
    return getComputedStyle(document.documentElement).getPropertyValue(`--${nome}`).trim();
  }

  function moeda(valor) {
    return (
      "R$ " +
      Number(valor).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    );
  }

  function moedaCurta(valor) {
    const abs = Math.abs(valor);
    if (abs >= 1000) {
      return "R$ " + (valor / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mil";
    }
    return "R$ " + Number(valor).toLocaleString("pt-BR", { maximumFractionDigits: 0 });
  }

  function base(escuro) {
    return {
      chart: {
        fontFamily: "inherit",
        foreColor: token("text-muted"),
        background: "transparent",
        toolbar: { show: false },
        zoom: { enabled: false },
        animations: { enabled: !semMovimento.matches, speed: 250 },
      },
      theme: { mode: escuro ? "dark" : "light" },
      grid: { borderColor: token("border"), strokeDashArray: 3 },
      dataLabels: { enabled: false },
      legend: { position: "top", horizontalAlign: "left", labels: { colors: token("text") } },
      tooltip: { theme: escuro ? "dark" : "light", y: { formatter: moeda } },
      yaxis: { labels: { formatter: moedaCurta } },
    };
  }

  const TIPOS = {
    // Fluxo de caixa: entradas x saídas (barras), contas a pagar (barras) e saldo acumulado (linha).
    fluxo(dados, escuro) {
      // null (dias que ainda não chegaram) fica null: Number(null) daria 0 e a linha despencaria.
      const numeros = (lista) => lista.map((v) => (v === null ? null : Number(v)));
      return {
        ...base(escuro),
        chart: { ...base(escuro).chart, type: "line", height: 320, stacked: false },
        series: [
          { name: "Entradas", type: "bar", data: numeros(dados.entradas) },
          { name: "Saídas", type: "bar", data: numeros(dados.saidas) },
          { name: "A pagar", type: "bar", data: numeros(dados.saidas_previstas) },
          { name: "Saldo acumulado", type: "line", data: numeros(dados.acumulado) },
        ],
        colors: [token("success"), token("danger"), token("warning"), token("text")],
        stroke: { width: [0, 0, 0, 2.5], curve: "straight" },
        markers: { size: dados.rotulos.length > 16 ? 0 : 3 },
        plotOptions: { bar: { columnWidth: "65%", borderRadius: 3 } },
        xaxis: {
          categories: dados.rotulos,
          tickAmount: Math.min(dados.rotulos.length, 12),
          labels: { rotate: 0, hideOverlappingLabels: true },
          axisBorder: { color: token("border") },
          axisTicks: { color: token("border") },
        },
      };
    },
  };

  function desenhar(alvo) {
    const dados = JSON.parse(document.getElementById(alvo.dataset.dados).textContent);
    const escuro = document.documentElement.classList.contains("dark");
    const grafico = new window.ApexCharts(alvo, TIPOS[alvo.dataset.grafico](dados, escuro));
    grafico.render();
    return grafico;
  }

  function iniciar(raiz) {
    if (!window.ApexCharts) return;
    raiz.querySelectorAll("[data-grafico]").forEach((alvo) => {
      if (alvo.dataset.desenhado) return;
      alvo.dataset.desenhado = "1";
      ativos.push({ alvo, grafico: desenhar(alvo) });
    });
  }

  window.addEventListener("tema-alterado", () => {
    // Gráficos que saíram da página (troca por HTMX) ficam de fora.
    for (let i = ativos.length - 1; i >= 0; i--) {
      if (!ativos[i].alvo.isConnected) ativos.splice(i, 1);
    }
    ativos.forEach((item) => {
      item.grafico.destroy();
      item.grafico = desenhar(item.alvo);
    });
  });

  document.addEventListener("DOMContentLoaded", () => iniciar(document));
  document.addEventListener("htmx:afterSettle", (evento) => iniciar(evento.target));
})();
