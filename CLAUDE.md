# CLAUDE.md — Stahl Tecnologias

> Guia do projeto para o Claude Code. Leia este arquivo inteiro no início de cada sessão.
> Ele define **o que** construir, **em que ordem**, **como** o código deve ser escrito e **como** a interface deve parecer.
> Itens marcados com **[CONFIRMAR]** são suposições: pergunte ao Andrey antes de implementar a parte que depende deles, se ainda não estiverem resolvidos na seção "Decisões tomadas".

---

## 1. Visão geral

**Stahl Tecnologias** é um sistema web de gestão para um pequeno mercado de família (Balsas–MA) que vende produtos básicos, água e bomboniere.

Módulos:

1. **PDV**: frente de caixa responsiva (computador e celular), rápida, com leitor de código de barras.
2. **Estoque**: entradas, saídas, ajustes, perdas, inventário e alertas, com a movimentação como fonte da verdade.
3. **Financeiro**: controle de caixa (abertura, sangria, suprimento, fechamento), despesas e taxas de cartão, integrado ao PDV. **Sem fiado** (decisão de 2026-12-15).
4. **Clientes**: cadastro simples e histórico de compras.
5. **Relatórios**: relatórios que ajudem a decidir (o que comprar, o que parar de vender, quando o dinheiro entra).
6. **Painel inicial**: visão rápida do negócio (fora do PDV).

### Princípios do produto
- **Simplicidade acima de tudo.** Quem usa é a família, não um contador. Cada tela deve ter um objetivo claro e no máximo uma ação principal.
- **O caixa nunca pode travar.** No PDV, velocidade e tolerância a erros vêm antes de rigor burocrático (ex.: vender com estoque zerado gera alerta, não bloqueio).
- **Nada se apaga.** Vendas, movimentos de estoque e lançamentos financeiros nunca são deletados: são cancelados ou estornados, com registro de quem fez e por quê.
- **Números confiáveis.** Todo valor monetário usa `Decimal`. Todo relatório deve bater com o caixa.

### Fora de escopo (por enquanto)
- Emissão fiscal (NFC-e / SAT). O cupom impresso deve trazer o aviso "NÃO É DOCUMENTO FISCAL". **[CONFIRMAR]**
- Venda por peso / integração com balança. Os produtos são vendidos por unidade, a preço fixo (confirmado em 2026-12-14).
- Multiempresa / multiloja.

---

## 2. Stack e ferramentas

| Camada | Escolha | Observação |
|---|---|---|
| Backend | **Python 3.12+ / Django 6.1** | Decidido em 2026-12-14 (ver "Decisões tomadas"). venv local com Python 3.13 |
| Banco | **PostgreSQL** (produção) / SQLite (dev rápido) | Usar recursos compatíveis com ambos; testes rodam em Postgres antes do deploy |
| CSS | **Tailwind CSS v4** via CLI standalone | Sem Node obrigatório. Tokens de tema em CSS variables (ver §7) |
| Views | **Class-Based Views** (genéricas + mixins) | Obrigatório. Ver §3.1 |
| Interatividade | **HTMX** (+ `django-htmx`) + **Alpine.js** | HTMX para trocas parciais de tela; Alpine para estado local (carrinho do PDV, menus, modais) |
| Gráficos | **ApexCharts** | Tema claro/escuro sincronizado com o tema do app. Licença dupla desde a v4 (ver "Decisões tomadas") |
| Ícones | **Lucide** (SVG inline via template tag/partial) | |
| Leitura por câmera | API nativa `BarcodeDetector` com fallback **@zxing/browser** | Arquivos vendorizados em `static/vendor/` (não depender de CDN no caixa) |
| Testes | **pytest + pytest-django + factory_boy** | |
| Qualidade | **ruff** (lint + format) | |
| Dev | `django-browser-reload`, `django-debug-toolbar` | Apenas em dev |
| Deploy | **Computador da loja**: waitress + Tailscale (https), sem domínio nem VPS | Decidido em 2026-12-16. Passo a passo em `docs/servidor_loja.md`. Docker/VPS fica para depois |
| Mobile | **PWA** (manifest + service worker simples) | Para "instalar" no celular |
| QR Code do Pix | **segno** | Python puro, sem dependências. Aprovado em 2026-12-16 (Fase 9) |

Não adicionar bibliotecas fora desta lista sem justificar e perguntar.

---

## 3. Estrutura do projeto

```
./                            # raiz do repositório (não há subpasta stahl/)
├── CLAUDE.md
├── manage.py
├── pyproject.toml            # deps, ruff, pytest
├── justfile                  # comandos do projeto (just --list)
├── docker-compose.yml        # Postgres opcional para dev
├── .env.example
├── scripts/                  # instalar_tailwind.py, baixar_vendor.py, dev.py
├── bin/                      # binário standalone do Tailwind (fora do git)
├── config/                   # settings (base, dev, test, prod), urls, wsgi/asgi
├── apps/
│   ├── core/                 # User customizado, Configuracao (singleton), mixins, utils, template tags, layout
│   ├── catalogo/             # Categoria, Produto, busca por código de barras
│   ├── estoque/              # Fornecedor, Entrada, MovimentoEstoque, Inventario
│   ├── clientes/             # Cliente, busca, ficha com histórico de compras
│   ├── vendas/               # Venda, ItemVenda, Pagamento, PDV
│   ├── financeiro/           # FormaPagamento, TaxaCartao, CaixaSessao, MovimentoCaixa, CategoriaDespesa, Despesa
│   ├── relatorios/           # Sem models: services de consulta + views + exportação
│   └── painel/               # Tela inicial (dashboard)
├── templates/
│   ├── base.html             # layout com menu lateral
│   ├── base_pdv.html         # layout do PDV (tela cheia, sem menu lateral)
│   ├── components/           # botões, cards, inputs, modais, tabelas, badges, empty states
│   └── <app>/...
├── static/
│   ├── css/input.css         # entrada do Tailwind + tokens
│   ├── css/output.css        # gerado (não editar à mão)
│   ├── js/                   # pdv.js, scanner.js, theme.js, charts.js
│   └── vendor/               # htmx, alpine, apexcharts, zxing, lucide
└── tests/                    # ou tests/ dentro de cada app
```

### Convenções de código
- **Idioma:** interface 100% em português do Brasil. Nomes de **domínio** em português sem acento (`Produto`, `Venda`, `CaixaSessao`, `preco_venda`); termos técnicos do Django/Python em inglês (`services.py`, `get_queryset`).
- **Stack obrigatória: Django + Tailwind.** São as tecnologias que o Andrey domina. Não trocar por React, Vue, DRF+SPA ou outro framework de front. HTMX e Alpine.js entram só como complemento leve dentro dos templates do Django.
- **Views sempre em Class-Based Views (CBV).** Ver §3.1. Function-based views não são usadas no projeto.
- **Regras de negócio ficam em `services.py`** de cada app (ex.: `vendas/services.py::finalizar_venda`). As views (CBV) apenas validam a entrada, chamam o service e renderizam. Models não contêm lógica que mexe em outros models.
- Operações que tocam estoque ou dinheiro usam `transaction.atomic()` e `select_for_update()` nos registros afetados.
- Dinheiro: `DecimalField(max_digits=12, decimal_places=2)`. **Exceção: custo unitário** (custo médio, custo da entrada, snapshot do custo na venda) usa `decimal_places=4`; na tela aparece em centavos. Quantidades: `DecimalField(max_digits=12, decimal_places=3)` (permite fracionar no futuro). **Nunca usar float.**
- Datas/horas com timezone: `TIME_ZONE = "America/Fortaleza"`, `USE_TZ = True`. Formatação pt-BR (`R$ 1.234,56`, `14/12/2026`).
- Todo model de negócio herda de um `ModeloBase` com `criado_em`, `atualizado_em` e `criado_por`.
- Templates: componentes reutilizáveis em `templates/components/` via `{% include %}` com parâmetros. Não duplicar markup de botão/card/input.
  - Componentes com conteúdo (card, modal, bottom sheet, abas) usam a tag do projeto `{% componente "card" titulo="..." %}...{% slot "acoes" %}...{% endslot %}{% endcomponente %}`.
  - Em todo template, sem `{% load %}`: `{% icon "nome" %}` (Lucide), `|moeda`, `|numero`, `|quantidade`, `|percentual`, `{% sparkline %}`, `{% url_com_params %}` (em `apps/core/templatetags/ui.py`).
  - Elementos simples usam as classes de componente do `input.css`: `.btn .btn-primario|secundario|fantasma|perigo .btn-sm|lg|xl`, `.campo`, `.card`, `.badge-*`, `.tabela`, `.chip`, `.kbd`.
  - Formulários: `{{ form }}` / `{{ form.campo.as_field_group }}` já saem estilizados (`StahlFormRenderer`). Dinheiro usa o widget `InputMoeda`; percentual, `InputPercentual`; imagem, `InputImagem`.
  - A vitrine `/ui/` mostra cada componente em uso: consulte antes de criar markup novo.
