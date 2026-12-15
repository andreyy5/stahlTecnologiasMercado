"""Critério de pronto da Fase 1: a busca responde em menos de 200 ms com 2.000 produtos."""

import time
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.catalogo.models import Categoria, Produto
from apps.catalogo.services import buscar_produtos
from apps.core.texto import normalizar_busca

from .factories import ean13

pytestmark = pytest.mark.django_db

NOMES = ["Água mineral", "Refrigerante", "Biscoito", "Chocolate", "Bombom", "Sabão", "Arroz",
         "Feijão", "Macarrão", "Café", "Leite", "Suco", "Bala", "Chiclete", "Pirulito"]  # fmt: skip
TOTAL = 2000


@pytest.fixture
def catalogo_grande():
    categorias = [Categoria.objects.create(nome=f"Categoria {i}") for i in range(10)]
    produtos = []
    for i in range(TOTAL):
        nome = f"{NOMES[i % len(NOMES)]} {i} un"
        produtos.append(
            Produto(
                nome=nome,
                nome_busca=normalizar_busca(nome),
                codigo_barras=ean13(i + 1) if i % 5 else None,
                codigo_interno=i + 1,
                categoria=categorias[i % 10],
                preco_venda=Decimal("3.50"),
            )
        )
    Produto.objects.bulk_create(produtos)


def _medir(funcao, vezes=5) -> float:
    funcao()  # aquece
    inicio = time.perf_counter()
    for _ in range(vezes):
        funcao()
    return (time.perf_counter() - inicio) / vezes


def test_busca_rapida_com_2000_produtos(catalogo_grande, cliente_operador):
    url = reverse("catalogo:produto_buscar")
    cenarios = {
        "nome": {"q": "chocolate"},
        "duas palavras": {"q": "agua 15"},
        "código de barras": {"q": ean13(1234)},
        "código interno": {"q": "1500"},
    }
    for rotulo, parametros in cenarios.items():
        tempo = _medir(lambda p=parametros: cliente_operador.get(url, p, HTTP_HX_REQUEST="true"))
        assert tempo < 0.2, f"busca por {rotulo} levou {tempo * 1000:.0f} ms"


def test_busca_faz_poucas_consultas(catalogo_grande):
    with CaptureQueriesContext(connection) as consultas:
        resultado = buscar_produtos("bombom")
        [p.categoria.nome for p in resultado]  # categoria já vem junto (select_related)
    assert len(resultado) == 20
    assert len(consultas) <= 3


def test_lista_com_2000_produtos(catalogo_grande, cliente_admin):
    url = reverse("catalogo:produto_lista")
    with CaptureQueriesContext(connection) as consultas:
        resposta = cliente_admin.get(url)
    assert resposta.status_code == 200
    assert resposta.context["page_obj"].paginator.count == TOTAL
    # Sem N+1 por produto. O valor fixo inclui o layout: sessão, configuração, caixa e os
    # badges do menu (Estoque e Financeiro), uma consulta cada, não importa quantos produtos.
    assert len(consultas) < 16
    assert _medir(lambda: cliente_admin.get(url, {"q": "cafe"}), vezes=3) < 0.3
