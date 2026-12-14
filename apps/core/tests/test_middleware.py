import json

from django.contrib import messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.http import HttpResponse, HttpResponseRedirect
from django_htmx.middleware import HtmxDetails

from apps.core.middleware import HtmxMensagensMiddleware


def requisicao(rf, htmx=True, boosted=False):
    extras = {}
    if htmx:
        extras["HTTP_HX_REQUEST"] = "true"
    if boosted:
        extras["HTTP_HX_BOOSTED"] = "true"
    request = rf.get("/", **extras)
    request.htmx = HtmxDetails(request)
    request._messages = CookieStorage(request)
    return request


def processar(request, resposta):
    return HtmxMensagensMiddleware(lambda r: resposta)(request)


def test_mensagens_viram_hx_trigger_em_htmx(rf):
    request = requisicao(rf)
    messages.success(request, "Configurações salvas.")
    resposta = processar(request, HttpResponse("ok"))
    assert resposta["HX-Trigger"].isascii()
    assert json.loads(resposta["HX-Trigger"]) == {
        "mensagens": {"itens": [{"tipo": "sucesso", "texto": "Configurações salvas."}]}
    }


def test_preserva_hx_trigger_existente_em_json(rf):
    request = requisicao(rf)
    messages.error(request, "Falhou")
    original = HttpResponse("ok")
    original["HX-Trigger"] = json.dumps({"carrinho-atualizado": {"itens": 3}})
    dados = json.loads(processar(request, original)["HX-Trigger"])
    assert dados["carrinho-atualizado"] == {"itens": 3}
    assert dados["mensagens"]["itens"][0]["tipo"] == "erro"


def test_preserva_hx_trigger_existente_simples(rf):
    request = requisicao(rf)
    messages.info(request, "Oi")
    original = HttpResponse("ok")
    original["HX-Trigger"] = "atualizar, recarregar"
    dados = json.loads(processar(request, original)["HX-Trigger"])
    assert {"atualizar", "recarregar", "mensagens"} <= dados.keys()


def test_sem_mensagens_nao_mexe(rf):
    resposta = processar(requisicao(rf), HttpResponse("ok"))
    assert "HX-Trigger" not in resposta


def test_requisicao_normal_nao_mexe(rf):
    request = requisicao(rf, htmx=False)
    messages.success(request, "Ok")
    assert "HX-Trigger" not in processar(request, HttpResponse("ok"))


def test_hx_boost_e_redirecionamento_deixam_para_a_pagina(rf):
    request = requisicao(rf, boosted=True)
    messages.success(request, "Ok")
    assert "HX-Trigger" not in processar(request, HttpResponse("ok"))

    request = requisicao(rf)
    messages.success(request, "Ok")
    assert "HX-Trigger" not in processar(request, HttpResponseRedirect("/"))
