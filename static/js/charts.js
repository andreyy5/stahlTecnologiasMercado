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
        xaxis: eixoX(dados.rotulos),
      };
    },

    // Faturamento por dia (ou mês); o tooltip traz também o número de vendas.
    serie(dados, escuro) {
      return {
        ...base(escuro),
        chart: { ...base(escuro).chart, type: "bar", height: 300 },
        series: [{ name: "Faturamento", data: numeros(dados.valores) }],
        colors: [token("primary")],
        plotOptions: { bar: { columnWidth: "70%", borderRadius: 3 } },
        xaxis: eixoX(dados.rotulos),
        tooltip: {
          ...base(escuro).tooltip,
          y: {
            formatter: (valor, { dataPointIndex }) => {
              const n = dados.quantidades[dataPointIndex];
              return `${moeda(valor)} · ${n} venda${n === 1 ? "" : "s"}`;
            },
          },
        },
      };
    },

    // Participação (formas de pagamento, segmentos de clientes).
    rosca(dados, escuro) {
      return {
        ...base(escuro),
        chart: { ...base(escuro).chart, type: "donut", height: 280 },
        series: numeros(dados.valores),
        labels: dados.rotulos,
        colors: dados.cores ? dados.cores.map(corCategoria) : PALETA.map(corCategoria),
        stroke: { colors: [token("surface")], width: 2 },
        legend: { ...base(escuro).legend, position: "bottom", horizontalAlign: "center" },
        plotOptions: {
          pie: {
            donut: {
              size: "62%",
              labels: {
                show: true,
                value: { color: token("text"), formatter: (v) => moedaCurta(Number(v)) },
                total: {
                  show: true,
                  label: "Total",
                  color: token("text-muted"),
                  formatter: (w) => moedaCurta(w.globals.seriesTotals.reduce((a, b) => a + b, 0)),
                },
              },
            },
          },
        },
      };
    },

    // Barras horizontais com a cor de cada categoria.
    barras(dados, escuro) {
      return {
        ...base(escuro),
        chart: { ...base(escuro).chart, type: "bar", height: Math.max(160, dados.rotulos.length * 34 + 40) },
        series: [{ name: "Valor", data: numeros(dados.valores) }],
        colors: dados.cores ? dados.cores.map(corCategoria) : [token("primary")],
        plotOptions: { bar: { horizontal: true, distributed: true, borderRadius: 3, barHeight: "65%" } },
        legend: { show: false },
        xaxis: { categories: dados.rotulos, tickAmount: 4, labels: { formatter: moedaCurta } },
        yaxis: { labels: { style: { colors: token("text") } } },
      };
    },

    // Mapa de calor dia da semana × hora (número de vendas).
    calor(dados, escuro) {
      return {
        ...base(escuro),
        chart: { ...base(escuro).chart, type: "heatmap", height: dados.altura || 300 },
        series: dados.series.map((linha) => ({
          name: linha.name,
          data: linha.data.map((y, i) => ({ x: dados.horas[i], y })),
        })),
        colors: [token("primary")],
        plotOptions: { heatmap: { radius: 3, enableShades: true, shadeIntensity: 0.6 } },
        stroke: { width: 2, colors: [token("surface")] },
        xaxis: { labels: { rotate: 0, hideOverlappingLabels: true } },
        yaxis: { labels: { style: { colors: token("text") } } },
        tooltip: {
          theme: escuro ? "dark" : "light",
          y: { formatter: (n) => `${n} venda${n === 1 ? "" : "s"}` },
        },
      };
    },

    // DRE mês a mês: receita líquida e despesas (barras), resultado (linha).
    evolucao(dados, escuro) {
      return {
        ...base(escuro),
        chart: { ...base(escuro).chart, type: "line", height: 300 },
        series: [
          { name: "Receita líquida", type: "bar", data: numeros(dados.receita) },
          { name: "Lucro bruto", type: "bar", data: numeros(dados.lucro) },
          { name: "Despesas e perdas", type: "bar", data: numeros(dados.despesas) },
          { name: "Resultado", type: "line", data: numeros(dados.resultado) },
        ],
        colors: [token("cat-azul"), token("success"), token("danger"), token("text")],
        stroke: { width: [0, 0, 0, 2.5], curve: "straight" },
        markers: { size: 3 },
        plotOptions: { bar: { columnWidth: "70%", borderRadius: 3 } },
        xaxis: eixoX(dados.rotulos),
      };
    },

    // Previsão do mês: realizado, esperado para os dias que faltam e a meta diária.
    previsao(dados, escuro) {
      const series = [
        { name: "Realizado", type: "bar", data: numeros(dados.realizado) },
        { name: "Esperado", type: "bar", data: numeros(dados.esperado) },
      ];
      const cores = [token("primary"), token("text-muted")];
      if (dados.meta) {
        series.push({ name: "Meta do dia", type: "line", data: dados.rotulos.map(() => Number(dados.meta)) });
        cores.push(token("warning"));
      }
      return {
        ...base(escuro),
        chart: { ...base(escuro).chart, type: "line", height: 300, stacked: false },
        series,
        colors: cores,
        fill: { opacity: [1, 0.35, 1] },
        stroke: { width: [0, 0, 2], dashArray: [0, 0, 5], curve: "straight" },
        markers: { size: 0 },
        plotOptions: { bar: { columnWidth: "70%", borderRadius: 3 } },
        xaxis: eixoX(dados.rotulos),
      };
    },
  };

  // Ordem das cores quando o dado não traz a cor de categoria.
  const PALETA = ["azul", "verde", "ambar", "roxo", "ciano", "laranja", "rosa", "cinza", "indigo", "lima", "fucsia", "marrom", "grafite"];

  function corCategoria(nome) {
    return token(`cat-${nome || "cinza"}`) || token("primary");
  }

  // null (dias que ainda não chegaram) fica null: Number(null) daria 0.
  function numeros(lista) {
    return lista.map((v) => (v === null ? null : Number(v)));
  }

  // Eixo de categorias: em tela estreita mostra só um rótulo a cada N (o tooltip mostra todos).
  function eixoX(rotulos) {
    const maximo = window.innerWidth < 640 ? 6 : 12;
    const passo = Math.ceil(rotulos.length / maximo);
    return {
      categories: rotulos,
      labels: {
        rotate: 0,
        hideOverlappingLabels: true,
        formatter: (valor) => (passo <= 1 || rotulos.indexOf(valor) % passo === 0 ? valor : ""),
      },
      axisBorder: { color: token("border") },
      axisTicks: { color: token("border") },
    };
  }

  function desenhar(alvo) {
    const dados = JSON.parse(document.getElementById(alvo.dataset.dados).textContent);
    const escuro = document.documentElement.classList.contains("dark");
    const opcoes = TIPOS[alvo.dataset.grafico](dados, escuro);
    const rotulos = opcoes.xaxis && opcoes.xaxis.categories;
    if (rotulos && opcoes.xaxis.labels && opcoes.xaxis.labels.formatter && !opcoes.plotOptions?.bar?.horizontal) {
      // O título do tooltip usa o rótulo completo, mesmo quando o eixo o esconde.
      opcoes.tooltip = { ...opcoes.tooltip, x: { formatter: (v, o) => rotulos[o?.dataPointIndex] ?? v } };
    }
    const grafico = new window.ApexCharts(alvo, opcoes);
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
