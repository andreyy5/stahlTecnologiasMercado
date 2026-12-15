"""Dados de demonstração para ver relatórios e painel cheios.

Gera ~300 produtos, ~50 clientes, fornecedores, compras, perdas, despesas e meses de vendas
com o jeito de um mercado de bairro: mais movimento no fim de semana e à tarde, poucos
produtos fazendo a maior parte do faturamento, clientes fiéis, alguns que sumiram.

Só roda num banco SEM vendas (demonstração não se mistura com dado real) e com DEBUG
ligado (ou --forcar). Grava em lote para ser rápido: os movimentos de estoque são montados
em sequência, como o registrar_movimento faria, e no fim o comando confere tudo com o
verificar_estoque.
"""

import random
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.catalogo.codigos import digito_verificador
from apps.catalogo.models import Categoria, Produto
from apps.clientes.models import Cliente
from apps.core.models import Usuario
from apps.core.periodo import somar_meses
from apps.estoque.models import Entrada, Fornecedor, ItemEntrada, MovimentoEstoque
from apps.estoque.services import CHAVE_CACHE_ALERTAS, verificar_estoque
from apps.financeiro.models import (
    CaixaSessao,
    CategoriaDespesa,
    ConferenciaForma,
    Despesa,
    FormaPagamento,
    TaxaCartao,
)
from apps.financeiro.services import taxa_vigente
from apps.vendas.models import ItemVenda, Pagamento, Venda

ZERO = Decimal("0")
CENTAVO = Decimal("0.01")
CUSTO = Decimal("0.0001")
Tipo = MovimentoEstoque.Tipo

