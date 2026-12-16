"""Importação de produtos por CSV: lê, valida cada linha (prévia) e grava tudo de uma vez.

Aceita o CSV do jeito que o Excel em português salva (separador ";", Windows-1252) e
também UTF-8 com ",". Preço pode vir como "4,50", "4.50" ou "R$ 4,50".

Regras:
  - produto com código de barras já cadastrado: atualiza (ou ignora, se o usuário preferir);
  - produto sem código: casa pelo nome com um produto também sem código, para não duplicar
    quando a mesma planilha é importada duas vezes;
  - na atualização, célula vazia mantém o valor atual;
  - categoria que não existe é criada;
  - linhas com erro são puladas e listadas na prévia com o motivo.
"""

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.texto import limpar_espacos, normalizar_busca

from .codigos import normalizar_codigo, validar_codigo_barras
from .models import Categoria, Produto

BOM = "\N{ZERO WIDTH NO-BREAK SPACE}"  # marca do UTF-8 que o Excel põe no começo
NBSP = "\N{NO-BREAK SPACE}"

TAMANHO_MAXIMO_ARQUIVO = 2 * 1024 * 1024
LINHAS_MAXIMAS = 5000

COLUNAS = [
    "codigo_barras",
    "nome",
    "categoria",
    "unidade",
    "preco_venda",
    "estoque_minimo",
    "favorito_pdv",
    "controla_validade",
]
OBRIGATORIAS = ("nome", "preco_venda")

APELIDOS = {
    "codigo_barras": {"codigo_barras", "codigo_de_barras", "cod_barras", "codigo", "ean", "gtin"},
    "nome": {"nome", "descricao", "produto", "nome_do_produto"},
    "categoria": {"categoria", "grupo", "secao"},
    "unidade": {"unidade", "un", "und", "unid"},
    "preco_venda": {"preco_venda", "preco_de_venda", "preco", "valor", "valor_venda", "venda"},
    "estoque_minimo": {"estoque_minimo", "minimo", "est_minimo"},
    "favorito_pdv": {"favorito_pdv", "favorito"},
    "controla_validade": {"controla_validade", "controlar_validade", "validade"},
}

UNIDADES = {
    "un": Produto.Unidade.UN,
    "und": Produto.Unidade.UN,
    "unid": Produto.Unidade.UN,
    "unidade": Produto.Unidade.UN,
    "cx": Produto.Unidade.CX,
    "caixa": Produto.Unidade.CX,
    "pct": Produto.Unidade.PCT,
    "pc": Produto.Unidade.PCT,
    "pacote": Produto.Unidade.PCT,
    "fd": Produto.Unidade.FD,
    "fardo": Produto.Unidade.FD,
}
VERDADEIRO = {"sim", "s", "1", "x", "true", "verdadeiro", "yes", "y"}
FALSO = {"nao", "n", "0", "false", "falso", "no"}

MODELO_LINHAS = [
    ["grupo" if coluna == "categoria" else coluna for coluna in COLUNAS],
    ["7891234567895", "Água mineral 500 ml", "Bebidas", "UN", "2,50", "12", "não", "não"],
    ["", "Pão francês", "Padaria", "UN", "0,80", "0", "sim", "não"],
]


class ErroArquivo(Exception):
    """O arquivo inteiro não pode ser lido (formato, tamanho ou colunas)."""


class Acao:
    NOVO = "novo"
    ATUALIZAR = "atualizar"
    IGNORAR = "ignorar"
    ERRO = "erro"


@dataclass
class LinhaImportacao:
    numero: int
    nome: str
    dados: dict = field(default_factory=dict)
    erros: list[str] = field(default_factory=list)
    acao: str = Acao.NOVO
    produto_id: int | None = None


@dataclass
class PreviaImportacao:
    linhas: list[LinhaImportacao]
    colunas: list[str]

    def _contar(self, acao: str) -> int:
        return sum(1 for linha in self.linhas if linha.acao == acao)

    @property
    def novos(self) -> int:
        return self._contar(Acao.NOVO)

    @property
    def atualizados(self) -> int:
        return self._contar(Acao.ATUALIZAR)

    @property
    def ignorados(self) -> int:
        return self._contar(Acao.IGNORAR)

    @property
    def com_erro(self) -> int:
        return self._contar(Acao.ERRO)

    @property
    def importaveis(self) -> int:
        return self.novos + self.atualizados


@dataclass
class ResultadoImportacao:
    criados: int = 0
    atualizados: int = 0
    categorias_criadas: int = 0


