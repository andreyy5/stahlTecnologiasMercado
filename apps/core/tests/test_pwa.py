"""PWA: manifesto, service worker e página sem conexão."""

import json

import pytest
from django.urls import reverse

from apps.core.models import Configuracao


@pytest.mark.django_db
class TestPwa:
    def test_manifesto_publico_e_valido(self, client):
        config = Configuracao.carregar()
        config.nome_fantasia = 'Mercado "Neizão"'
        config.save()
        resposta = client.get(reverse("core:manifesto"))
        assert resposta.status_code == 200
        assert resposta["Content-Type"].startswith("application/manifest+json")
        manifesto = json.loads(resposta.content)
        assert manifesto["name"] == 'Stahl · Mercado "Neizão"'
        assert manifesto["display"] == "standalone" and manifesto["start_url"] == "/"
        assert {i["sizes"] for i in manifesto["icons"]} == {"192x192", "512x512"}
        assert reverse("vendas:pdv") in {atalho["url"] for atalho in manifesto["shortcuts"]}

    def test_service_worker(self, client):
        resposta = client.get(reverse("core:service_worker"))
        assert resposta.status_code == 200
        assert resposta["Content-Type"].startswith("application/javascript")
        assert resposta["Service-Worker-Allowed"] == "/"
        assert resposta["Cache-Control"] == "no-cache"
        texto = resposta.content.decode()
        inicio = texto.index("const PRECACHE = ") + len("const PRECACHE = ")
        precache = json.loads(texto[inicio : texto.index(";", inicio)])
        assert reverse("core:offline") in precache
        assert any(url.endswith("css/output.css") for url in precache)
        assert 'const CACHE = "stahl-' in texto

    def test_versao_muda_quando_o_arquivo_muda(self, monkeypatch, tmp_path):
        from apps.core import pwa

        arquivo = tmp_path / "app.js"
        arquivo.write_text("a")
        monkeypatch.setattr(pwa, "PRECACHE", ["js/app.js"])
        monkeypatch.setattr(pwa.finders, "find", lambda _caminho: str(arquivo))
        antes = pwa.versao_dos_arquivos()
        arquivo.write_text("ab")
        assert pwa.versao_dos_arquivos() != antes

    def test_pagina_offline_publica(self, client):
        resposta = client.get(reverse("core:offline"))
        assert resposta.status_code == 200
        assert "Sem conexão com o servidor" in resposta.content.decode()

    def test_head_tem_manifesto_e_service_worker(self, client, settings):
        settings.STAHL_PWA = True
        html = client.get(reverse("core:login")).content.decode()
        assert f'rel="manifest" href="{reverse("core:manifesto")}"' in html
        assert f'data-service-worker="{reverse("core:service_worker")}"' in html

    def test_sem_service_worker_em_desenvolvimento(self, client, settings):
        settings.STAHL_PWA = False
        assert "data-service-worker" not in client.get(reverse("core:login")).content.decode()