- Sem lógica de negócio em JavaScript. O JS do PDV só monta o carrinho; **o servidor recalcula tudo** ao finalizar (preços, totais, taxas).

### 3.1 Padrão de views: Class-Based Views

Toda view do projeto é uma CBV. Prefira as **genéricas do Django** e componha comportamento com **mixins**, em vez de reescrever `get`/`post`.

**Mapeamento padrão:**
| Necessidade | Classe base |
|---|---|
| Listagem com filtros/paginação | `ListView` |
| Detalhe (cliente, venda, kardex) | `DetailView` |
| Cadastro / edição | `CreateView` / `UpdateView` |
| "Excluir" (na prática, inativar/cancelar) | `UpdateView` ou `FormView` com service. **Não usar `DeleteView`** em registros de negócio (ver §11) |
| Formulário que dispara um service (finalizar venda, fechar caixa, confirmar entrada) | `FormView` |
| Página composta (painel, PDV, relatórios) | `TemplateView` |
| Endpoint JSON/parcial (busca do PDV, scanner) | `View` com `get`/`post` retornando `JsonResponse` ou partial |
| Ação sem formulário (ex.: marcar recebível como recebido) | `View` com apenas `post` |
| Login/logout | `LoginView` / `LogoutView` do `django.contrib.auth` |

**Mixins do projeto** (em `apps/core/mixins.py`, criar na Fase 0):
- `AdminRequiredMixin` / `OperadorRequiredMixin`: baseados em `LoginRequiredMixin` + `UserPassesTestMixin`, checando `user.papel`.
- `CaixaAbertoRequiredMixin`: redireciona para "Abrir caixa" se o operador não tiver sessão aberta (usado no PDV).
- `HtmxTemplateMixin`: se `request.htmx`, renderiza `partial_template_name`; senão, `template_name`. Assim a mesma CBV serve a página inteira e o fragmento HTMX (usar `django-htmx` para `request.htmx`).
- `PageTitleMixin`: injeta `page_title` e `breadcrumbs` no contexto (via atributos de classe).
- `FiltroPeriodoMixin`: lê `?periodo=` / `?inicio=&fim=` e expõe `self.periodo` (usado em relatórios e listagens).
- `AuditoriaMixin`: preenche `criado_por` no `form_valid` de `CreateView`.
- `MensagemSucessoMixin`: usar o `SuccessMessageMixin` do Django e exibir como toast.

**Regras:**
- Ordem de herança: mixins de permissão primeiro, depois os demais, por último a view genérica. Ex.: `class ProdutoUpdateView(AdminRequiredMixin, PageTitleMixin, HtmxTemplateMixin, SuccessMessageMixin, UpdateView)`.
- Ações que chamam service: sobrescrever `form_valid`, chamar o service dentro de `try/except` das exceções de domínio (ex.: `EstoqueInsuficiente`, `CaixaFechado`), adicionar o erro com `form.add_error` e retornar `form_invalid`.
- `get_queryset` sempre com `select_related`/`prefetch_related` adequados e filtros por permissão (operador não vê custo).
- Lógica de contexto pesada (painel, relatórios) fica em `relatorios/services.py`; o `get_context_data` só chama e repassa.
- Nomeação: `<Modelo><Ação>View` → `ProdutoListView`, `ProdutoCreateView`, `EntradaConfirmarView`, `CaixaFecharView`, `PdvView`, `PdvBuscarProdutoView`, `PdvFinalizarVendaView`.
- URLs com `app_name` e nomes em português: `catalogo:produto_lista`, `catalogo:produto_novo`, `vendas:pdv`, `financeiro:caixa_fechar`.
- Cada app tem `views/` como pacote quando passar de ~300 linhas (ex.: `vendas/views/pdv.py`, `vendas/views/historico.py`).

Exemplo de referência:
```python
class EntradaConfirmarView(AdminRequiredMixin, SuccessMessageMixin, FormView):
    form_class = ConfirmarEntradaForm
    template_name = "estoque/entrada_confirmar.html"
    success_message = "Entrada confirmada e estoque atualizado."

    def dispatch(self, request, *args, **kwargs):
        self.entrada = get_object_or_404(Entrada, pk=kwargs["pk"], status=Entrada.Status.RASCUNHO)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            confirmar_entrada(self.entrada, usuario=self.request.user, **form.cleaned_data)
        except ErroDeNegocio as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("estoque:entrada_detalhe", args=[self.entrada.pk])
```

### Permissões (papéis)
- **Dono/Admin:** acesso total, incluindo cancelar vendas, ajustar estoque, ver custos/margens e relatórios.
- **Operador de caixa:** PDV, abrir e fechar o próprio caixa, consultar produtos e cadastrar cliente rápido. Não vê custo, margem nem relatórios financeiros.
- Ações sensíveis no PDV (cancelar venda finalizada, desconto acima do limite) pedem **senha/PIN do admin** na própria tela.

---

## 4. Modelo de dados (referência)

> É um ponto de partida, não uma camisa de força. Se surgir motivo forte para mudar, explique e pergunte antes.

### core
- `Usuario(AbstractUser)`: `papel` (admin/operador), `pin_autorizacao` (hash), `tema_preferido` (claro/escuro/sistema).
- `Configuracao` (singleton): nome fantasia, CNPJ/CPF opcional, endereço, telefone, logo, texto do rodapé do cupom, `permitir_estoque_negativo` (padrão: True com alerta), `desconto_max_operador_pct`, `meta_diaria_vendas`.

### catalogo
- `Categoria`: nome, cor (para chips no PDV), ordem.
- `Produto`: nome, `codigo_barras` (único, nulo permitido), `codigo_interno` (gerado automaticamente, curto, para produtos sem código de barras), categoria, unidade (UN, CX, PCT, FD), `preco_venda`, `custo_medio` (calculado), `estoque_atual` (cache, atualizado só via service de movimento), `estoque_minimo`, `controla_validade` (bool), `favorito_pdv` (bool, aparece como botão rápido), imagem opcional, ativo.
- `ProdutoEmbalagem` (opcional, fase 2+): código de barras de fardo/caixa que equivale a N unidades do produto (ex.: fardo de água com 12). Ao bipar o fardo na entrada, entram 12 unidades.