# ---------------------------------------------------------------- leitura


def decodificar(conteudo: bytes) -> str:
    """UTF-8 (com ou sem BOM) ou, se não for, Windows-1252 (o padrão do Excel no Brasil)."""
    if len(conteudo) > TAMANHO_MAXIMO_ARQUIVO:
        raise ErroArquivo("O arquivo passa de 2 MB. Divida a planilha em partes menores.")
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return conteudo.decode("cp1252", errors="replace")


def _separador(primeira_linha: str) -> str:
    return max((";", ",", "\t"), key=primeira_linha.count)


def _chave_cabecalho(texto: str) -> str:
    return normalizar_busca(texto).replace(" ", "_").replace("-", "_").replace(".", "")


def mapear_cabecalho(cabecalho: list[str]) -> dict[int, str]:
    mapa: dict[int, str] = {}
    for indice, titulo in enumerate(cabecalho):
        chave = _chave_cabecalho(titulo)
        for coluna, apelidos in APELIDOS.items():
            if chave in apelidos and coluna not in mapa.values():
                mapa[indice] = coluna
                break
    faltando = [c for c in OBRIGATORIAS if c not in mapa.values()]
    if faltando:
        nomes = " e ".join(f'"{c}"' for c in faltando)
        raise ErroArquivo(
            f"A planilha precisa das colunas {nomes}. Baixe o modelo para ver o formato."
        )
    return mapa


def ler_planilha(texto: str) -> tuple[dict[int, str], list[tuple[int, list[str]]]]:
    texto = texto.lstrip(BOM)
    if not texto.strip():
        raise ErroArquivo("O arquivo está vazio.")
    primeira = texto.splitlines()[0]
    leitor = csv.reader(io.StringIO(texto), delimiter=_separador(primeira))
    try:
        linhas = list(leitor)
    except csv.Error as erro:
        raise ErroArquivo(f"Não foi possível ler o CSV: {erro}") from erro
    mapa = mapear_cabecalho(linhas[0])
    corpo = [
        (numero, valores)
        for numero, valores in enumerate(linhas[1:], start=2)
        if any(v.strip() for v in valores)
    ]
    if not corpo:
        raise ErroArquivo("A planilha não tem nenhum produto (só o cabeçalho).")
    if len(corpo) > LINHAS_MAXIMAS:
        raise ErroArquivo(f"A planilha tem mais de {LINHAS_MAXIMAS} produtos. Divida em partes.")
    return mapa, corpo


# ---------------------------------------------------------------- conversões


def converter_decimal(texto: str, casas: int) -> Decimal:
    """'R$ 1.234,50' / '1234.50' / '4,5' -> Decimal. Erro se tiver mais casas que o permitido."""
    limpo = texto.replace("R$", "").replace(" ", "").replace(NBSP, "")
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    try:
        valor = Decimal(limpo)
    except InvalidOperation as erro:
        raise ValueError(f'"{texto}" não é um número') from erro
    if not valor.is_finite():
        raise ValueError(f'"{texto}" não é um número')
    if valor < 0:
        raise ValueError("não pode ser negativo")
    if -valor.as_tuple().exponent > casas:
        raise ValueError(f"tem mais de {casas} casas decimais")
    if valor >= Decimal(10) ** (12 - casas):  # limite dos campos (max_digits=12)
        raise ValueError("valor grande demais")
    return valor


def converter_booleano(texto: str) -> bool:
    chave = normalizar_busca(texto)
    if chave in VERDADEIRO:
        return True
    if chave in FALSO:
        return False
    raise ValueError(f'"{texto}" deveria ser sim ou não')


# ---------------------------------------------------------------- prévia


