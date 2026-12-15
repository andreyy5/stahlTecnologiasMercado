import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from apps.catalogo.models import Categoria, Produto
from apps.catalogo.views.importacao import CHAVE_SESSAO

from .factories import CategoriaFactory, ProdutoFactory, ean13

pytestmark = pytest.mark.django_db

HTMX = {"HTTP_HX_REQUEST": "true"}


# ---------------------------------------------------------------- permissões


@pytest.mark.parametrize(
    "nome_url",
    ["catalogo:produto_novo", "catalogo:categoria_lista", "catalogo:produto_importar"],
)
def test_operador_nao_entra_nas_telas_de_admin(cliente_operador, nome_url):
    assert cliente_operador.get(reverse(nome_url)).status_code == 403


def test_anonimo_vai_para_o_login(client):
    resposta = client.get(reverse("catalogo:produto_lista"))
    assert resposta.status_code == 302
    assert reverse("core:login") in resposta["Location"]


def test_operador_consulta_lista_e_ficha_sem_custo(cliente_operador):
    produto = ProdutoFactory(nome="Café 500 g")
    lista = cliente_operador.get(reverse("catalogo:produto_lista"))
    ficha = cliente_operador.get(reverse("catalogo:produto_detalhe", args=[produto.pk]))
    assert lista.status_code == ficha.status_code == 200
    assert "Café 500 g" in lista.content.decode()
    for resposta in (lista, ficha):
        html = resposta.content.decode()
        assert "Margem" not in html
        assert "Custo médio" not in html
    assert "Editar" not in ficha.content.decode()


def test_operador_nao_altera_produto(cliente_operador):
    produto = ProdutoFactory()
    url = reverse("catalogo:produto_favorito", args=[produto.pk])
    assert cliente_operador.post(url, {"favorito": "1"}).status_code == 403


# ---------------------------------------------------------------- lista


class TestLista:
    def test_admin_ve_margem_e_acoes(self, cliente_admin):
        ProdutoFactory()
        html = cliente_admin.get(reverse("catalogo:produto_lista")).content.decode()
        assert "Margem" in html
        assert "Novo produto" in html

    def test_busca_por_nome(self, cliente_admin):
        ProdutoFactory(nome="Água Mineral 500 ml")
        ProdutoFactory(nome="Refrigerante")
        resposta = cliente_admin.get(reverse("catalogo:produto_lista"), {"q": "agua"})
        assert [p.nome for p in resposta.context["produtos"]] == ["Água Mineral 500 ml"]

    @pytest.mark.parametrize(
        ("filtro", "esperados"),
        [
            ("", {"Ativo"}),
            ("inativos", {"Inativo"}),
            ("sem_codigo", {"Sem código"}),
            ("favoritos", {"Favorito"}),
        ],
    )
    def test_filtros(self, cliente_admin, filtro, esperados):
        ProdutoFactory(nome="Inativo", ativo=False)
        ProdutoFactory(nome="Sem código", codigo_barras=None)
        ProdutoFactory(nome="Favorito", favorito_pdv=True)
        ProdutoFactory(nome="Ativo")
        resposta = cliente_admin.get(reverse("catalogo:produto_lista"), {"filtro": filtro})
        nomes = {p.nome for p in resposta.context["produtos"]}
        if filtro:
            assert nomes == esperados
        else:
            assert nomes == {"Ativo", "Sem código", "Favorito"}

    def test_filtro_por_categoria(self, cliente_admin):
        bebidas = CategoriaFactory(nome="Bebidas")
        ProdutoFactory(nome="Suco", categoria=bebidas)
        ProdutoFactory(nome="Sabão")
        ProdutoFactory(nome="Avulso", categoria=None)
        url = reverse("catalogo:produto_lista")
        por_categoria = cliente_admin.get(url, {"categoria": bebidas.pk}).context["produtos"]
        sem_categoria = cliente_admin.get(url, {"categoria": "sem"}).context["produtos"]
        assert [p.nome for p in por_categoria] == ["Suco"]
        assert [p.nome for p in sem_categoria] == ["Avulso"]

    def test_htmx_devolve_so_os_resultados(self, cliente_admin):
        ProdutoFactory()
        resposta = cliente_admin.get(reverse("catalogo:produto_lista"), **HTMX)
        html = resposta.content.decode()
        assert html.lstrip().startswith('<div id="resultados"')
        assert "<html" not in html

    def test_bipar_codigo_cadastrado_abre_o_produto(self, cliente_admin):
        produto = ProdutoFactory(codigo_barras=ean13(42))
        url = reverse("catalogo:produto_lista")
        resposta = cliente_admin.get(url, {"q": ean13(42), "leitura": "1"}, **HTMX)
        assert resposta["HX-Redirect"] == reverse("catalogo:produto_detalhe", args=[produto.pk])

    def test_bipar_codigo_novo_oferece_cadastro(self, cliente_admin):
        resposta = cliente_admin.get(
            reverse("catalogo:produto_lista"), {"q": ean13(43), "leitura": "1"}
        )
        html = resposta.content.decode()
        assert "Cadastrar com este código" in html
        assert f"?codigo={ean13(43)}" in html