### estoque
- `Fornecedor`: nome, telefone, CNPJ opcional, observações.
- `Entrada` (documento de compra): fornecedor, número da nota (opcional), data, status (rascunho/confirmada/cancelada), valor total, observação.
- `ItemEntrada`: entrada, produto, quantidade, custo unitário, validade (opcional), lote (opcional).
- `MovimentoEstoque` (**fonte da verdade**): produto, tipo, quantidade (sinal: + entra, − sai), custo unitário no momento, `saldo_apos`, origem (FK genérica ou campos `venda`/`entrada`/`inventario`), motivo, usuário, data.
  - Tipos: `ENTRADA_COMPRA`, `ESTORNO_ENTRADA` (cancelamento de entrada confirmada), `SAIDA_VENDA`, `ESTORNO_VENDA`, `AJUSTE_POSITIVO`, `AJUSTE_NEGATIVO`, `PERDA_AVARIA`, `PERDA_VENCIMENTO`, `CONSUMO_INTERNO`, `DEVOLUCAO_FORNECEDOR`, `INVENTARIO`.
- `Inventario` + `ItemInventario`: contagem física (total ou por categoria). Ao confirmar, gera movimentos `INVENTARIO` com a diferença.
- `LoteValidade` (se `controla_validade`): produto, validade, quantidade restante (saída por FEFO, o que vence primeiro sai primeiro).

### clientes
- `Cliente`: nome, apelido, telefone/WhatsApp, CPF opcional, endereço opcional, observações, ativo (+ `nome_busca` e `telefone_busca` para a busca). Sem fiado: não há saldo nem limite.

### vendas
- `Venda`: número sequencial, `caixa_sessao`, operador, cliente (opcional), status (aberta/finalizada/cancelada), subtotal, desconto, total, troco, `finalizada_em`, `cancelada_em`, `cancelada_por`, `motivo_cancelamento`.
- `ItemVenda`: venda, produto, **snapshot** de descrição, preço unitário e custo unitário no momento da venda, quantidade, desconto, total.
- `Pagamento`: venda, forma de pagamento, valor, parcelas, `taxa_percentual` e `taxa_valor` (snapshot), `valor_liquido`, `previsao_recebimento`.
  - Uma venda pode ter **vários pagamentos** (ex.: parte em dinheiro, parte no Pix).

### financeiro
- `FormaPagamento`: nome, tipo (`DINHEIRO`, `PIX`, `DEBITO`, `CREDITO`, `OUTRO`), ativa, ordem, `gera_troco` (só dinheiro), `entra_no_caixa_fisico` (só dinheiro), atalho de teclado.
- `TaxaCartao`: forma de pagamento (débito/crédito), bandeira (opcional: "Todas", Visa, Master, Elo…), maquininha/adquirente (opcional), parcelas de/até, `percentual`, `tarifa_fixa`, `prazo_recebimento_dias`, vigência (início/fim). Taxas vêm do cadastro: nenhuma taxa fica fixa no código.
- `CaixaSessao`: operador, `aberto_em`, `valor_abertura` (fundo de troco), `fechado_em`, valores **esperados** por forma (calculados), valores **informados** na conferência, diferença (quebra/sobra), observação, status.
- `MovimentoCaixa`: sessão, tipo (`SUPRIMENTO`, `SANGRIA`, `DESPESA`, `DEVOLUCAO`, `ESTORNO_DESPESA`), valor, descrição, usuário.
- `CategoriaDespesa`: nome, tipo (fixa/variável), cor (as mesmas do catálogo), ordem, ativa. Seeds: Aluguel, Energia, Água, Internet, Fornecedores, Salários/Pró-labore, Impostos, Manutenção, Embalagens, Outros.
- `Despesa` (contas a pagar): descrição, categoria, valor, vencimento, `pago_em`, forma de pagamento, origem (`caixa` = saiu da gaveta, gera `MovimentoCaixa`; ou `conta` = paga por fora), recorrência (nenhuma/mensal; as cópias apontam para a original em `recorrencia_origem`), fornecedor opcional, `entrada` opcional (compra de mercadoria), anexo opcional (PDF/imagem até 5 MB). Cancelar exige motivo; se tinha saído da gaveta, gera `ESTORNO_DESPESA`.

---

## 5. Regras de negócio essenciais

### Venda (PDV)
1. Só é possível vender com **caixa aberto** pelo operador logado. Se não houver, o PDV abre direto o modal "Abrir caixa".
2. `finalizar_venda` (service, atômico):
   - recalcula preços e totais no servidor;
   - valida que a soma dos pagamentos ≥ total (troco só em dinheiro);
   - aplica a taxa do cartão vigente (forma + bandeira + parcelas) e grava o **snapshot** no `Pagamento`;
   - cria `MovimentoEstoque` `SAIDA_VENDA` para cada item e atualiza `estoque_atual` com `select_for_update`;
   - se estoque ficar negativo e `permitir_estoque_negativo=True`: permite e registra alerta; se False, bloqueia com mensagem clara;
   - cliente é opcional (F3); se vier, precisa estar ativo;
   - cartão: o `Pagamento` guarda taxa, líquido e previsão de recebimento (não há `Recebivel`; ver "Decisões tomadas").
3. **Cancelar venda finalizada:** apenas admin (ou com PIN), exige motivo e gera `ESTORNO_VENDA` no estoque e estorno financeiro. A venda nunca é apagada.
4. Desconto: por item ou no total, em R$ ou %. Acima de `desconto_max_operador_pct` exige PIN do admin.

### Estoque
- `estoque_atual` **só** muda via `estoque/services.py::registrar_movimento()`. Nenhum outro código altera esse campo.
- **Custo médio ponderado** recalculado em cada `ENTRADA_COMPRA`: `novo_custo = (saldo×custo_atual + qtd×custo_entrada) / (saldo + qtd)` (se saldo ≤ 0, usa o custo da entrada).
- Entrada em rascunho não mexe no estoque; só a **confirmação** gera os movimentos.
- Ajustes e perdas exigem motivo.
- Alertas: estoque ≤ mínimo, estoque negativo, validade em ≤ 15 dias (configurável), produto parado há 60+ dias.

### Caixa
- **Esperado em dinheiro** = abertura + vendas em dinheiro − troco + suprimentos − sangrias − despesas pagas pela gaveta + estornos de despesas canceladas − devoluções de vendas canceladas.
- Fechamento = conferência **por forma de pagamento** (dinheiro contado, total Pix, total cartão conforme a maquininha). O sistema mostra a diferença e exige observação se ela passar de R$ 5,00 (configurável).
- Um operador só pode ter **uma** sessão aberta por vez.
- Relatório de fechamento imprimível (cupom 80 mm e A4).

### Receita bruta x líquida
- Os relatórios sempre deixam claro: **bruto** (o que o cliente pagou), **taxas** (cartão) e **líquido** (o que de fato entra).
- **Lucro bruto** = líquido das vendas − custo dos itens vendidos (snapshot do custo no `ItemVenda`).

---

## 6. Especificação por módulo

### 6.1 PDV (`/pdv/`)
Layout próprio (`base_pdv.html`), tela cheia, sem o menu lateral. Deve parecer um **painel tecnológico**: limpo, de alto contraste, com números grandes.

**Desktop (≥1024px):** duas colunas.
- Esquerda (≈60%): campo de leitura/busca **sempre focado** no topo; abaixo, a lista de itens do carrinho (nome, qtd editável, preço, subtotal, remover). Linha recém-adicionada pisca suavemente.
- Direita (≈40%): cliente (opcional), **TOTAL em destaque** (fonte grande, `tabular-nums`), subtotal/desconto, botões de forma de pagamento grandes e o botão "Finalizar".
- Faixa inferior: **favoritos** (botões rápidos de produtos sem código, como bombons avulsos, geladinho e pão) filtráveis por categoria.

**Celular (<768px):** uma coluna.
- Topo: busca + botão **câmera** (leitor por câmera do celular).
- Meio: grade de favoritos / lista do carrinho (abas).
- **Barra fixa inferior** com total + botão "Cobrar", que abre o painel de pagamento em bottom sheet.

