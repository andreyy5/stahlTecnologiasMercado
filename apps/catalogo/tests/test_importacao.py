from decimal import Decimal

import pytest

from apps.catalogo.importacao import (
    BOM,
    Acao,
    ErroArquivo,
    analisar,
    converter_decimal,
    decodificar,
    gerar_modelo_csv,
    importar,
)
from apps.catalogo.models import Categoria, Produto

from .factories import CategoriaFactory, ProdutoFactory, ean13

pytestmark = pytest.mark.django_db

CABECALHO = "codigo_barras;nome;categoria;unidade;preco_venda;estoque_minimo;favorito_pdv\n"


def planilha(*linhas: str, cabecalho: str = CABECALHO) -> str:
    return cabecalho + "\n".join(linhas) + "\n"


class TestConversoes:
    @pytest.mark.parametrize(
        ("texto", "esperado"),
        [("4,50", "4.50"), ("4.50", "4.50"), ("R$ 1.234,50", "1234.50"), ("3", "3")],
    )
    def test_decimal(self, texto, esperado):
        assert converter_decimal(texto, 2) == Decimal(esperado)

    @pytest.mark.parametrize("texto", ["abc", "-1", "1,234", "NaN", "99999999999"])
    def test_decimal_invalido(self, texto):
        with pytest.raises(ValueError):
            converter_decimal(texto, 2)

    def test_decodifica_windows_1252(self):
        assert decodificar("Pão;1,00".encode("cp1252")) == "Pão;1,00"

    def test_decodifica_utf8_com_bom(self):
        assert decodificar((BOM + "nome").encode()) == "nome"


class TestLeitura:
    def test_separador_virgula_e_apelidos(self):
        previa = analisar("Descrição,Preço\nBala,0.25\n")
        assert previa.novos == 1
        assert previa.linhas[0].dados == {"nome": "Bala", "preco_venda": Decimal("0.25")}

    def test_sem_colunas_obrigatorias(self):
        with pytest.raises(ErroArquivo, match="preco_venda"):
            analisar("nome;categoria\nBala;Doces\n")

    def test_so_cabecalho(self):
        with pytest.raises(ErroArquivo, match="nenhum produto"):
            analisar(CABECALHO)

    def test_ignora_linhas_em_branco(self):
        previa = analisar(planilha(";Bala;;;0,25;;", ";;;;;;", ";Chiclete;;;0,50;;"))
        assert [linha.numero for linha in previa.linhas] == [2, 4]


class TestValidacao:
    def test_erros_por_linha(self):
        previa = analisar(
            planilha(
                "123;Sem preço válido;;;abc;;",
                ";;;;1,00;;",
                f"{ean13(1)};Unidade errada;;KG;1,00;;",
                ";Favorito estranho;;;1,00;;talvez",
            )
        )
        assert previa.com_erro == 4
        erros = [linha.erros for linha in previa.linhas]
        assert any("Preço de venda" in e for e in erros[0])
        assert any("Código 123" in e for e in erros[0])
        assert erros[1] == ["Falta o nome."]
        assert "Unidade" in erros[2][0]
        assert "Favorito" in erros[3][0]

    def test_codigo_repetido_na_planilha(self):
        previa = analisar(planilha(f"{ean13(1)};A;;;1,00;;", f"{ean13(1)};B;;;2,00;;"))
        assert [linha.acao for linha in previa.linhas] == [Acao.NOVO, Acao.ERRO]
        assert "linha 2" in previa.linhas[1].erros[0]

    def test_existente_atualiza_ou_ignora(self):
        produto = ProdutoFactory(codigo_barras=ean13(7))
        texto = planilha(f"{ean13(7)};Novo nome;;;9,90;;")
        assert analisar(texto).linhas[0].acao == Acao.ATUALIZAR
        assert analisar(texto).linhas[0].produto_id == produto.pk
        assert analisar(texto, atualizar_existentes=False).linhas[0].acao == Acao.IGNORAR

    def test_sem_codigo_casa_pelo_nome(self):
        produto = ProdutoFactory(nome="Pão Francês", codigo_barras=None)
        previa = analisar(planilha(";pao frances;;;0,90;;"))
        assert previa.linhas[0].acao == Acao.ATUALIZAR
        assert previa.linhas[0].produto_id == produto.pk


class TestImportar:
    def test_cria_produtos_e_categorias(self, admin):
        CategoriaFactory(nome="Bebidas")
        texto = planilha(
            f"{ean13(1)};Água 500 ml;bebidas;UN;2,50;12;sim",
            ";Pão francês;Padaria;un;0,80;;não",
        )
        resultado = importar(analisar(texto), admin)
        assert (resultado.criados, resultado.atualizados, resultado.categorias_criadas) == (2, 0, 1)

        agua = Produto.objects.get(codigo_barras=ean13(1))
        assert agua.categoria.nome == "Bebidas"  # casou sem ligar para maiúsculas
        assert (agua.preco_venda, agua.estoque_minimo, agua.favorito_pdv) == (
            Decimal("2.50"),
            Decimal("12"),
            True,
        )
        assert agua.criado_por == admin
        pao = Produto.objects.get(nome="Pão francês")
        assert pao.codigo_barras is None
        assert pao.codigo_interno is not None
        assert Categoria.objects.get(nome="Padaria").criado_por == admin

    def test_atualiza_sem_apagar_o_que_veio_vazio(self, admin):
        categoria = CategoriaFactory(nome="Doces")
        produto = ProdutoFactory(
            codigo_barras=ean13(3), categoria=categoria, estoque_minimo=Decimal("4")
        )
        texto = planilha(f"{ean13(3)};Bombom;;;1,25;;")
        resultado = importar(analisar(texto), admin)
        produto.refresh_from_db()
        assert resultado.atualizados == 1
        assert (produto.nome, produto.preco_venda) == ("Bombom", Decimal("1.25"))
        assert (produto.categoria, produto.estoque_minimo) == (categoria, Decimal("4"))

    def test_linhas_com_erro_ficam_de_fora(self, admin):
        texto = planilha(";Certo;;;1,00;;", ";Errado;;;xx;;")
        resultado = importar(analisar(texto), admin)
        assert resultado.criados == 1
        assert list(Produto.objects.values_list("nome", flat=True)) == ["Certo"]

    def test_modelo_csv_importa_sem_erros(self, admin):
        previa = analisar(gerar_modelo_csv())
        assert (previa.novos, previa.com_erro) == (2, 0)