# ---------------------------------------------------------------- cadastro


def _dados(**extras):
    dados = {
        "codigo_barras": "",
        "nome": "Bombom",
        "categoria": "",
        "unidade": "UN",
        "preco_venda": "1.50",
        "estoque_minimo": "10",
    }
    dados.update(extras)
    return dados


class TestCadastro:
    def test_codigo_da_url_pre_preenche(self, cliente_admin):
        resposta = cliente_admin.get(reverse("catalogo:produto_novo"), {"codigo": ean13(8)})
        form = resposta.context["form"]
        assert form.initial["codigo_barras"] == ean13(8)
        assert form.fields["nome"].widget.attrs.get("autofocus")

    def test_sem_codigo_foca_o_codigo(self, cliente_admin):
        form = cliente_admin.get(reverse("catalogo:produto_novo")).context["form"]
        assert form.fields["codigo_barras"].widget.attrs.get("autofocus")

    def test_cria_e_vai_para_a_ficha(self, cliente_admin, admin):
        resposta = cliente_admin.post(
            reverse("catalogo:produto_novo"), _dados(codigo_barras=ean13(9))
        )
        produto = Produto.objects.get()
        assert resposta.status_code == 302
        assert resposta["Location"] == reverse("catalogo:produto_detalhe", args=[produto.pk])
        assert (produto.codigo_barras, produto.criado_por, produto.ativo) == (ean13(9), admin, True)
        assert produto.preco_venda == Decimal("1.50")
        assert produto.estoque_minimo == Decimal("10")

    def test_salvar_e_cadastrar_outro_mantem_a_categoria(self, cliente_admin):
        categoria = CategoriaFactory()
        resposta = cliente_admin.post(
            reverse("catalogo:produto_novo"),
            _dados(categoria=categoria.pk, salvar_e_novo="1"),
        )
        assert resposta["Location"] == (
            reverse("catalogo:produto_novo") + f"?categoria={categoria.pk}"
        )

    def test_estoque_minimo_aceita_virgula(self, cliente_admin):
        cliente_admin.post(reverse("catalogo:produto_novo"), _dados(estoque_minimo="2,5"))
        assert Produto.objects.get().estoque_minimo == Decimal("2.5")

    def test_codigo_duplicado(self, cliente_admin):
        ProdutoFactory(codigo_barras=ean13(11))
        resposta = cliente_admin.post(
            reverse("catalogo:produto_novo"), _dados(codigo_barras=ean13(11))
        )
        assert resposta.status_code == 200
        assert "Já existe um produto com esse código" in resposta.content.decode()

    def test_codigo_com_digito_errado(self, cliente_admin):
        errado = ean13(12)[:-1] + str((int(ean13(12)[-1]) + 1) % 10)
        url = reverse("catalogo:produto_novo")
        resposta = cliente_admin.post(url, _dados(codigo_barras=errado))
        assert "último dígito não confere" in resposta.content.decode()

    def test_imagem_vira_webp_pequena(self, cliente_admin):
        foto = io.BytesIO()
        Image.new("RGB", (2000, 1000), "white").save(foto, format="JPEG")
        arquivo = SimpleUploadedFile("foto.jpg", foto.getvalue(), content_type="image/jpeg")
        cliente_admin.post(reverse("catalogo:produto_novo"), {**_dados(), "imagem": arquivo})
        produto = Produto.objects.get()
        assert produto.imagem.name.endswith(".webp")
        with Image.open(produto.imagem) as imagem:
            assert max(imagem.size) == 600

    def test_imagem_invalida(self, cliente_admin):
        arquivo = SimpleUploadedFile("foto.jpg", b"isto nao e imagem", content_type="image/jpeg")
        resposta = cliente_admin.post(
            reverse("catalogo:produto_novo"), {**_dados(), "imagem": arquivo}
        )
        assert resposta.status_code == 200
        assert not Produto.objects.exists()

    def test_editar_nao_muda_estoque_nem_custo(self, cliente_admin):
        produto = ProdutoFactory()
        Produto.objects.filter(pk=produto.pk).update(
            estoque_atual=Decimal("7"), custo_medio=Decimal("1.2345")
        )
        cliente_admin.post(
            reverse("catalogo:produto_editar", args=[produto.pk]),
            _dados(
                codigo_barras=produto.codigo_barras,
                ativo="on",
                estoque_atual="999",
                custo_medio="0",
            ),
        )
        produto.refresh_from_db()
        assert produto.nome == "Bombom"
        assert (produto.estoque_atual, produto.custo_medio) == (Decimal("7"), Decimal("1.2345"))

    def test_categoria_inativa_nao_aparece_no_cadastro(self, cliente_admin):
        CategoriaFactory(nome="Antiga", ativa=False)
        form = cliente_admin.get(reverse("catalogo:produto_novo")).context["form"]
        assert not form.fields["categoria"].queryset.filter(nome="Antiga").exists()


