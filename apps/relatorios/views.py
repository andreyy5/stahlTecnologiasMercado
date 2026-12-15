"""Telas dos relatórios (só admin). Cada uma chama um service e mostra o resultado; com
?exportar=csv, devolve as mesmas tabelas num CSV que abre no Excel."""

from django.views.generic import TemplateView

from apps.core.mixins import AdminRequiredMixin, FiltroPeriodoMixin, PageTitleMixin

from .exportar import Tabela, resposta_csv
from .services import (
    relatorio_clientes,
    relatorio_estoque,
    relatorio_financeiro,
    relatorio_produtos,
    relatorio_projecoes,
    relatorio_vendas,
)
from .services.projecoes import COBERTURA_ALVO

TRILHA = ("Relatórios", "relatorios:inicio")
OPCOES_DIAS_PARADO = (30, 60, 90)
OPCOES_COBERTURA = (7, 15, 30)
RELATORIOS = [
    (
        "vendas",
        "Vendas",
        "receipt-text",
        "Faturamento, ticket médio, formas de pagamento, horários de pico e operadores.",
    ),
    (
        "produtos",
        "Produtos",
        "package",
        "Mais vendidos, curva ABC, margem por produto e categoria, produtos parados.",
    ),
    (
        "financeiro",
        "Financeiro (DRE)",
        "scale",
        "Receita, custo, despesas e o resultado do mês; quebras e sobras de caixa.",
    ),
    (
        "estoque",
        "Estoque",
        "warehouse",
        "Estoque valorizado, entradas e saídas, perdas, giro e dias de cobertura.",
    ),
    (
        "clientes",
        "Clientes",
        "users",
        "Quem mais compra, quem sumiu e a segmentação dos clientes.",
    ),
    (
        "projecoes",
        "Projeções",
        "telescope",
        "Previsão do mês, produtos que vão acabar, sugestão de compra e ponto de equilíbrio.",
    ),
]
ABAS = [(chave, rotulo, icone) for chave, rotulo, icone, _ in RELATORIOS]


def _str(valor):
    return None if valor is None else str(valor)


def _inteiro_da_query(request, nome, opcoes, padrao):
    try:
        valor = int(request.GET.get(nome, ""))
    except ValueError:
        return padrao
    return valor if valor in opcoes else padrao


class RelatoriosInicioView(AdminRequiredMixin, PageTitleMixin, TemplateView):
    template_name = "relatorios/inicio.html"
    page_title = "Relatórios"
    extra_context = {"cartoes_relatorios": RELATORIOS}


class RelatorioView(AdminRequiredMixin, PageTitleMixin, FiltroPeriodoMixin, TemplateView):
    """Base: trilha, aba atual e exportação. Subclasses implementam `calcular` e `tabelas`."""

    aba = ""
    arquivo = ""
    usa_periodo = True

    def get_breadcrumbs(self):
        return [TRILHA, (self.page_title, None)]

    def calcular(self):
        raise NotImplementedError

    def graficos(self, relatorio) -> dict:
        return {}

    def tabelas(self, relatorio) -> list[Tabela]:
        raise NotImplementedError

    def get(self, request, *args, **kwargs):
        if request.GET.get("exportar") == "csv":
            relatorio = self.calcular()
            if self.usa_periodo:
                nome = (
                    f"{self.arquivo}-{self.periodo.inicio:%Y-%m-%d}-a-{self.periodo.fim:%Y-%m-%d}"
                )
                inicio, fim = self.periodo.inicio, self.periodo.fim
                cabecalho = [f"{self.page_title}: {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"]
            else:
                nome, cabecalho = self.arquivo, [self.page_title]
            return resposta_csv(nome, self.tabelas(relatorio), cabecalho=cabecalho)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        relatorio = self.calcular()
        anterior = self.periodo.anterior()
        if anterior.inicio == anterior.fim:
            comparacao = f"vs. {anterior.inicio:%d/%m}"
        else:
            comparacao = f"vs. {anterior.inicio:%d/%m} a {anterior.fim:%d/%m}"
        kwargs.update(
            r=relatorio,
            aba=self.aba,
            abas_relatorios=ABAS,
            usa_periodo=self.usa_periodo,
            comparacao=comparacao,
            graficos=self.graficos(relatorio),
        )
        return super().get_context_data(**kwargs)


# ------------------------------------------------------------------------------- vendas