def analisar(texto: str, *, atualizar_existentes: bool = True) -> PreviaImportacao:
    """Valida a planilha inteira sem gravar nada."""
    mapa, corpo = ler_planilha(texto)
    linhas = [_ler_linha(numero, valores, mapa) for numero, valores in corpo]

    codigos = {lin.dados["codigo_barras"] for lin in linhas if lin.dados.get("codigo_barras")}
    por_codigo = dict(
        Produto.objects.filter(codigo_barras__in=codigos).values_list("codigo_barras", "pk")
    )
    nomes_sem_codigo = {
        normalizar_busca(lin.dados["nome"])
        for lin in linhas
        if lin.dados.get("nome") and not lin.dados.get("codigo_barras")
    }
    por_nome = dict(
        Produto.objects.sem_codigo()
        .filter(nome_busca__in=nomes_sem_codigo)
        .values_list("nome_busca", "pk")
    )

    vistos: dict[str, int] = {}
    for linha in linhas:
        if linha.erros:
            linha.acao = Acao.ERRO
            continue
        codigo = linha.dados.get("codigo_barras")
        chave = codigo or f"nome:{normalizar_busca(linha.dados['nome'])}"
        if chave in vistos:
            linha.erros.append(f"Produto repetido: já aparece na linha {vistos[chave]}.")
            linha.acao = Acao.ERRO
            continue
        vistos[chave] = linha.numero
        existente = por_codigo.get(codigo) if codigo else por_nome.get(chave[5:])
        if existente is None:
            linha.acao = Acao.NOVO
        else:
            linha.produto_id = existente
            linha.acao = Acao.ATUALIZAR if atualizar_existentes else Acao.IGNORAR

    return PreviaImportacao(linhas=linhas, colunas=sorted(set(mapa.values()), key=COLUNAS.index))


def _ler_linha(numero: int, valores: list[str], mapa: dict[int, str]) -> LinhaImportacao:
    celulas = {coluna: limpar_espacos(valores[i]) for i, coluna in mapa.items() if i < len(valores)}
    linha = LinhaImportacao(numero=numero, nome=celulas.get("nome", ""))
    dados, erros = linha.dados, linha.erros

    nome = celulas.get("nome", "")
    if not nome:
        erros.append("Falta o nome.")
    elif len(nome) > 120:
        erros.append("Nome com mais de 120 letras.")
    else:
        dados["nome"] = nome

    preco = celulas.get("preco_venda", "")
    if not preco:
        erros.append("Falta o preço de venda.")
    else:
        try:
            dados["preco_venda"] = converter_decimal(preco, 2)
        except ValueError as erro:
            erros.append(f"Preço de venda: {erro}.")

    if codigo := celulas.get("codigo_barras", ""):
        try:
            validar_codigo_barras(codigo)
            dados["codigo_barras"] = normalizar_codigo(codigo)
        except ValidationError as erro:
            erros.append(f"Código {codigo}: {erro.messages[0]}")

    if unidade := celulas.get("unidade", ""):
        if normalizar_busca(unidade) in UNIDADES:
            dados["unidade"] = UNIDADES[normalizar_busca(unidade)]
        else:
            erros.append(f'Unidade "{unidade}" não existe (use UN, CX, PCT ou FD).')

    if minimo := celulas.get("estoque_minimo", ""):
        try:
            dados["estoque_minimo"] = converter_decimal(minimo, 3)
        except ValueError as erro:
            erros.append(f"Estoque mínimo: {erro}.")

    for coluna, rotulo in (("favorito_pdv", "Favorito"), ("controla_validade", "Validade")):
        if celula := celulas.get(coluna, ""):
            try:
                dados[coluna] = converter_booleano(celula)
            except ValueError as erro:
                erros.append(f"{rotulo}: {erro}.")

    if categoria := celulas.get("categoria", ""):
        if len(categoria) > 60:
            erros.append("Grupo com mais de 60 letras.")
        else:
            dados["categoria"] = categoria

    return linha


# ---------------------------------------------------------------- gravação


@transaction.atomic
def importar(previa: PreviaImportacao, usuario) -> ResultadoImportacao:
    resultado = ResultadoImportacao()
    categorias = {normalizar_busca(c.nome): c for c in Categoria.objects.all()}

    for linha in previa.linhas:
        if linha.acao not in (Acao.NOVO, Acao.ATUALIZAR):
            continue
        dados = dict(linha.dados)
        if nome_categoria := dados.pop("categoria", None):
            chave = normalizar_busca(nome_categoria)
            if chave not in categorias:
                categorias[chave] = Categoria.objects.create(
                    nome=nome_categoria, criado_por=usuario
                )
                resultado.categorias_criadas += 1
            dados["categoria"] = categorias[chave]

        if linha.acao == Acao.ATUALIZAR:
            produto = Produto.objects.select_for_update().get(pk=linha.produto_id)
            for campo, valor in dados.items():
                setattr(produto, campo, valor)
            produto.save()
            resultado.atualizados += 1
        else:
            Produto(**dados, criado_por=usuario).save()
            resultado.criados += 1
    return resultado


def gerar_modelo_csv() -> str:
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerows(MODELO_LINHAS)
    return saida.getvalue()
