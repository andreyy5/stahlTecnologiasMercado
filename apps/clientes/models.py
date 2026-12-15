"""Clientes. Sem fiado (decisão de 2026-12-15): o cadastro serve para histórico de compras,
relatórios (quem compra mais, quem sumiu) e contato pelo WhatsApp."""

from django.db import models

from apps.core.models import ModeloBase
from apps.core.texto import limpar_espacos, normalizar_busca


def so_digitos(texto) -> str:
    return "".join(c for c in str(texto or "") if c.isdigit())


class Cliente(ModeloBase):
    nome = models.CharField("nome", max_length=120)
    apelido = models.CharField("apelido", max_length=60, blank=True)
    telefone = models.CharField(
        "telefone / WhatsApp", max_length=20, blank=True, help_text="Com DDD. Ex.: (99) 98888-7777"
    )
    cpf = models.CharField("CPF", max_length=14, blank=True)
    endereco = models.CharField("endereço", max_length=200, blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField("ativo", default=True)
    # Para a busca: nome + apelido sem acento, e o telefone só com números.
    nome_busca = models.CharField(max_length=190, editable=False, db_index=True)
    telefone_busca = models.CharField(max_length=20, editable=False, db_index=True)

    class Meta:
        verbose_name = "cliente"
        verbose_name_plural = "clientes"
        ordering = ["nome"]

    def __str__(self):
        return f"{self.nome} ({self.apelido})" if self.apelido else self.nome

    def save(self, *args, **kwargs):
        self.nome = limpar_espacos(self.nome)
        self.apelido = limpar_espacos(self.apelido)
        self.telefone = limpar_espacos(self.telefone)
        self.cpf = so_digitos(self.cpf)
        self.nome_busca = normalizar_busca(f"{self.nome} {self.apelido}")[:190]
        self.telefone_busca = so_digitos(self.telefone)
        super().save(*args, **kwargs)

    @property
    def link_whatsapp(self) -> str:
        """wa.me com DDI 55; vazio se o telefone não parece um celular/fixo com DDD."""
        numero = self.telefone_busca
        if numero.startswith("55") and len(numero) in (12, 13):
            numero = numero[2:]
        if len(numero) not in (10, 11):
            return ""
        return f"https://wa.me/55{numero}"

    @property
    def cpf_formatado(self) -> str:
        c = self.cpf
        return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}" if len(c) == 11 else c