**Entrada de itens:**
- Leitor USB (emula teclado + Enter): bipou, adicionou. Bipar de novo o mesmo produto soma a quantidade.
- Multiplicador: digitar `3*` antes de bipar/buscar adiciona 3 unidades.
- Busca por nome/código com resultados instantâneos (HTMX, debounce de 150 ms, navegação por setas).
- Código não encontrado: toast com a ação "Cadastrar agora" (admin) ou "Lançar avulso" (descrição + preço, registrado como item avulso).
- Feedback sonoro curto ao bipar (sucesso/erro), com opção de desligar.

**Atalhos de teclado (desktop):** exibidos discretamente no rodapé.
`F2` buscar produto · `F3` cliente · `F4` desconto · `F6` sangria/suprimento · `F8` pagamento · `F10` finalizar · `Del` remover item selecionado · `Esc` cancelar ação/fechar modal · `Ctrl+Del` cancelar venda em andamento.

**Pagamento:**
- Botões por forma (Dinheiro, Pix, Débito, Crédito…) vindos do cadastro.
- Dinheiro: campo "valor recebido", troco calculado ao vivo, sugestões de cédulas (R$ 10, 20, 50, 100).
- Pagamento dividido: adicionar várias formas até zerar o "falta pagar".
- Crédito: escolher parcelas e bandeira (se houver taxa por bandeira).
- Pix: mostrar QR Code estático da chave cadastrada (opcional, fase 9). **[CONFIRMAR]**
- Ao finalizar: tela de sucesso com troco em destaque e as opções "Imprimir cupom" / "Nova venda" (Enter já inicia uma nova venda).

**Resiliência:** o carrinho em andamento fica salvo em `localStorage` (com try/catch). Se a página recarregar, a venda volta.

**Impressão:** cupom não fiscal de 80 mm via `window.print()` com CSS de impressão dedicado (sem dependência de driver especial nesta fase).

### 6.2 Estoque
Referência de mercado: a lógica de **documento de entrada + livro de movimentos + inventário** usada por sistemas como Bling, Tiny/Olist e Odoo Inventory, simplificada.

Telas:
- **Produtos:** lista com busca, filtros (categoria, abaixo do mínimo, sem código, inativos), badge de situação do estoque. Cadastro em uma página só, com o campo de código de barras **primeiro e focado**: bipar preenche o código, e se o produto já existir, abre a edição dele.
- **Entrada de mercadorias** (`/estoque/entradas/nova/`): fluxo de "bipa e digita". Escolhe o fornecedor e vai bipando: cada bipagem adiciona a linha (ou soma) e o foco vai para a quantidade e depois para o custo. Produto novo bipado abre o cadastro rápido em modal sem sair da entrada. Mostra o total da nota ao vivo. Botões "Salvar rascunho" e "Confirmar entrada". Ao confirmar, pergunta se quer lançar como despesa/conta a pagar ao fornecedor.
- **Saídas e ajustes:** formulário único (tipo + produto + qtd + motivo) para perda, avaria, vencimento, consumo interno e ajuste.
- **Inventário:** iniciar contagem (tudo ou por categoria), bipar e contar (funciona bem no celular), revisar as diferenças (tabela com sistema × contado × diferença × impacto em R$) e confirmar.
- **Kardex do produto:** histórico de movimentos com saldo após cada um, filtrável por período e tipo.
- **Alertas:** página e badge no menu com abaixo do mínimo, negativos, vencendo e parados.
- **Sugestão de compra:** lista de produtos com previsão de ruptura (ver §6.5) e quantidade sugerida, exportável/compartilhável no WhatsApp como texto.

### 6.3 Financeiro
- **Caixa (sessões):** abrir, movimentar (suprimento/sangria/despesa), fechar com conferência; histórico de sessões com diferenças destacadas.
- **Formas de pagamento** e **Taxas de cartão:** CRUD simples. A tela de taxas mostra um simulador ("venda de R$ 100,00 no crédito 3x → você recebe R$ X em DD/MM").
- **Despesas / contas a pagar:** lista por mês com status (a vencer, vencida, paga), filtros por categoria, despesas recorrentes mensais geradas automaticamente, botão "Pagar" (escolhe se saiu do caixa ou da conta).
- **Recebíveis de cartão:** sem tela nem model próprio (o cartão cai na hora). O líquido e a taxa de cada `Pagamento` entram no fluxo de caixa e nos relatórios.
- **Fluxo de caixa:** entradas × saídas por dia/semana/mês, realizado + previsto (contas a pagar futuras).

### 6.4 Clientes
- Cadastro rápido no PDV (nome + telefone bastam).
- Página do cliente: total gasto, nº de compras, ticket médio, última compra, produtos preferidos, histórico e botão de WhatsApp.

### 6.5 Relatórios (`/relatorios/`)
Todos com: filtro de período (atalhos Hoje, Ontem, 7 dias, 30 dias, Este mês, Mês passado, Personalizado), comparação com o período anterior (▲▼ %), exportar CSV/Excel e imprimir/PDF. Gráficos com ApexCharts.

**Vendas**
- Faturamento bruto, taxas, líquido, nº de vendas, ticket médio e itens por venda.
- Vendas por dia (linha) e por forma de pagamento (rosca).
- **Mapa de calor dia da semana × hora** (para saber os horários de pico e escalar o atendimento).
- Vendas por operador. Cancelamentos e descontos (com motivo e quem fez).

**Produtos**
- Ranking por quantidade e por faturamento.
- **Curva ABC** (A = 80% do faturamento, B = 15%, C = 5%).
- **Margem por produto e por categoria** (preço × custo médio; destaque para margem baixa ou negativa).
- Produtos parados (sem venda há X dias) com o valor em R$ parado neles.

**Estoque**
- Posição atual valorizada (a custo e a preço de venda).
- Entradas e saídas por período, por tipo de movimento.
- Perdas (avaria/vencimento) em R$ e % do faturamento.
- **Giro e cobertura:** dias de estoque = saldo ÷ média diária de vendas dos últimos 30 dias.

**Clientes**
- Top clientes por **frequência** e por **valor**.
- Clientes sumidos (compravam com frequência e não aparecem há 30+ dias).
- Segmentação RFM simplificada (Recência, Frequência, Valor): Fiéis, Em risco, Novos, Ocasionais.

**Financeiro**
- **DRE simplificada do mês:** Receita bruta − Taxas = Receita líquida − CMV = Lucro bruto − Despesas (por categoria) = **Resultado**.
- Despesas por categoria (barras) e evolução mensal.
- Fechamentos de caixa com quebras/sobras.

**Projeções**
- **Previsão de faturamento do mês:** realizado até hoje + média dos mesmos dias da semana nas últimas 4–8 semanas para os dias restantes. Mostra a faixa (pessimista/esperado/otimista) e a comparação com a meta.
- **Previsão de ruptura por produto:** "acaba em ~N dias", com base na média móvel de vendas.
- **Ponto de equilíbrio do mês:** quanto precisa vender para cobrir as despesas fixas, considerando a margem média.

> Toda a lógica de cálculo fica em `relatorios/services.py`, com funções puras e testáveis (recebem período e filtros, devolvem dicionários/dataclasses). As views só renderizam.

### 6.6 Painel inicial (`/`)
Tela de "bom dia, como está o negócio". Layout em grade de cards (bento), responsivo.

Obrigatórios:
- **Produto mais vendido nos últimos 30 dias** (card de destaque com quantidade, faturamento e mini gráfico de tendência).
- **Clientes que mais compram** (frequência, top 5).
- **Clientes de maior valor** (total gasto, top 5).

Adicionais:
- **Hoje:** faturamento até agora × média do mesmo dia da semana, nº de vendas e ticket médio, com barra de progresso da **meta diária**.
- **Previsão do mês** (da §6.5) em um card com faixa.
- **Lucro bruto do mês** e margem média.
- **Mapa de calor de horários** compacto (últimas 4 semanas).
- **Alertas acionáveis:** "7 produtos abaixo do mínimo", "3 vencem esta semana", "2 contas vencem amanhã": cada um leva à tela que resolve.
- **Contas a pagar** nos próximos 7 dias e **recebíveis** que caem nos próximos 7 dias.
- **Formas de pagamento** do mês (rosca).
- **Status do caixa:** aberto/fechado, por quem, valor esperado na gaveta, com botão "Ir para o PDV".
- **Dica do dia** gerada por regra (sem IA): ex. "Água mineral 500 ml vende 40% mais aos sábados; confira o estoque na sexta."