# (categoria, cor do catálogo, fornecedor): [(produto, preço, vende por unidade avulsa?)]
CATALOGO = {
    ("Mercearia", "ambar", "Distribuidora Boa Vista"): [
        ("Arroz tipo 1 5 kg", "24.90"),
        ("Feijão carioca 1 kg", "8.49"),
        ("Açúcar cristal 1 kg", "4.99"),
        ("Café torrado 250 g", "14.90"),
        ("Óleo de soja 900 ml", "7.49"),
        ("Macarrão espaguete 500 g", "4.29"),
        ("Farinha de mandioca 1 kg", "7.90"),
        ("Sal refinado 1 kg", "2.49"),
        ("Leite em pó 400 g", "18.90"),
        ("Flocão de milho 500 g", "2.99"),
        ("Extrato de tomate 340 g", "3.79"),
        ("Sardinha em lata 125 g", "5.49"),
        ("Biscoito cream cracker 400 g", "6.49"),
        ("Margarina 500 g", "8.99"),
        ("Achocolatado 400 g", "9.49"),
        ("Leite integral 1 L", "5.99"),
    ],
    ("Bebidas", "azul", "Distribuidora Boa Vista"): [
        ("Refrigerante cola 2 L", "9.99"),
        ("Refrigerante guaraná 2 L", "7.99"),
        ("Suco de caixinha 1 L", "6.49"),
        ("Refrigerante lata 350 ml", "4.50"),
        ("Energético 473 ml", "9.90"),
        ("Suco em pó", "1.29"),
    ],
    ("Água", "ciano", "Águas Serra Azul"): [
        ("Água mineral 500 ml", "2.00"),
        ("Água mineral 1,5 L", "3.50"),
        ("Água mineral galão 20 L", "12.00"),
        ("Água com gás 500 ml", "3.00"),
        ("Fardo de água 500 ml com 12", "18.00"),
    ],
    ("Bomboniere", "rosa", "Doces do Maranhão"): [
        ("Chocolate barra 90 g", "7.99"),
        ("Bala de goma 100 g", "4.49"),
        ("Salgadinho 45 g", "4.99"),
        ("Pipoca doce", "2.50"),
        ("Wafer 115 g", "3.99"),
        ("Pirulito", "0.50"),
        ("Chiclete", "0.50"),
    ],
    ("Padaria", "laranja", "Padaria Pão Quente"): [
        ("Pão de forma 500 g", "8.99"),
        ("Bolo de pote", "7.00"),
        ("Biscoito caseiro 200 g", "6.00"),
        ("Rosca doce", "9.50"),
    ],
    ("Limpeza", "verde", "Atacado Sertão Forte"): [
        ("Detergente 500 ml", "2.79"),
        ("Sabão em pó 800 g", "12.90"),
        ("Água sanitária 1 L", "4.49"),
        ("Desinfetante 500 ml", "4.99"),
        ("Esponja dupla face", "1.99"),
        ("Amaciante 2 L", "13.90"),
        ("Sabão em barra 5 un", "9.90"),
    ],
    ("Higiene", "roxo", "Atacado Sertão Forte"): [
        ("Sabonete 85 g", "2.49"),
        ("Creme dental 90 g", "4.29"),
        ("Papel higiênico 4 rolos", "7.49"),
        ("Shampoo 350 ml", "14.90"),
        ("Desodorante aerosol", "13.90"),
        ("Absorvente com 8", "6.99"),
    ],
    ("Frios", "cinza", "Distribuidora Boa Vista"): [
        ("Mortadela 200 g", "5.49"),
        ("Queijo mussarela 200 g", "10.90"),
        ("Presunto 200 g", "7.90"),
        ("Iogurte 170 g", "2.99"),
        ("Manteiga 200 g", "11.90"),
    ],
}
# Itens sem código de barras, vendidos pelo botão de favorito no PDV.
FAVORITOS = [
    ("Bomboniere", "Bombom avulso", "1.50"),
    ("Bomboniere", "Paçoca", "1.00"),
    ("Bomboniere", "Geladinho", "2.00"),
    ("Bomboniere", "Cocada", "2.50"),
    ("Padaria", "Pão francês", "0.80"),
    ("Padaria", "Pão doce", "1.20"),
]
MARCAS = ["Bom Dia", "Sertão", "Boa Vista", "Real", "Ouro Fino", "Nordeste", "Família"]
NOMES = [
    "Ana",
    "Antônio",
    "Francisca",
    "José",
    "Maria",
    "Raimundo",
    "Luzia",
    "Pedro",
    "Rita",
    "Paulo",
    "Joana",
    "Carlos",
    "Marta",
    "Sebastião",
    "Lúcia",
    "Manoel",
    "Tereza",
    "João",
    "Helena",
    "Francisco",
    "Cícera",
    "Benedito",
    "Rosa",
    "Luiz",
    "Aparecida",
]
SOBRENOMES = [
    "Silva",
    "Sousa",
    "Santos",
    "Oliveira",
    "Pereira",
    "Costa",
    "Lima",
    "Rodrigues",
    "Alves",
    "Carvalho",
    "Araújo",
]
APELIDOS = ["Toinho", "Dona Rita", "Zé", "Tica", "Neguinho", "Dona Fran", "Chico", "Branca"]
# Peso das horas do dia (7h às 21h): pico de manhã cedo e no fim da tarde.
PESO_HORA = {
    7: 6,
    8: 8,
    9: 7,
    10: 6,
    11: 7,
    12: 5,
    13: 4,
    14: 4,
    15: 5,
    16: 7,
    17: 10,
    18: 11,
    19: 8,
    20: 4,
    21: 1,
}
# Segunda a domingo.
PESO_DIA_SEMANA = [0.85, 0.85, 0.9, 0.95, 1.15, 1.4, 0.9]
DESPESAS_FIXAS = [  # (categoria, descrição, valor, dia do vencimento, variação)
    ("Aluguel", "Aluguel do ponto", "1800.00", 5, 0),
    ("Salários/Pró-labore", "Pró-labore", "3000.00", 5, 0),
    ("Energia", "Conta de energia", "420.00", 12, 0.18),
    ("Água", "Conta de água", "95.00", 12, 0.1),
    ("Internet", "Internet", "109.90", 15, 0),
    ("Impostos", "Simples Nacional / MEI", "160.00", 20, 0.1),
]
MOTIVOS_CANCELAMENTO = ["Cliente desistiu", "Produto registrado errado", "Pagamento recusado"]


def _aware(dia: date, hora: int, minuto: int = 0, segundo: int = 0) -> datetime:
    return timezone.make_aware(datetime.combine(dia, time(hora, minuto, segundo)))