class TestVerificarCodigo:
    def _get(self, cliente, **params):
        return cliente.get(reverse("catalogo:produto_verificar_codigo"), params, **HTMX)

    def test_codigo_livre_avisa_para_focar_o_nome(self, cliente_admin):
        resposta = self._get(cliente_admin, codigo_barras=ean13(20), produto="")
        assert resposta["HX-Trigger"] == "codigo-livre"

    def test_codigo_existente_no_cadastro_novo_abre_o_produto(self, cliente_admin):
        produto = ProdutoFactory(codigo_barras=ean13(21))
        resposta = self._get(cliente_admin, codigo_barras=ean13(21), produto="")
        assert resposta["HX-Redirect"] == reverse("catalogo:produto_editar", args=[produto.pk])

    def test_codigo_de_outro_produto_na_edicao_so_avisa(self, cliente_admin):
        dono = ProdutoFactory(nome="Dono do código", codigo_barras=ean13(22))
        outro = ProdutoFactory()
        resposta = self._get(cliente_admin, codigo_barras=ean13(22), produto=str(outro.pk))
        assert "HX-Redirect" not in resposta
        assert dono.nome in resposta.content.decode()

    def test_proprio_codigo_na_edicao(self, cliente_admin):
        produto = ProdutoFactory(codigo_barras=ean13(23))
        resposta = self._get(cliente_admin, codigo_barras=ean13(23), produto=str(produto.pk))
        assert resposta["HX-Trigger"] == "codigo-livre"

    def test_codigo_invalido(self, cliente_admin):
        resposta = self._get(cliente_admin, codigo_barras="12345", produto="")
        assert "de 8 a 14 números" in resposta.content.decode()


# ---------------------------------------------------------------- ações


class TestAcoes:
    def test_inativar_e_reativar(self, cliente_admin):
        produto = ProdutoFactory()
        url = reverse("catalogo:produto_ativo", args=[produto.pk])
        cliente_admin.post(url, {"ativo": "0"})
        produto.refresh_from_db()
        assert produto.ativo is False
        cliente_admin.post(url, {"ativo": "1"})
        produto.refresh_from_db()
        assert produto.ativo is True

    def test_ativo_exige_valor(self, cliente_admin):
        produto = ProdutoFactory()
        url = reverse("catalogo:produto_ativo", args=[produto.pk])
        assert cliente_admin.post(url).status_code == 400

    def test_favorito_por_htmx_devolve_a_estrela(self, cliente_admin):
        produto = ProdutoFactory()
        url = reverse("catalogo:produto_favorito", args=[produto.pk])
        resposta = cliente_admin.post(url, {"favorito": "1"}, **HTMX)
        produto.refresh_from_db()
        assert produto.favorito_pdv is True
        assert 'aria-pressed="true"' in resposta.content.decode()


# ---------------------------------------------------------------- categorias


class TestCategorias:
    def test_lista_conta_produtos_ativos(self, cliente_admin):
        categoria = CategoriaFactory()
        ProdutoFactory.create_batch(2, categoria=categoria)
        ProdutoFactory(categoria=categoria, ativo=False)
        resposta = cliente_admin.get(reverse("catalogo:categoria_lista"))
        assert resposta.context["categorias"][0].total_produtos == 2

    def test_formulario_no_modal(self, cliente_admin):
        resposta = cliente_admin.get(reverse("catalogo:categoria_nova"), **HTMX)
        html = resposta.content.decode()
        assert html.lstrip().startswith("<form")
        assert "<html" not in html

    def test_criar_pelo_modal_recarrega_a_lista(self, cliente_admin, admin):
        resposta = cliente_admin.post(
            reverse("catalogo:categoria_nova"), {"nome": "Bebidas", "cor": "azul"}, **HTMX
        )
        assert resposta["HX-Redirect"] == reverse("catalogo:categoria_lista")
        categoria = Categoria.objects.get()
        assert (categoria.nome, categoria.criado_por) == ("Bebidas", admin)

    def test_nome_repetido_mostra_erro_no_modal(self, cliente_admin):
        CategoriaFactory(nome="Bebidas")
        resposta = cliente_admin.post(
            reverse("catalogo:categoria_nova"), {"nome": "bebidas", "cor": "azul"}, **HTMX
        )
        assert resposta.status_code == 200
        assert "Já existe uma categoria com esse nome" in resposta.content.decode()

    def test_inativar_pela_edicao(self, cliente_admin):
        categoria = CategoriaFactory()
        cliente_admin.post(
            reverse("catalogo:categoria_editar", args=[categoria.pk]),
            {"nome": categoria.nome, "cor": "verde"},
        )
        categoria.refresh_from_db()
        assert (categoria.cor, categoria.ativa) == ("verde", False)

    def test_mover(self, cliente_admin):
        CategoriaFactory(nome="A")
        b = CategoriaFactory(nome="B")
        cliente_admin.post(reverse("catalogo:categoria_mover", args=[b.pk]), {"direcao": "cima"})
        assert list(Categoria.objects.values_list("nome", flat=True)) == ["B", "A"]