Operador vê uma versão reduzida (sem custo, margem e lucro).

---

## 7. Design system

### Direção visual
Moderno, limpo e "tecnológico" sem excesso. Muito espaço em branco, hierarquia tipográfica forte, cantos arredondados moderados, sombras quase imperceptíveis, bordas finas. Números são protagonistas.

### Temas
Dois temas completos, alternáveis por um botão no topo (sol/lua) e com a opção "seguir o sistema". A preferência é salva no usuário (e em `localStorage` para evitar flash). Estratégia de dark mode do Tailwind por **classe** (`.dark` no `<html>`), com script inline no `<head>` aplicando o tema antes da renderização.

**Tema claro, "Calma":** branco e preto com tom sereno. Fundo levemente quente, texto quase preto e acento azul-ardósia suave.

| Token | Valor | Uso |
|---|---|---|
| `--bg` | `#F6F6F3` | fundo da página |
| `--surface` | `#FFFFFF` | cards, menu |
| `--surface-2` | `#EFEFEB` | hover, linhas zebradas |
| `--campo` | `#FFFFFF` (= `--surface`) | fundo de inputs |
| `--border` | `#E2E2DC` | bordas |
| `--text` | `#17181A` | texto principal |
| `--text-muted` | `#6B6E73` | textos secundários |
| `--primary` | `#3B5B6D` | ações principais, links, foco |
| `--primary-hover` | `#2F4A59` | |
| `--primary-solid` | `#3B5B6D` (= `--primary`) | fundo do botão primário e de badges cheios |
| `--primary-solid-hover` | `#2F4A59` (= `--primary-hover`) | |
| `--primary-soft` | `#E3EBEF` | fundos de destaque |
| `--success` | `#2F7D5B` | |
| `--warning` | `#B7791F` | |
| `--danger` | `#C0392B` | |

**Tema escuro, "Stahl":** preto profundo com vermelho moderno.

| Token | Valor | Uso |
|---|---|---|
| `--bg` | `#0B0B0D` | fundo da página |
| `--surface` | `#141417` | cards, menu |
| `--surface-2` | `#1D1D21` | hover |
| `--campo` | `#1D1D21` (= `--surface-2`) | fundo de inputs |
| `--border` | `#2A2A30` | bordas |
| `--text` | `#F2F2F3` | texto principal |
| `--text-muted` | `#9A9AA3` | textos secundários |
| `--primary` | `#E5383B` | foco, links, destaques, gráficos |
| `--primary-hover` | `#F25C5F` | |
| `--primary-solid` | `#D62F32` | fundo do botão primário e de badges cheios (texto branco a 4,87:1) |
| `--primary-solid-hover` | `#C42A2D` | |
| `--primary-soft` | `#2A1215` | fundos de destaque |
| `--success` | `#34C77B` | |
| `--warning` | `#F2B33D` | |
| `--danger` | `#FF6B6B` | |

Regras:
- Tokens definidos em `static/css/input.css` com `@theme` + variáveis CSS trocadas em `.dark`. **Nenhuma cor hardcoded** nos templates: usar `bg-surface`, `text-muted`, `bg-primary` etc.
- No tema escuro o acento é vermelho, então **erro nunca é comunicado só pela cor**: sempre ícone + texto.
- Contraste mínimo WCAG AA (4,5:1 para texto). Validar os pares principais.
- Fundo com texto branco em cima (botão primário, badge cheio) usa `bg-primary-solid`, nunca `bg-primary`: o `--primary` do escuro dá só 4,23:1 com branco. Inputs usam `bg-campo`.
- O vermelho é acento, não fundo: usar em botões principais, indicador do item ativo no menu, foco, gráficos e no TOTAL do PDV. Evitar áreas grandes vermelhas.
- Os gráficos usam paletas derivadas dos tokens e são re-renderizados ao trocar de tema.
- Cores de categoria: treze tokens `--cat-*` (cinza, grafite, azul, índigo, ciano, verde, lima, âmbar, laranja, marrom, rosa, fúcsia, roxo; as cinco novas em 2026-12-16, migrações `catalogo.0004` e `financeiro.0007` só trocam as opções), com valor próprio em cada tema, usados via `.cat-<cor>` com `.etiqueta-categoria` ou `.ponto-cor`. Não há vermelho na lista, para não confundir com erro nem com o acento.

### Tipografia
- **Inter** (ou Geist) para a interface, vendorizada em `static/`.
- **`font-variant-numeric: tabular-nums`** em todo valor monetário, quantidade e tabela.
- Escala: 12 / 14 (padrão) / 16 / 20 / 24 / 32 / 48 (total do PDV no desktop: 48–64).

### Layout geral (fora do PDV)
- **Menu lateral retrátil:** expandido (≈248px, ícone + texto) ou recolhido (≈72px, só ícones com tooltip). Estado salvo em `localStorage`. No celular vira **drawer** sobreposto, aberto pelo botão hambúrguer.
- Itens: Painel · PDV · Vendas · Produtos · Estoque · Clientes · Financeiro · Relatórios · Configurações. Badges de alerta em Estoque e Financeiro.
- Topo: título da página e breadcrumb, busca global (produto/cliente/venda, `Ctrl+K`), alternador de tema, status do caixa e menu do usuário.
- Conteúdo com largura máxima confortável e grade de 12 colunas.

### Componentes (criar na Fase 0, em `templates/components/`)
Botão (primário, secundário, fantasma, perigo; tamanhos sm/md/lg/xl para o PDV) · Input/Select/Textarea com label, ajuda e erro · Input monetário com máscara R$ · Card · Card de KPI (valor, variação ▲▼, sparkline) · Tabela (cabeçalho fixo, zebra suave, vazio e carregando) · Badge · Modal · Bottom sheet (mobile) · Toast · Empty state com ilustração simples e ação · Skeleton loading · Abas · Paginação · Filtro de período.

### Microinterações
Transições de 150–200 ms. Foco visível sempre (anel na cor `--primary`). Respeitar `prefers-reduced-motion`. Estados de carregamento com HTMX (`hx-indicator`) em toda ação que demorar mais de 300 ms.

### Página de styleguide
Criar `/ui/` (apenas admin, em dev) mostrando todos os componentes nos dois temas. Usar essa página para validar o visual antes de construir as telas.

---

## 8. Plano de execução por fases

**Regra de ouro: uma fase por vez.** No início de cada fase:
1. Releia este arquivo e a seção "Estado atual" (§13).
2. Apresente um plano curto da fase (arquivos, models, telas) e **espere o OK** do Andrey.
3. Implemente em passos pequenos, rodando testes e lint a cada passo.
4. Ao final, verifique os **critérios de pronto**, atualize §13 e sugira a mensagem de commit.

### Fase 0: Fundação
- Projeto Django, settings `base/dev/prod`, `.env`, Postgres via Docker Compose (dev opcional).
- Tailwind v4 (CLI standalone) com tokens dos dois temas, `input.css` → `output.css`, comando de watch.
- `Usuario` customizado (antes da primeira migração!), login/logout com tela de login caprichada, papéis.
- `base.html` com menu lateral retrátil + drawer mobile + topo + alternador de tema sem flash.
- Biblioteca de componentes + página `/ui/`.
- `Configuracao` singleton + tela de configurações.
- Mixins base de CBV em `apps/core/mixins.py` (§3.1), com testes.
- pytest, ruff e um `Makefile` (ou `justfile`) com os comandos da §10.