class RelatorioVendasView(RelatorioView):
    template_name = "relatorios/vendas.html"
    page_title = "Vendas"
    aba = "vendas"
    arquivo = "vendas"

    def calcular(self):
        return relatorio_vendas(self.periodo)

    def graficos(self, r):
        return {
            "serie": {
                "rotulos": [ponto.rotulo for ponto in r.serie],
                "valores": [str(ponto.valor) for ponto in r.serie],
                "quantidades": [ponto.quantidade for ponto in r.serie],
            },
            "formas": {
                "rotulos": [forma.nome for forma in r.formas],
                "valores": [str(forma.valor) for forma in r.formas],
            },
            "calor": {
                "horas": [f"{hora}h" for hora in r.calor.horas],
                # De baixo para cima no gráfico: domingo embaixo, segunda em cima.
                "series": [
                    {"name": dia, "data": valores} for dia, valores in reversed(r.calor.linhas)
                ],
            },
        }

    def tabelas(self, r):
        resumo = r.resumo
        return [
            Tabela(
                "Resumo",
                ["Indicador", "Valor", "Período anterior", "Variação (%)"],
                [
                    ["Faturamento bruto", resumo.bruto, r.anterior.bruto, r.variacoes["bruto"]],
                    ["Taxas de cartão", resumo.taxas, r.anterior.taxas, r.variacoes["taxas"]],
                    ["Líquido", resumo.liquido, r.anterior.liquido, r.variacoes["liquido"]],
                    ["Vendas", resumo.n_vendas, r.anterior.n_vendas, r.variacoes["n_vendas"]],
                    [
                        "Ticket médio",
                        resumo.ticket_medio,
                        r.anterior.ticket_medio,
                        r.variacoes["ticket_medio"],
                    ],
                    [
                        "Itens por venda",
                        resumo.itens_por_venda,
                        r.anterior.itens_por_venda,
                        r.variacoes["itens_por_venda"],
                    ],
                    ["Descontos", resumo.descontos, r.anterior.descontos, None],
                    ["Canceladas", resumo.n_canceladas, r.anterior.n_canceladas, None],
                ],
            ),
            Tabela(
                "Vendas por período",
                ["Data", "Faturamento", "Vendas"],
                [[ponto.inicio, ponto.valor, ponto.quantidade] for ponto in r.serie],
            ),
            Tabela(
                "Formas de pagamento",
                ["Forma", "Valor", "Taxas", "Líquido", "Vendas", "Participação (%)"],
                [
                    [f.nome, f.valor, f.taxas, f.liquido, f.n_vendas, f.participacao]
                    for f in r.formas
                ],
            ),
            Tabela(
                "Vendas por dia da semana e hora (número de vendas)",
                ["Dia", *[f"{hora}h" for hora in r.calor.horas]],
                [[dia, *valores] for dia, valores in r.calor.linhas],
            ),
            Tabela(
                "Operadores",
                ["Operador", "Vendas", "Faturamento", "Ticket médio", "Descontos", "Canceladas"],
                [
                    [o.nome, o.n_vendas, o.bruto, o.ticket_medio, o.descontos, o.n_canceladas]
                    for o in r.operadores
                ],
            ),
            Tabela(
                "Vendas canceladas",
                ["Venda", "Data", "Operador", "Valor", "Cancelada por", "Motivo"],
                [
                    [
                        v.numero,
                        v.finalizada_em,
                        str(v.operador),
                        v.total,
                        str(v.cancelada_por or ""),
                        v.motivo_cancelamento,
                    ]
                    for v in r.canceladas
                ],
            ),
            Tabela(
                "Vendas com desconto",
                ["Venda", "Data", "Operador", "Subtotal", "Desconto", "Autorizado por"],
                [
                    [
                        v.numero,
                        v.finalizada_em,
                        str(v.operador),
                        v.subtotal,
                        v.desconto,
                        str(v.desconto_autorizado_por or ""),
                    ]
                    for v in r.com_desconto
                ],
            ),
        ]


# ----------------------------------------------------------------------------- produtos