def _centavos(valor) -> Decimal:
    return Decimal(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


@contextmanager
def datas_manuais(*modelos):
    """Desliga auto_now/auto_now_add para gravar o passado com a data certa."""
    guardados = []
    for modelo in modelos:
        for campo in modelo._meta.concrete_fields:
            if getattr(campo, "auto_now", False) or getattr(campo, "auto_now_add", False):
                guardados.append((campo, campo.auto_now, campo.auto_now_add))
                campo.auto_now = campo.auto_now_add = False
    try:
        yield
    finally:
        for campo, auto_now, auto_now_add in guardados:
            campo.auto_now, campo.auto_now_add = auto_now, auto_now_add


class Command(BaseCommand):
    help = (
        "Gera dados de demonstração (produtos, clientes e meses de vendas). Só em banco sem vendas."
    )

    def add_arguments(self, parser):
        parser.add_argument("--meses", type=int, default=6, help="Meses de histórico (padrão 6).")
        parser.add_argument(
            "--vendas-por-dia", type=int, default=60, help="Média de vendas por dia (padrão 60)."
        )
        parser.add_argument(
            "--produtos", type=int, default=300, help="Quantos produtos (padrão 300)."
        )
        parser.add_argument("--semente", type=int, default=2026, help="Semente do sorteio.")
        parser.add_argument(
            "--forcar", action="store_true", help="Roda mesmo com DEBUG desligado (cuidado)."
        )

    def handle(self, *args, **opcoes):
        if not settings.DEBUG and not opcoes["forcar"]:
            raise CommandError(
                "DEBUG está desligado. Use --forcar se este banco é de demonstração."
            )
        if Venda.objects.exists():
            raise CommandError(
                "Este banco já tem vendas. O seed_demo só roda num banco sem vendas, para os "
                "dados de demonstração não se misturarem com os reais."
            )
        gerador = Gerador(
            meses=opcoes["meses"],
            vendas_por_dia=opcoes["vendas_por_dia"],
            n_produtos=opcoes["produtos"],
            semente=opcoes["semente"],
            saida=self.stdout,
        )
        with transaction.atomic():
            resumo = gerador.executar()
            divergencias = verificar_estoque()
            if divergencias:
                raise CommandError(f"Estoque não bateu em {len(divergencias)} produto(s).")
        cache.delete(CHAVE_CACHE_ALERTAS)
        self.stdout.write(self.style.SUCCESS(resumo))


class Gerador:
    def __init__(self, *, meses, vendas_por_dia, n_produtos, semente, saida):
        self.rng = random.Random(semente)
        self.hoje = timezone.localdate()
        self.agora = timezone.localtime()
        self.inicio = somar_meses(self.hoje, -meses)
        self.vendas_por_dia = vendas_por_dia
        self.n_produtos = n_produtos
        self.saida = saida
        self.saldo: dict[int, Decimal] = {}
        self.custo: dict[int, Decimal] = {}
        self.movimentos: list[MovimentoEstoque] = []
        self.n_vendas = 0

    # ---------------------------------------------------------------- cadastros

    def _usuarios(self):
        self.admin = Usuario.objects.filter(papel=Usuario.Papel.ADMIN).order_by("pk").first()
        if self.admin is None:
            self.admin = Usuario(
                username="admin.demo", first_name="Admin", papel=Usuario.Papel.ADMIN
            )
            self.admin.set_unusable_password()
            self.admin.save()
        self.operadores = []
        for login, nome in (("maria.demo", "Maria"), ("joao.demo", "João")):
            usuario, criado = Usuario.objects.get_or_create(
                username=login, defaults={"first_name": nome, "papel": Usuario.Papel.OPERADOR}
            )
            if criado:
                usuario.set_unusable_password()
                usuario.save()
            self.operadores.append(usuario)

    def _ean(self, usados: set) -> str:
        while True:
            # Prefixo 200: faixa de uso interno da loja, não colide com produto real.
            corpo = "200" + "".join(self.rng.choice("0123456789") for _ in range(9))
            codigo = corpo + str(digito_verificador(corpo))
            if codigo not in usados and not Produto.objects.filter(codigo_barras=codigo).exists():
                usados.add(codigo)
                return codigo

    def _produtos(self):
        self.categorias = {}
        self.fornecedores = {}
        fornecedor_da_categoria = {}
        for nome_cat, cor, nome_forn in CATALOGO:
            self.categorias[nome_cat], _ = Categoria.objects.get_or_create(
                nome=nome_cat, defaults={"cor": cor, "criado_por": self.admin}
            )
            if nome_forn not in self.fornecedores:
                self.fornecedores[nome_forn], _ = Fornecedor.objects.get_or_create(
                    nome=nome_forn, defaults={"criado_por": self.admin}
                )
            fornecedor_da_categoria[nome_cat] = self.fornecedores[nome_forn]

        base = [
            (cat, nome, preco) for (cat, _c, _f), itens in CATALOGO.items() for nome, preco in itens
        ]
        usados: set[str] = set()
        produtos = []
        for cat, nome, preco in FAVORITOS:
            produtos.append(self._novo_produto(cat, nome, Decimal(preco), None, favorito=True))
        indice = 0
        while len(produtos) < self.n_produtos:
            cat, nome, preco = base[indice % len(base)]
            marca = MARCAS[(indice // len(base)) % len(MARCAS)]
            fator = Decimal(str(self.rng.uniform(0.85, 1.2)))
            preco_marca = max(
                Decimal("0.50"), (Decimal(preco) * fator).quantize(Decimal("0.1")) - Decimal("0.01")
            )
            produtos.append(
                self._novo_produto(cat, f"{nome} {marca}", preco_marca, self._ean(usados))
            )
            indice += 1

        # Popularidade: poucos produtos vendem muito (curva ABC); alguns quase não vendem.
        ordem = list(range(len(produtos)))
        self.rng.shuffle(ordem)
        self.peso = {}
        for posicao, i in enumerate(ordem):
            produto = produtos[i]
            self.peso[produto.pk] = 1 / (posicao + 2) ** 0.9
        for produto in produtos[: len(FAVORITOS)]:
            self.peso[produto.pk] = 0.35  # pão e bombom saem toda hora
        menos_vendidos = sorted(produtos[len(FAVORITOS) :], key=lambda p: self.peso[p.pk])
        parados = menos_vendidos[:12]
        for produto in parados:
            self.peso[produto.pk] = 0.0

        self.produtos = produtos
        self.fornecedor_do_produto = {
            p.pk: fornecedor_da_categoria[p.categoria.nome] for p in produtos
        }
        # Custo de compra: 58% a 78% do preço; dois produtos com custo acima do preço.
        self.custo_compra = {
            p.pk: (p.preco_venda * Decimal(str(self.rng.uniform(0.58, 0.78)))).quantize(CUSTO)
            for p in produtos
        }
        for produto in self.rng.sample(produtos[len(FAVORITOS) :], 2):
            self.custo_compra[produto.pk] = (produto.preco_venda * Decimal("1.06")).quantize(CUSTO)
        total_peso = sum(self.peso.values())
        self.demanda_diaria = {
            pk: Decimal(str(self.vendas_por_dia * 4 * peso / total_peso))
            for pk, peso in self.peso.items()
        }
        Produto.objects.filter(pk__in=[p.pk for p in produtos]).update(
            criado_em=_aware(self.inicio - timedelta(days=1), 8)
        )

    def _novo_produto(self, categoria, nome, preco, codigo, favorito=False):
        produto = Produto(
            nome=nome,
            codigo_barras=codigo,
            categoria=self.categorias[categoria],
            preco_venda=preco,
            favorito_pdv=favorito,
            criado_por=self.admin,
        )
        if self.rng.random() < 0.4:
            produto.estoque_minimo = Decimal(self.rng.choice([5, 6, 10, 12, 20]))
        produto.save()
        return produto

    def _clientes(self):
        self.clientes = []
        telefones = set()
        for i in range(50):
            sobrenomes = self.rng.sample(SOBRENOMES, 2)
            nome = f"{self.rng.choice(NOMES)} {sobrenomes[0]} {sobrenomes[1]}"
            while (
                telefone := f"(99) 9{self.rng.randint(8100, 9999)}-{self.rng.randint(1000, 9999)}"
            ) in telefones:
                pass
            telefones.add(telefone)
            cliente = Cliente(
                nome=nome,
                apelido=APELIDOS[i] if i < len(APELIDOS) else "",
                telefone=telefone,
                criado_por=self.admin,
            )
            cliente.save()
            self.clientes.append(cliente)
        Cliente.objects.filter(pk__in=[c.pk for c in self.clientes]).update(
            criado_em=_aware(self.inicio, 8)
        )
        # Fiéis compram muito; alguns fiéis sumiram há mais de um mês; alguns são novos.
        self.peso_cliente = {}
        self.ativo_ate = {}
        self.ativo_desde = {}
        for i, cliente in enumerate(self.clientes):
            self.peso_cliente[cliente.pk] = 8 if i < 12 else 2 if i < 38 else 0.5
            if 12 <= i < 16 or i in (2, 5):
                self.ativo_ate[cliente.pk] = self.hoje - timedelta(days=self.rng.randint(35, 75))
            if i >= 44:
                self.ativo_desde[cliente.pk] = self.hoje - timedelta(days=self.rng.randint(5, 25))

    def _formas_e_taxas(self):
        formas = {f.tipo: f for f in FormaPagamento.objects.filter(ativa=True).order_by("ordem")}
        self.formas = [
            (formas[tipo], peso)
            for tipo, peso in (("dinheiro", 40), ("pix", 35), ("debito", 15), ("credito", 10))
            if tipo in formas
        ]
        if not self.formas:
            raise CommandError("Cadastre ao menos uma forma de pagamento ativa.")
        self.dinheiro = formas.get("dinheiro")
        if not TaxaCartao.objects.exists():
            for tipo, de, ate, pct in (
                ("debito", 1, 1, "1.99"),
                ("credito", 1, 1, "3.49"),
                ("credito", 2, 12, "4.99"),
            ):
                if tipo in formas:
                    TaxaCartao.objects.create(
                        forma=formas[tipo],
                        parcelas_de=de,
                        parcelas_ate=ate,
                        percentual=Decimal(pct),
                        vigencia_inicio=self.inicio,
                        criado_por=self.admin,
                    )
        self._taxas = {}

    def _taxa(self, forma, parcelas) -> Decimal:
        chave = (forma.pk, parcelas)
        if chave not in self._taxas:
            taxa = taxa_vigente(forma, parcelas=parcelas, data=self.hoje)
            self._taxas[chave] = taxa.percentual if taxa else ZERO
        return self._taxas[chave]

    # ---------------------------------------------------------------- estoque

    def _movimento(self, produto_pk, tipo, quantidade, quando, *, custo=None, **extra):
        """Mesmo cálculo do registrar_movimento: saldo e custo médio em sequência."""
        saldo_antes = self.saldo.get(produto_pk, ZERO)
        medio = self.custo.get(produto_pk, ZERO)
        saldo = saldo_antes + quantidade
        if tipo == Tipo.ENTRADA_COMPRA:
            if saldo_antes <= 0:
                medio = custo
            else:
                medio = ((saldo_antes * medio + quantidade * custo) / saldo).quantize(
                    CUSTO, ROUND_HALF_UP
                )
            custo_mov = custo
        else:
            custo_mov = medio
        self.saldo[produto_pk] = saldo
        self.custo[produto_pk] = medio
        movimento = MovimentoEstoque(
            produto_id=produto_pk,
            tipo=tipo,
            quantidade=quantidade,
            custo_unitario=custo_mov,
            saldo_apos=saldo,
            custo_medio_apos=medio,
            criado_em=quando,
            atualizado_em=quando,
            **extra,
        )
        self.movimentos.append(movimento)
        return movimento

    def _comprar(self, dia: date, inicial: bool = False):
        """Pedido por fornecedor: repõe o que está para acabar (ou monta o estoque inicial)."""
        pedidos: dict[int, list[tuple[int, Decimal]]] = {}
        for produto in self.produtos:
            demanda = self.demanda_diaria[produto.pk]
            saldo = self.saldo.get(produto.pk, ZERO)
            alvo = max(demanda * 18, produto.estoque_minimo * 2, Decimal("6"))
            if not inicial and saldo > max(demanda * 7, produto.estoque_minimo):
                continue
            quantidade = (alvo - max(saldo, ZERO)).quantize(Decimal("1"), rounding=ROUND_CEILING)
            if quantidade <= 0:
                continue
            fornecedor = self.fornecedor_do_produto[produto.pk]
            pedidos.setdefault(fornecedor.pk, []).append((produto.pk, quantidade))

        meses_passados = (dia - self.inicio).days / 30
        quando = _aware(dia, 6, self.rng.randint(0, 40))  # antes de abrir o caixa
        for fornecedor_pk, itens in pedidos.items():
            entrada = Entrada.objects.create(
                fornecedor_id=fornecedor_pk,
                numero_nota=str(self.rng.randint(10000, 99999)),
                data=dia,
                status=Entrada.Status.CONFIRMADA,
                confirmada_em=quando,
                confirmada_por=self.admin,
                observacao="Estoque inicial" if inicial else "",
                criado_por=self.admin,
                criado_em=quando,
                atualizado_em=quando,
            )
            total = ZERO
            for ordem, (produto_pk, quantidade) in enumerate(itens):
                # Custo sobe ~0,6% ao mês, com uma variação de nota para nota.
                inflacao = Decimal(str(1 + 0.006 * meses_passados + self.rng.uniform(-0.03, 0.03)))
                custo = (self.custo_compra[produto_pk] * inflacao).quantize(CUSTO)
                item = ItemEntrada.objects.create(
                    entrada=entrada,
                    produto_id=produto_pk,
                    quantidade=quantidade,
                    custo_unitario=custo,
                    ordem=ordem,
                )
                self._movimento(
                    produto_pk,
                    Tipo.ENTRADA_COMPRA,
                    quantidade,
                    quando,
                    custo=custo,
                    entrada=entrada,
                    item_entrada=item,
                    motivo=f"Entrada nº {entrada.pk}",
                    criado_por=self.admin,
                )
                total += _centavos(quantidade * custo)
            Entrada.objects.filter(pk=entrada.pk).update(valor_total=total)
            Despesa.objects.create(
                descricao=(
                    f"Compra de mercadoria · {entrada.fornecedor.nome} · nota {entrada.numero_nota}"
                ),
                categoria=self.cat_despesa["Fornecedores"],
                valor=total,
                vencimento=dia,
                fornecedor_id=fornecedor_pk,
                entrada=entrada,
                pago_em=dia,
                pago_por=self.admin,
                origem=Despesa.Origem.CONTA,
                criado_por=self.admin,
                criado_em=quando,
                atualizado_em=quando,
            )

    def _perda(self, dia: date):
        candidatos = [p for p in self.produtos if self.saldo.get(p.pk, ZERO) > 3]
        if not candidatos:
            return
        produto = self.rng.choice(candidatos)
        tipo = self.rng.choice([Tipo.PERDA_AVARIA, Tipo.PERDA_VENCIMENTO, Tipo.CONSUMO_INTERNO])
        motivo = {
            Tipo.PERDA_AVARIA: "Embalagem rasgada",
            Tipo.PERDA_VENCIMENTO: "Venceu na prateleira",
            Tipo.CONSUMO_INTERNO: "Uso na loja",
        }[tipo]
        quando = _aware(dia, 22, self.rng.randint(30, 59))  # depois de fechar
        self._movimento(
            produto.pk,
            tipo,
            -Decimal(self.rng.randint(1, 2)),
            quando,
            motivo=motivo,
            criado_por=self.admin,
        )

    # ---------------------------------------------------------------- vendas

    def _horarios(self, dia: date, quantidade: int) -> list[datetime]:
        horas = list(PESO_HORA)
        pesos = list(PESO_HORA.values())
        momentos = []
        for _ in range(quantidade):
            hora = self.rng.choices(horas, pesos)[0]
            momento = _aware(dia, hora, self.rng.randint(0, 59), self.rng.randint(0, 59))
            if dia == self.hoje and momento > self.agora:
                continue
            momentos.append(momento)
        return sorted(momentos)

    def _cliente_do_dia(self, dia: date):
        if self.rng.random() > 0.28:
            return None
        candidatos = [
            c
            for c in self.clientes
            if self.ativo_ate.get(c.pk, dia) >= dia and self.ativo_desde.get(c.pk, dia) <= dia
        ]
        if not candidatos:
            return None
        return self.rng.choices(candidatos, [self.peso_cliente[c.pk] for c in candidatos])[0]

    def _dia_de_vendas(self, dia: date, indice_dia: int, total_dias: int):
        operador = self.operadores[indice_dia % len(self.operadores)]
        abertura = Decimal("100.00")
        aberto_em = _aware(dia, 6, 50)
        sessao = CaixaSessao.objects.create(
            operador=operador,
            aberto_em=aberto_em,
            valor_abertura=abertura,
            criado_por=operador,
            criado_em=aberto_em,
            atualizado_em=aberto_em,
        )
        tendencia = 0.9 + 0.2 * indice_dia / max(total_dias, 1)  # o mercado cresce um pouco
        media = self.vendas_por_dia * PESO_DIA_SEMANA[dia.weekday()] * tendencia
        quantidade = max(1, round(media * self.rng.uniform(0.82, 1.18)))
        momentos = self._horarios(dia, quantidade)

        vendas, itens_por_venda, pagamentos_por_venda = [], [], []
        disponiveis = [p for p in self.produtos if self.peso[p.pk] > 0]
        pesos = [self.peso[p.pk] for p in disponiveis]
        for momento in momentos:
            n_itens = self.rng.choices([1, 2, 3, 4, 5, 6, 8], [30, 25, 18, 11, 7, 5, 4])[0]
            escolhidos = {}
            for produto in self.rng.choices(disponiveis, pesos, k=n_itens):
                qtd = (
                    self.rng.choice([1, 1, 1, 2, 2, 3, 4, 6])
                    if produto.preco_venda < 3
                    else self.rng.choice([1, 1, 1, 1, 2])
                )
                escolhidos[produto] = escolhidos.get(produto, 0) + qtd
            linhas = []
            subtotal = ZERO
            for produto, qtd in escolhidos.items():
                qtd = Decimal(qtd)
                total_item = _centavos(produto.preco_venda * qtd)
                subtotal += total_item
                linhas.append((produto, qtd, total_item))
            desconto, autorizou = ZERO, None
            sorteio = self.rng.random()
            if subtotal >= 20 and sorteio < 0.03:
                desconto = (subtotal * Decimal("0.05")).quantize(
                    Decimal("0.1"), rounding=ROUND_DOWN
                )
            elif subtotal >= 50 and sorteio < 0.04:
                desconto, autorizou = _centavos(subtotal * Decimal("0.10")), self.admin
            total = subtotal - desconto

            forma = self.rng.choices([f for f, _ in self.formas], [p for _, p in self.formas])[0]
            parcelas = 1
            if forma.tipo == "credito" and total >= 80 and self.rng.random() < 0.4:
                parcelas = self.rng.choice([2, 3])
            entregue, troco = total, ZERO
            if forma.gera_troco and self.rng.random() < 0.6:
                nota = next((n for n in (2, 5, 10, 20, 50, 100, 200) if n >= total), None)
                if nota:
                    entregue = Decimal(nota)
                    troco = entregue - total
            pct = self._taxa(forma, parcelas) if forma.tipo in ("debito", "credito") else ZERO
            taxa_valor = _centavos(total * pct / 100)

            cancelada = self.rng.random() < 0.004
            venda = Venda(
                caixa_sessao=sessao,
                operador=operador,
                cliente=self._cliente_do_dia(dia),
                status=Venda.Status.CANCELADA if cancelada else Venda.Status.FINALIZADA,
                subtotal=subtotal,
                desconto=desconto,
                total=total,
                troco=troco,
                desconto_autorizado_por=autorizou,
                finalizada_em=momento,
                criado_por=operador,
                criado_em=momento,
                atualizado_em=momento,
            )
            if cancelada:
                venda.cancelada_em = momento + timedelta(minutes=2)
                venda.cancelada_por = self.admin
                venda.motivo_cancelamento = self.rng.choice(MOTIVOS_CANCELAMENTO)
            vendas.append(venda)
            itens_por_venda.append(linhas)
            pagamentos_por_venda.append((forma, entregue, troco, parcelas, pct, taxa_valor))

        Venda.objects.bulk_create(vendas)
        itens, pagamentos = [], []
        dinheiro_vendido = ZERO
        por_forma: dict[int, Decimal] = {}
        for venda, linhas, pagamento in zip(
            vendas, itens_por_venda, pagamentos_por_venda, strict=True
        ):
            for produto, qtd, total_item in linhas:
                movimento = self._movimento(
                    produto.pk,
                    Tipo.SAIDA_VENDA,
                    -qtd,
                    venda.finalizada_em,
                    venda=venda,
                    motivo=f"Venda nº {venda.pk}",
                    criado_por=venda.operador,
                )
                itens.append(
                    ItemVenda(
                        venda=venda,
                        produto=produto,
                        descricao=produto.nome,
                        unidade=produto.unidade,
                        quantidade=qtd,
                        preco_unitario=produto.preco_venda,
                        custo_unitario=movimento.custo_unitario,
                        total=total_item,
                    )
                )
                if venda.status == Venda.Status.CANCELADA:
                    self._movimento(
                        produto.pk,
                        Tipo.ESTORNO_VENDA,
                        qtd,
                        venda.cancelada_em,
                        venda=venda,
                        motivo=f"Cancelamento da venda nº {venda.pk}",
                        criado_por=self.admin,
                    )
            forma, entregue, troco, parcelas, pct, taxa_valor = pagamento
            pagamentos.append(
                Pagamento(
                    venda=venda,
                    forma=forma,
                    valor=entregue,
                    troco=troco,
                    parcelas=parcelas,
                    taxa_percentual=pct,
                    taxa_valor=taxa_valor,
                    valor_liquido=entregue - troco - taxa_valor,
                    previsao_recebimento=dia,
                )
            )
            if venda.status == Venda.Status.FINALIZADA:
                aplicado = entregue - troco
                por_forma[forma.pk] = por_forma.get(forma.pk, ZERO) + aplicado
                if forma.entra_no_caixa_fisico:
                    dinheiro_vendido += aplicado
        ItemVenda.objects.bulk_create(itens)
        Pagamento.objects.bulk_create(pagamentos)
        self.n_vendas += len(vendas)

        if dia < self.hoje:
            self._fechar(sessao, dia, abertura, por_forma)

    def _fechar(self, sessao, dia, abertura, por_forma):
        fechado_em = _aware(dia, 22, self.rng.randint(5, 25))
        total_esperado = total_informado = ZERO
        conferencias = []
        for forma, _peso in self.formas:
            esperado = por_forma.get(forma.pk, ZERO)
            informado = esperado
            if forma.entra_no_caixa_fisico:
                esperado += abertura
                informado = esperado
                if self.rng.random() < 0.12:  # quebra ou sobra de troco
                    informado += _centavos(
                        Decimal(str(self.rng.choice([-1, 1]) * self.rng.uniform(0.5, 9)))
                    )
            conferencias.append(
                ConferenciaForma(
                    sessao=sessao,
                    forma=forma,
                    esperado=esperado,
                    informado=informado,
                    diferenca=informado - esperado,
                )
            )
            total_esperado += esperado
            total_informado += informado
        ConferenciaForma.objects.bulk_create(conferencias)
        diferenca = total_informado - total_esperado
        CaixaSessao.objects.filter(pk=sessao.pk).update(
            status=CaixaSessao.Status.FECHADO,
            fechado_em=fechado_em,
            fechado_por=sessao.operador,
            total_esperado=total_esperado,
            total_informado=total_informado,
            diferenca=diferenca,
            observacao="Troco errado no movimento" if abs(diferenca) > 5 else "",
            atualizado_em=fechado_em,
        )

    # ---------------------------------------------------------------- despesas

    def _despesas(self):
        mes = self.inicio.replace(day=1)
        origens = {}
        while mes <= self.hoje.replace(day=1):
            for categoria, descricao, valor, dia_venc, variacao in DESPESAS_FIXAS:
                vencimento = mes.replace(day=dia_venc)
                if vencimento < self.inicio:
                    continue
                fator = Decimal(str(1 + self.rng.uniform(-variacao, variacao)))
                despesa = Despesa(
                    descricao=descricao,
                    categoria=self.cat_despesa[categoria],
                    valor=_centavos(Decimal(valor) * fator),
                    vencimento=vencimento,
                    criado_por=self.admin,
                    criado_em=_aware(vencimento - timedelta(days=5), 9),
                    atualizado_em=_aware(vencimento - timedelta(days=5), 9),
                )
                if descricao in origens:
                    despesa.recorrencia_origem = origens[descricao]
                else:
                    despesa.recorrencia = Despesa.Recorrencia.MENSAL
                if vencimento <= self.hoje - timedelta(days=1) or (
                    vencimento <= self.hoje and self.rng.random() < 0.5
                ):
                    despesa.pago_em = vencimento
                    despesa.pago_por = self.admin
                    despesa.origem = Despesa.Origem.CONTA
                despesa.save()
                origens.setdefault(descricao, despesa)
            # Variáveis: embalagens todo mês, manutenção de vez em quando.
            extras = [("Embalagens", "Sacolas e embalagens", self.rng.uniform(80, 160))]
            if self.rng.random() < 0.35:
                extras.append(("Manutenção", "Conserto do freezer", self.rng.uniform(90, 380)))
            for categoria, descricao, valor in extras:
                vencimento = mes.replace(day=self.rng.randint(3, 25))
                if not (self.inicio <= vencimento < self.hoje):
                    continue
                Despesa.objects.create(
                    descricao=descricao,
                    categoria=self.cat_despesa[categoria],
                    valor=_centavos(Decimal(str(valor))),
                    vencimento=vencimento,
                    pago_em=vencimento,
                    pago_por=self.admin,
                    origem=Despesa.Origem.CONTA,
                    criado_por=self.admin,
                    criado_em=_aware(vencimento, 10),
                    atualizado_em=_aware(vencimento, 10),
                )
            mes = somar_meses(mes, 1)

    # ---------------------------------------------------------------- tudo

    def executar(self) -> str:
        self.saida.write(f"Gerando dados de {self.inicio:%d/%m/%Y} a {self.hoje:%d/%m/%Y}...")
        self._usuarios()
        self.cat_despesa = {c.nome: c for c in CategoriaDespesa.objects.all()}
        faltando = {"Fornecedores", "Embalagens", "Manutenção"} | {d[0] for d in DESPESAS_FIXAS}
        faltando -= set(self.cat_despesa)
        if faltando:
            raise CommandError(f"Faltam categorias de despesa: {', '.join(sorted(faltando))}.")
        self._produtos()
        self._clientes()
        self._formas_e_taxas()

        modelos = (Venda, MovimentoEstoque, CaixaSessao, Entrada, Despesa)
        total_dias = (self.hoje - self.inicio).days + 1
        with datas_manuais(*modelos):
            self._comprar(self.inicio - timedelta(days=1), inicial=True)
            for indice in range(total_dias):
                dia = self.inicio + timedelta(days=indice)
                if indice and dia.weekday() in (0, 3):  # pedidos na segunda e na quinta
                    self._comprar(dia)
                self._dia_de_vendas(dia, indice, total_dias)
                if self.rng.random() < 0.18:
                    self._perda(dia)
                if len(self.movimentos) > 5000:
                    MovimentoEstoque.objects.bulk_create(self.movimentos)
                    self.movimentos = []
            MovimentoEstoque.objects.bulk_create(self.movimentos)
            self._despesas()

        for produto in self.produtos:
            produto.estoque_atual = self.saldo.get(produto.pk, ZERO)
            produto.custo_medio = self.custo.get(produto.pk, ZERO)
        Produto.objects.bulk_update(self.produtos, ["estoque_atual", "custo_medio"])
        return (
            f"Pronto: {len(self.produtos)} produtos, {len(self.clientes)} clientes, "
            f"{self.n_vendas} vendas em {total_dias} dias."
        )