**Pronto quando:** login funciona; os dois temas aparecem corretamente em todas as páginas e sem flash; o menu recolhe/expande e lembra o estado; o drawer funciona no celular; `/ui/` mostra todos os componentes; `pytest` e `ruff` passam.

### Fase 1: Catálogo
- Categorias, produtos (CRUD), código interno automático, imagem opcional, favoritos do PDV.
- Leitura de código: campo de leitor USB + `scanner.js` com câmera (BarcodeDetector → fallback ZXing).
- Endpoint de busca rápida (HTMX/JSON) por código ou nome.
- Importação de produtos via CSV (modelo para download).

**Pronto quando:** bipar um código no cadastro abre o produto existente ou pré-preenche um novo; a câmera do celular lê EAN-13 em boa luz; a busca responde em < 200 ms com 2.000 produtos.

### Fase 2: Estoque
- `registrar_movimento()` + custo médio; fornecedores; entrada (rascunho → confirmada) com fluxo bipa-e-digita; saídas/ajustes/perdas; kardex; inventário; alertas; embalagem (fardo) se aprovado.

**Pronto quando:** testes cobrem custo médio, entrada confirmada/cancelada, ajuste e inventário; `estoque_atual` sempre bate com a soma dos movimentos (teste dedicado + comando `verificar_estoque`).

### Fase 3: Financeiro base
- Formas de pagamento (seeds), taxas de cartão com simulador, sessões de caixa (abrir, suprimento, sangria, fechar com conferência por forma).

**Pronto quando:** o valor esperado na gaveta está correto em todos os cenários testados; a taxa certa é escolhida por forma/bandeira/parcelas/vigência.

### Fase 4: PDV
- Tela completa desktop + mobile, atalhos, multiplicador, favoritos, item avulso, pagamento múltiplo, troco, desconto com PIN, `finalizar_venda` atômico, cupom 80 mm, carrinho persistido, cancelamento de venda com estorno.

**Pronto quando:** uma venda de 10 itens bipados é concluída em menos de 30 s só com teclado; funciona confortavelmente num celular de 360px de largura; testes cobrem venda simples, pagamento dividido, cartão com taxa, estoque negativo permitido/bloqueado e cancelamento com estorno.

### Fase 5: Clientes
- CRUD de clientes (inativar em vez de excluir), cadastro rápido e escolha do cliente no PDV (F3), ficha com números e histórico, busca no `Ctrl+K`. Sem fiado.

### Fase 6: Despesas e fluxo de caixa
- Categorias de despesa (seeds), contas a pagar, recorrência mensal, pagar pela gaveta ou por fora, conta ao fornecedor na confirmação da entrada e tela de fluxo de caixa (realizado + previsto).

### Fase 7: Relatórios
- Todos os relatórios da §6.5, com filtros, comparação, gráficos e exportação. Começar por Vendas → Produtos → Financeiro (DRE) → Estoque → Clientes → Projeções.

**Pronto quando:** totais de vendas, caixa e DRE batem entre si num mesmo período (teste de consistência); cada relatório carrega em < 1 s com 1 ano de dados simulados.

### Fase 8: Painel inicial
- Todos os cards da §6.6, versão admin e versão operador, com consultas otimizadas (agregações no banco e cache de curta duração quando fizer sentido).

### Fase 9: Polimento e produção
- PWA (manifest, ícones, service worker que mantém o "app shell" em cache), QR Code Pix estático (se aprovado), backups automáticos do banco, `Dockerfile` de produção, deploy, revisão de acessibilidade e de performance.

---

## 9. Testes e qualidade
- Testes obrigatórios para **todo service** que mexe em estoque ou dinheiro, cobrindo os casos de borda.
- Factories com `factory_boy`; comando `seed_demo` gera ~300 produtos, ~50 clientes e 6 meses de vendas realistas (mais movimento no fim de semana e à tarde) para testar relatórios e painel.
- Antes de dizer que uma tarefa está pronta: `ruff check`, `ruff format --check` e `pytest` passando.
- Verificar visualmente nos **dois temas** e em **360px, 768px e 1440px**.

---

## 10. Comandos

```bash
# ambiente (Windows/PowerShell; no Linux/macOS: source .venv/bin/activate)
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
just setup            # baixa o Tailwind, cria o .env, migra e gera o CSS
python manage.py createsuperuser

# dia a dia
just dev              # runserver + Tailwind em watch, num terminal só
just run              # só o runserver
just css-watch        # só o Tailwind (outro terminal)
just css-build        # CSS minificado para produção

# banco
just migrate
just migrations

# qualidade (tudo isto precisa passar antes de dizer que está pronto)
just check            # ruff check + ruff format --check + pytest + manage.py check + migrações em dia
just format           # corrige o que der e formata
just test -k caixa    # pytest com argumentos

# utilitários do projeto
python scripts/baixar_vendor.py      # atualiza htmx/alpine/inter/lucide/zxing (versões fixas no script)
python manage.py seed_demo           # dados de demonstração (só com DEBUG e banco sem vendas; --meses 6 --vendas-por-dia 60 --produtos 300 --semente 2026 --forcar)
python manage.py verificar_estoque   # estoque_atual × soma dos movimentos (sai com erro se divergir)
python manage.py gerar_recorrentes   # gera as despesas mensais até o fim do mês que vem (as telas já fazem isso ao abrir)
python manage.py backup             # cópia do banco + fotos/anexos (.zip) em STAHL_PASTA_BACKUP; apaga as de 30+ dias
python manage.py restaurar_backup <arquivo.zip>  # volta um backup (com o servidor parado); antes copia o estado atual

# servidor da loja (ver docs/servidor_loja.md)
.venv\Scripts\python.exe scripts\instalar_loja.py  # no computador da loja, como administrador: .env, firewall, início automático, Tailscale
just servidor                       # waitress na porta 8000 (settings loja), com backup a cada 6 h
```

Atualize esta seção sempre que um comando mudar.

---

## 11. O que NÃO fazer
- Não escrever function-based views nem usar `@login_required`/`@require_POST` em funções: use CBV + mixins.
- Não trocar a stack (Django + Tailwind) nem introduzir SPA/React/Vue/DRF como front.
- Não usar `DeleteView` em vendas, movimentos, lançamentos, produtos ou clientes (inativar ou cancelar).
- Não alterar `estoque_atual` ou totais de caixa fora dos services.
- Não apagar vendas, movimentos ou lançamentos financeiros (nem pelo admin do Django: desabilitar o delete nesses models).
- Não usar `float` para dinheiro.
- Não confiar em valores vindos do JavaScript do PDV.
- Não carregar bibliotecas por CDN em produção (o caixa não pode depender disso).
- Não usar cores fora dos tokens.
- Não criar telas com várias ações principais competindo.
- Não avançar de fase sem os critérios de pronto e sem o OK do Andrey.
- Não alterar models de fases concluídas sem explicar o impacto e a migração.

---

## 12. Decisões em aberto [CONFIRMAR]
1. ~~**Hospedagem**~~: resolvido em 2026-12-16 (computador da loja + Tailscale; ver "Decisões tomadas").
2. ~~**"Vender no preço"**~~: resolvido em 2026-12-14 (preço fixo por unidade, sem atacado).
3. ~~**Fiado**~~: resolvido em 2026-12-15 (não vai existir).
4. **Impressora térmica:** modelo ainda não definido (por enquanto não há impressora). Cupom em 80 mm, configurável para 58 mm em Configurações; A4/PDF pelo navegador.
5. ~~**Leitor de código de barras**~~: resolvido em 2026-12-14 (USB modo teclado no computador, câmera no celular).
6. ~~**Pix**~~: resolvido em 2026-12-16 (QR com o valor da venda, ligável em Configurações; ver "Decisões tomadas").
7. **NFC-e:** confirmar que fica fora por enquanto.
8. **Usuários:** quantas pessoas vão operar o caixa?
9. ~~**Logo e identidade da Stahl Tecnologias**~~: resolvido em 2026-12-14 (ver abaixo).