class RelatorioProdutosView(RelatorioView):
    template_name = "relatorios/produtos.html"
    page_title = "Produtos"
    aba = "produtos"
    arquivo = "produtos"
    linhas_na_tela = 50

    def calcular(self):
        self.dias_parado = _inteiro_da_query(self.request, "dias", OPCOES_DIAS_PARADO, None)
        return relatorio_produtos(self.periodo, dias_parado=self.dias_parado)

    def graficos(self, r):
        return {
            "categorias": {
                "rotulos": [cat.nome for cat in r.categorias],
                "valores": [str(cat.faturamento) for cat in r.categorias],
                "cores": [cat.cor for cat in r.categorias],
            }
        }

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        todos = self.request.GET.get("todos") == "1"
        linhas = contexto["r"].linhas
        contexto.update(
            linhas_tela=linhas if todos else linhas[: self.linhas_na_tela],
            mostrando_todos=todos or len(linhas) <= self.linhas_na_tela,
            opcoes_dias=OPCOES_DIAS_PARADO,
        )
        return contexto

    def tabelas(self, r):
        return [
            Tabela(
                "Curva ABC",
                [
                    "Produto",
                    "Categoria",
                    "Quantidade",
                    "Faturamento",
                    "Custo",
                    "Lucro",
                    "Margem (%)",
                    "Margem atual do cadastro (%)",
                    "Participação (%)",
                    "Acumulado (%)",
                    "Classe",
                ],
                [
                    [
                        li.nome,
                        li.categoria,
                        li.quantidade,
                        li.faturamento,
                        li.custo,
                        li.lucro,
                        li.margem,
                        li.margem_atual,
                        li.participacao,
                        li.acumulado,
                        li.classe,
                    ]
                    for li in r.linhas
                ],
            ),
            Tabela(
                "Categorias",
                ["Categoria", "Produtos", "Faturamento", "Custo", "Lucro", "Margem (%)"],
                [
                    [c.nome, c.n_produtos, c.faturamento, c.custo, c.lucro, c.margem]
                    for c in r.categorias
                ],
            ),
            Tabela(
                f"Produtos parados (sem venda há {r.dias_parado} dias ou mais)",
                ["Produto", "Estoque", "Custo médio", "Valor parado", "Última venda"],
                [
                    [
                        p.produto.nome,
                        p.produto.estoque_atual,
                        p.produto.custo_medio,
                        p.valor_parado,
                        p.ultima_venda,
                    ]
                    for p in r.parados
                ],
            ),
        ]


# --------------------------------------------------------------------------- financeiro


class RelatorioFinanceiroView(RelatorioView):
    template_name = "relatorios/financeiro.html"
    page_title = "Financeiro (DRE)"
    aba = "financeiro"
    arquivo = "dre"
    periodo_padrao = "mes"

    def calcular(self):
        return relatorio_financeiro(self.periodo)

    def graficos(self, r):
        return {
            "despesas": {
                "rotulos": [linha.categoria for linha in r.dre.despesas],
                "valores": [str(linha.valor) for linha in r.dre.despesas],
                "cores": [linha.cor for linha in r.dre.despesas],
            },
            "evolucao": {
                "rotulos": [mes.rotulo for mes in r.evolucao],
                "receita": [str(mes.dre.receita_liquida) for mes in r.evolucao],
                "despesas": [
                    str(mes.dre.total_despesas + mes.dre.perdas + mes.dre.ajustes)
                    for mes in r.evolucao
                ],
                "lucro": [str(mes.dre.lucro_bruto) for mes in r.evolucao],
                "resultado": [str(mes.dre.resultado) for mes in r.evolucao],
            },
        }

    def tabelas(self, r):
        return [
            Tabela(
                "DRE",
                ["Linha", "Valor", "% da receita", "Período anterior", "Variação (%)"],
                [
                    [
                        ("(-) " if li.tipo == "deducao" else "    " if li.tipo == "detalhe" else "")
                        + li.rotulo,
                        -li.valor if li.tipo != "total" else li.valor,
                        li.sobre_receita,
                        li.anterior,
                        li.variacao,
                    ]
                    for li in r.linhas
                ],
            ),
            Tabela(
                "Evolução mensal",
                ["Mês", "Receita líquida", "Lucro bruto", "Despesas", "Resultado"],
                [
                    [
                        m.rotulo,
                        m.dre.receita_liquida,
                        m.dre.lucro_bruto,
                        m.dre.total_despesas,
                        m.dre.resultado,
                    ]
                    for m in r.evolucao
                ],
            ),
            Tabela(
                "Fechamentos de caixa",
                ["Caixa", "Operador", "Aberto em", "Fechado em", "Diferença", "Observação"],
                [
                    [s.pk, str(s.operador), s.aberto_em, s.fechado_em, s.diferenca, s.observacao]
                    for s in r.fechamentos.sessoes
                ],
            ),
        ]


# ------------------------------------------------------------------------------ estoque