# ---------------------------------------------------------------- busca


class TestBusca:
    def test_json_para_o_pdv_sem_custo(self, cliente_operador):
        produto = ProdutoFactory(nome="Pipoca", preco_venda=Decimal("3.00"))
        resposta = cliente_operador.get(
            reverse("catalogo:produto_buscar"), {"q": "pipoca"}, HTTP_ACCEPT="application/json"
        )
        dados = resposta.json()
        assert dados["produtos"][0]["id"] == produto.pk
        assert dados["produtos"][0]["preco_venda"] == "3.00"
        assert "custo_medio" not in dados["produtos"][0]

    def test_html_para_a_busca_global(self, cliente_operador):
        ProdutoFactory(nome="Pipoca")
        resposta = cliente_operador.get(reverse("catalogo:produto_buscar"), {"q": "pip"}, **HTMX)
        assert "Pipoca" in resposta.content.decode()
        assert "data-resultado" in resposta.content.decode()


# ---------------------------------------------------------------- importação


class TestImportacao:
    def _enviar(self, cliente, texto: str, atualizar: bool = True):
        arquivo = SimpleUploadedFile("produtos.csv", texto.encode("cp1252"), "text/csv")
        dados = {"arquivo": arquivo}
        if atualizar:
            dados["atualizar_existentes"] = "on"
        return cliente.post(reverse("catalogo:produto_importar"), dados)

    def test_fluxo_completo(self, cliente_admin):
        resposta = self._enviar(cliente_admin, "nome;preco_venda\nPão de queijo;1,50\nBala;xx\n")
        assert resposta["Location"] == reverse("catalogo:produto_importar_previa")

        previa = cliente_admin.get(reverse("catalogo:produto_importar_previa"))
        assert previa.context["previa"].novos == 1
        assert previa.context["previa"].com_erro == 1
        assert previa.context["linhas"][0].acao == "erro"  # erros primeiro
        assert "Importar 1 produto" in previa.content.decode()

        final = cliente_admin.post(reverse("catalogo:produto_importar_confirmar"))
        assert final["Location"] == reverse("catalogo:produto_lista")
        assert list(Produto.objects.values_list("nome", flat=True)) == ["Pão de queijo"]
        assert CHAVE_SESSAO not in cliente_admin.session

    def test_arquivo_sem_colunas_volta_com_erro(self, cliente_admin):
        resposta = self._enviar(cliente_admin, "produto;quantidade\nBala;3\n")
        assert resposta.status_code == 200
        assert "precisa das colunas" in resposta.content.decode()

    def test_extensao_errada(self, cliente_admin):
        arquivo = SimpleUploadedFile("produtos.xlsx", b"PK...", "application/octet-stream")
        resposta = cliente_admin.post(reverse("catalogo:produto_importar"), {"arquivo": arquivo})
        assert "Envie um arquivo .csv" in resposta.content.decode()

    def test_previa_sem_planilha_volta_para_o_envio(self, cliente_admin):
        resposta = cliente_admin.get(reverse("catalogo:produto_importar_previa"))
        assert resposta["Location"] == reverse("catalogo:produto_importar")

    def test_modelo_csv(self, cliente_admin):
        resposta = cliente_admin.get(reverse("catalogo:produto_importar_modelo"))
        assert resposta["Content-Type"].startswith("text/csv")
        conteudo = resposta.content.decode("utf-8")
        assert conteudo.startswith("\N{ZERO WIDTH NO-BREAK SPACE}codigo_barras;nome")


def test_menu_produtos_deixa_de_ser_em_breve(cliente_operador):
    resposta = cliente_operador.get(reverse("catalogo:produto_lista"))
    item = next(i for i in resposta.context["menu"] if i.rotulo == "Produtos")
    assert item.url == reverse("catalogo:produto_lista")
    assert item.ativo