## Decisões tomadas
_(Registrar aqui cada decisão confirmada, com data. Ex.: "2026-12-15: hospedagem local + backup na nuvem.")_

- **2026-12-14: Django 6.1** em vez de 5.x. Os template partials nativos (`template.html#trecho`) combinam com HTMX e com o `HtmxTemplateMixin`. Migrar para a 6.2 LTS quando sair (prevista para abril/2027).
- **2026-12-14: Logo.** O PNG enviado foi vetorizado (`templates/components/logo.html` e `logo_marca.html`). A base usa a cor do texto do tema e o acento segue `--primary` (azul-ardósia no claro, vermelho no escuro). Para voltar ao azul original, basta `--logo-acento: #006cfd` no `input.css`. O original e os ícones (favicon, apple-touch, PWA 192/512) estão em `static/img/marca/`.
- **2026-12-14: Dependências extras:** Pillow (exigido pelos `ImageField`) e rust-just (executor de tarefas instalado via pip, porque o Windows não tem `make`).
- **2026-12-14: Banco em dev:** SQLite, porque a máquina não tem Docker. O `docker-compose.yml` com Postgres fica pronto para quando houver Docker.
- **2026-12-14: Contraste AA.** Dois tokens novos para fechar os pares que não passavam: `--primary-solid` (botão primário; #D62F32 no escuro, igual ao `--primary` no claro) e `--campo` (fundo dos inputs; `--surface` no claro, `--surface-2` no escuro). Todos os pares principais passam AA.
- **2026-12-14: Preço fixo.** Cada produto tem um preço por unidade, sem balança e sem preço de atacado. Se o atacado vier a existir, entra depois com uma migração simples.
- **2026-12-14: Leitor.** O computador do caixa usa leitor USB em modo teclado (digita o código e manda Enter); no celular, a câmera.
- **2026-12-15: Estoque (Fase 2).** Fardo/caixa como `ProdutoEmbalagem` (código que vale N unidades); validade por lote com saída FEFO e alerta; entrada confirmada pode ser cancelada pelo admin, com motivo e estorno (`ESTORNO_ENTRADA`, que desfaz a média quando ainda sobra estoque).
- **2026-12-15: Caixa (Fase 3).** Fechamento **às cegas**: o operador digita o que contou por forma sem ver o esperado; esperado e diferença só aparecem para o admin (tela, relatório e cupom). Cupom de 80 mm com largura configurável (`Configuracao.largura_cupom_mm`: 80 ou 58) e versão A4, que também serve para "Salvar como PDF" no navegador (sem biblioteca de PDF). Nenhuma taxa de cartão vem pronta: o Andrey cadastra pela tela; sem taxa, o cartão entra pelo valor cheio.
- **2026-12-15: PDV (Fase 4).** O cartão cai na hora: `TaxaCartao.prazo_recebimento_dias` passa a ter padrão 0 e a previsão do pagamento é a data da venda (a taxa continua descontada). Item avulso pode ser lançado pelo operador. Cancelar venda de caixa já fechado devolve o dinheiro pela gaveta aberta de quem cancela. `MovimentoEstoque` ganhou o campo `venda` (origem do movimento).
- **2026-12-15: Sem fiado.** A loja não vende fiado. Saíram `FormaPagamento.Tipo.FIADO` e `MovimentoCaixa.Tipo.RECEBIMENTO_FIADO`; a migração `financeiro.0004` apaga a forma "Fiado" (inativa) criada pela 0002 ou, se algo já a usasse, a transforma em "Outro" inativa. O cliente serve para histórico e relatórios.
- **2026-12-15: Clientes (Fase 5).** O operador cadastra e edita clientes; inativar é só do admin. `Venda.cliente` é opcional. O telefone não se repete entre clientes ativos e o CPF não se repete nunca.
- **2026-12-15: Despesas (Fase 6).** Sem model `Recebivel`: o cartão cai na hora, então o fluxo usa o líquido e a `previsao_recebimento` do `Pagamento`. A despesa do caixa (tela do caixa e F6 no PDV) pede categoria (padrão "Outros") e vira uma `Despesa` já paga pela gaveta. Ao confirmar a entrada de mercadoria, a conta ao fornecedor sai por padrão como **já paga** (por fora do caixa, na data da entrada); dá para escolher "a pagar" (com vencimento) ou "não lançar". Cancelar a entrada cancela a conta que ainda não foi paga. As recorrências mensais são geradas ao abrir a lista de despesas ou o fluxo (sem agendador; há o comando `gerar_recorrentes`). Despesa paga não muda valor nem vencimento: cancela e lança de novo.
- **2026-12-15: ApexCharts 4 (licença).** Desde a v4 a licença é dupla: a Community License é gratuita para quem fatura menos de US$ 2 milhões por ano (caso do mercado); revenda/OEM exige licença paga. Se o sistema for vendido para outros clientes, rever (alternativa livre: Chart.js, MIT).
- **2026-12-15: Relatórios (Fase 7).** Exportar = CSV que abre no Excel (UTF-8 com BOM, `;`, vírgula decimal, proteção contra fórmula), sem biblioteca nova. A DRE conta as despesas pelo **vencimento** (competência), pagas ou não; a conta de compra de mercadoria (`Despesa.entrada`) **não** entra como despesa, porque vira CMV quando o produto é vendido. Curva ABC: o produto é A enquanto o acumulado *antes* dele for < 80% (B até 95%). Segmentos de clientes (últimos 180 dias): Novos (1ª compra há ≤ 30 dias), Fiéis (≥ 4 compras e comprou nos últimos 30 dias), Em risco (≥ 4 compras e sumiu há 30+ dias), Ocasionais (o resto). Previsão do mês: média do mesmo dia da semana nas últimas 8 semanas (faixa pelos quartis). O `seed_demo` foi antecipado para a Fase 7.
- **2026-12-15: Painel (Fase 8).** Sem o card "recebíveis nos próximos 7 dias" (o cartão cai na hora). O operador vê Hoje e meta, o próprio caixa (sem o valor esperado: fechamento às cegas), mais vendidos só em quantidade, clientes por frequência, horários de pico, alertas de estoque (levam à lista de produtos) e a dica do dia; sem lucro, margem, previsão, formas de pagamento, contas e clientes por valor. "Hoje" compara com a média do mesmo dia da semana **até o mesmo horário** (8 semanas). Hoje e caixa são ao vivo; o resto fica 10 min em cache.
- **2026-12-15: Campo de produto com sugestões.** `InputProduto` (entrada, inventário e ajuste) mostra a lista enquanto se digita; escolher troca o texto pelo código do produto (barras ou interno), então o servidor sempre recebe um código exato. O leitor USB continua igual (só números: Enter manda o código). Cadastros de cliente, fornecedor e despesa ganharam seções, exemplos nos campos, máscara de telefone/CPF/CNPJ (`x-mascara`, só visual) e o anexo `InputArquivo`.
- **2026-12-16: "Categorias" do catálogo viram "Grupos" na tela.** Só os textos mudaram (menu, títulos, filtros, relatórios, CSV; URL `/produtos/grupos/`; o modelo de importação usa a coluna `grupo` e ainda aceita `categoria`). No código e no banco continua `Categoria`/`categoria` (migrações `catalogo.0003` e `estoque.0003` só trocam rótulos). As categorias de **despesa** (Financeiro) continuam "categorias".
- **2026-12-16: Servidor na loja (sem domínio nem VPS).** O computador do mercado roda o sistema com **waitress** (dependência nova, aprovada) e as settings `config.settings.loja`: `DEBUG` desligado, chave secreta no `.env`, hosts = nome/IPs da máquina + o endereço do Tailscale, cookies sem `secure` (o Wi-Fi da loja é http). O próprio Django entrega `/static/` (público) e `/media/` (com login; anexos de despesa só para o admin) em `apps/core/arquivos.py`, sem nginx. **Tailscale** (`tailscale serve`) dá https para a câmera do celular e acesso de fora, só para aparelhos da conta. `scripts/servidor.py` gera o CSS, migra, junta os estáticos e faz backup ao ligar e a cada 6 h (comando `backup`: cópia segura do SQLite + `media/` em .zip, 30 dias). `scripts/instalar_loja.py` cria o `.env`, libera a porta no firewall (redes privadas) e registra o início automático no Agendador de Tarefas. O `manage.py` lê `DJANGO_SETTINGS_MODULE` do `.env`.
- **2026-12-16: Fase 9.** **QR Code do Pix** com o valor da venda (BR Code estático do Banco Central, desenhado com `segno`), ligado/desligado em Configurações ("Pix no caixa": chave, nome de quem recebe, cidade); o sistema não consulta o banco, então quem está no caixa confere se o Pix caiu antes de finalizar. **Usuários** cadastrados dentro do sistema (`/configuracoes/usuarios/`, só admin): criar, papel, desativar (nunca apagar), definir senha; o admin não pode se desativar nem tirar o próprio papel, e sempre sobra um admin ativo. Todos trocam a própria senha. **PWA:** manifest, `/sw.js` e página offline; o service worker guarda só o visual (CSS, JS, fontes, ícones), telas e dados vêm sempre do servidor. Só registra em https (Tailscale) ou localhost e com `DEBUG` desligado (`STAHL_PWA`). **Restaurar backup** por comando (`restaurar_backup`). **Sem Dockerfile** por enquanto (o servidor é o computador da loja).
- **2026-12-14: Custo unitário com 4 casas.** Custo médio, custo da entrada e snapshot do custo na venda usam `decimal_places=4`, para o arredondamento não se acumular no CMV (ex.: fardo de 12 por R$ 10,00 = R$ 0,8333 a unidade). Na tela tudo aparece em centavos.

---

## 13. Estado atual
_(O Claude Code atualiza esta seção ao final de cada fase ou sessão.)_

- [x] Fase 0: Fundação (2026-12-14, revisada)
- [x] Fase 1: Catálogo (2026-12-15, revisada)
- [x] Fase 2: Estoque (2026-12-15, revisada)
- [x] Fase 3: Financeiro base (2026-12-15, revisada)
- [x] Fase 4: PDV (2026-12-15, revisada)
- [x] Fase 5: Clientes (2026-12-15, revisada)
- [x] Fase 6: Despesas e fluxo de caixa (2026-12-15, revisada)
- [x] Fase 7: Relatórios (2026-12-15, revisada)
- [x] Fase 8: Painel inicial (2026-12-15, revisada)
- [x] Fase 9: Polimento e produção (2026-12-16, aguardando revisão do Andrey)

**Última sessão:** 2026-12-16. Grupos no catálogo, servidor da loja (waitress + Tailscale) e a Fase 9:
- **Pix:** `apps/financeiro/pix.py` (BR Code com CRC16, confere com o exemplo do manual do Banco Central; chave normalizada: celular +55, CPF com dígito, CNPJ, e-mail, aleatória). `Configuracao` ganhou `pix_qr_ativo`, `pix_chave`, `pix_nome_recebedor`, `pix_cidade` (migração `core.0003_pix_qr`). No PDV, escolher Pix abre o modal com o QR e o "copia e cola" (`PdvPixQrView`, `vendas/parciais/pix_qr.html`).
- **Usuários:** `apps/core/services.py::validar_mudanca_de_usuario`, telas `UsuarioListView/CreateView/UpdateView/SenhaView` e `MinhaSenhaView`; links no menu do usuário.
- **PWA:** `apps/core/pwa.py` (manifest, `/sw.js` com versão pelos arquivos, `/offline/`), registro em `app.js`.
- **Backup:** comando `restaurar_backup` (confere o zip, protege contra caminhos maliciosos, copia o estado atual antes de trocar).
- **Acessibilidade:** varredura de 90 telas (imagens, rótulos, nomes de botões/links, ids, `lang`, `h1`, `tabindex`): só faltavam o `h1` do PDV e o rótulo de um campo oculto. Foco visível com Tab nos dois temas; modais fecham com Esc.
- **Desempenho** (1 ano de demonstração, SQLite, sem cache): busca do PDV 7 a 13 ms; listas 20 a 70 ms; relatórios 80 a 520 ms (o mais lento é o Financeiro); painel 454 ms (com cache, ~50 ms). Sem N+1; nenhum índice novo.
- 672 testes; ruff limpo.

**Critérios (Fase 9):** navegador (Edge, servidor da loja na porta 8001 com o banco de demonstração): Pix ligado em Configurações e QR com o valor no PDV; usuário criado; service worker ativo com o visual em cache e a página offline sem rede; telas novas em 360 e 1440 px nos dois temas sem rolagem lateral e sem erro no console.

**Fase 8** (`/`): cards do painel em `templates/painel/cards/`, service `apps/relatorios/services/painel.py`, versão do operador sem custo/lucro; campo de produto com sugestões e cadastros em seções.

**Fase 7** (`/relatorios/`, só admin): services puros em `apps/relatorios/services/` (vendas, produtos, financeiro/DRE, estoque, clientes, projeções), filtro de período com comparação, Exportar (CSV) e Imprimir/PDF; `seed_demo`. O mais lento com 1 ano de dados é o Financeiro (444 ms no período padrão).

**Fase 6** (`/financeiro/despesas/` e `/financeiro/fluxo/`): despesas, pagar pela gaveta ou por fora, recorrência mensal, conta ao fornecedor na entrada, fluxo de caixa. **Fase 5** (`apps/clientes`): cadastro, ficha, F3 no PDV, `Ctrl+K`; sem fiado.

**Próximo passo:** o Andrey revisa a Fase 9. Depois: instalar no computador do mercado (`docs/servidor_loja.md`), cadastrar os usuários e a chave Pix, e testar o QR com um Pix de verdade de R$ 0,01.
**Pendências/observações:**
- Com mais dados (Postgres em produção), medir os relatórios de novo; se algum passar de 1 s, avaliar índices (explicar antes de criar).
- **Câmera no celular exige HTTPS** (ou `localhost`). Pelo Wi-Fi com `http://192.168...` o navegador bloqueia a câmera. Para testar agora: no Chrome do celular, `chrome://flags` → "Insecure origins treated as secure" com o endereço do servidor. A solução definitiva entra com a hospedagem (§12, item 1).
- A importação de produtos por CSV não lança estoque: o saldo inicial entra por inventário ou entrada.
- `Ctrl+K` busca produtos e clientes; vendas têm busca por número, produto ou cliente na própria lista.
- Listagens largas trocam lista por tabela conforme a largura do card (container queries `@2xl:`), não da tela, porque o menu lateral muda o espaço disponível.
- **Contraste:** resolvido (ver "Decisões tomadas"). Botão primário: 7,23:1 no claro e 4,87:1 no escuro. Placeholder no campo: 5,12:1 no claro e 6,02:1 no escuro.
- Usuários e senhas têm tela própria (`/configuracoes/usuarios/`, "Trocar minha senha"); o PIN, em "Meu PIN". O admin do Django (`/admin/`) fica só para emergências.
- O campo de dinheiro corrige o cursor no foco e no clique. Se a máscara ainda incomodar no celular, revisar.
- Menu: os itens de fases futuras aparecem como "Em breve" (`apps/core/menu.py`). Estoque e Financeiro têm badge (`ItemMenu.badge`).
- Os testes rodam em SQLite, que é o banco da loja. Postgres só se um dia for para VPS.
- Servidor da loja pronto (`docs/servidor_loja.md`), testado neste computador pelo IP da rede (login, telas, cadastro por modal, backup). Falta instalar no computador do mercado e configurar o Tailscale lá.