class RelatorioEstoqueView(RelatorioView):
    template_name = "relatorios/estoque.html"
    page_title = "Estoque"
    aba = "estoque"
    arquivo = "estoque"

    def calcular(self):
        return relatorio_estoque(self.periodo)

    def graficos(self, r):
        return {
            "posicao": {
                "rotulos": [cat.nome for cat in r.posicao.categorias],
                "valores": [str(cat.a_custo) for cat in r.posicao.categorias],
                "cores": [cat.cor for cat in r.posicao.categorias],
            }
        }

    def tabelas(self, r):
        return [
            Tabela(
                "Posição atual por categoria",
                ["Categoria", "Produtos", "A custo", "A preço de venda"],
                [[c.nome, c.n_produtos, c.a_custo, c.a_venda] for c in r.posicao.categorias],
            ),
            Tabela(
                "Movimentos no período",
                ["Tipo", "Lançamentos", "Quantidade", "Valor a custo"],
                [[m.rotulo, m.n, m.quantidade, m.valor] for m in r.movimentos],
            ),
            Tabela(
                "Cobertura (ritmo dos últimos 30 dias)",
                ["Produto", "Estoque", "Vendido em 30 dias", "Média por dia", "Dias de estoque"],
                [
                    [c.produto.nome, c.produto.estoque_atual, c.vendido, c.media_diaria, c.dias]
                    for c in r.cobertura
                ],
            ),
        ]


# ----------------------------------------------------------------------------- clientes


class RelatorioClientesView(RelatorioView):
    template_name = "relatorios/clientes.html"
    page_title = "Clientes"
    aba = "clientes"
    arquivo = "clientes"

    def calcular(self):
        return relatorio_clientes(self.periodo)

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        r = contexto["r"]
        contexto["rankings"] = [
            ("Mais frequentes", "repeat", r.por_frequencia, "frequencia"),
            ("Maior valor", "crown", r.por_valor, "valor"),
        ]
        return contexto

    def graficos(self, r):
        return {
            "segmentos": {
                "rotulos": [seg.nome for seg in r.segmentos],
                "valores": [str(seg.total) for seg in r.segmentos],
            }
        }

    def tabelas(self, r):
        colunas = ["Cliente", "Compras", "Total", "Ticket médio", "Última compra"]

        def linhas(lista):
            return [[c.nome, c.n_compras, c.total, c.ticket_medio, c.ultima] for c in lista]

        return [
            Tabela("Mais frequentes", colunas, linhas(r.por_frequencia)),
            Tabela("Maior valor", colunas, linhas(r.por_valor)),
            Tabela(
                "Segmentos (últimos 180 dias)",
                ["Segmento", "Clientes", "Valor", "Participação (%)"],
                [[s.nome, s.n_clientes, s.total, s.participacao] for s in r.segmentos],
            ),
            Tabela(
                "Clientes sumidos",
                ["Cliente", "Telefone", "Compras (180 dias)", "Total", "Dias sem comprar"],
                [[s.nome, s.telefone, s.n_compras, s.total, s.dias_sem_comprar] for s in r.sumidos],
            ),
        ]


# ---------------------------------------------------------------------------- projeções


class RelatorioProjecoesView(RelatorioView):
    template_name = "relatorios/projecoes.html"
    page_title = "Projeções"
    aba = "projecoes"
    arquivo = "projecoes"
    usa_periodo = False
    linhas_ruptura = 20

    def calcular(self):
        self.dias_alvo = _inteiro_da_query(self.request, "alvo", OPCOES_COBERTURA, COBERTURA_ALVO)
        return relatorio_projecoes(dias_alvo=self.dias_alvo)

    def graficos(self, r):
        p = r.previsao
        return {
            "previsao": {
                "rotulos": [f"{dia.data:%d}" for dia in p.dias],
                "realizado": [_str(dia.realizado) for dia in p.dias],
                "esperado": [
                    str(dia.esperado) if dia.realizado is None else None for dia in p.dias
                ],
                "meta": str(p.meta_diaria) if p.meta_diaria else None,
            }
        }

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        r = contexto["r"]
        contexto.update(
            ruptura_tela=r.ruptura[: self.linhas_ruptura],
            opcoes_alvo=OPCOES_COBERTURA,
        )
        return contexto

    def tabelas(self, r):
        p = r.previsao
        return [
            Tabela(
                "Previsão do mês",
                ["Indicador", "Valor"],
                [
                    ["Realizado até hoje", p.realizado],
                    ["Pessimista", p.pessimista],
                    ["Esperado", p.esperado],
                    ["Otimista", p.otimista],
                    ["Meta do mês", p.meta or None],
                ],
            ),
            Tabela(
                "Previsão de ruptura",
                ["Produto", "Estoque", "Média por dia", "Dias de estoque", "Acaba em"],
                [
                    [c.produto.nome, c.produto.estoque_atual, c.media_diaria, c.dias, c.acaba_em]
                    for c in r.ruptura
                ],
            ),
            Tabela(
                f"Sugestão de compra (estoque para {r.dias_alvo} dias)",
                ["Produto", "Unidade", "Estoque", "Comprar"],
                [
                    [s.produto.nome, s.produto.unidade, s.produto.estoque_atual, s.quantidade]
                    for s in r.sugestoes
                ],
            ),
        ]
