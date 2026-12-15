"""Admin técnico. Sessões e movimentos de caixa são só leitura: quem mexe são os services."""

from django.contrib import admin

from .models import CaixaSessao, FormaPagamento, MovimentoCaixa, TaxaCartao


class SemApagarAdmin(admin.ModelAdmin):
    def has_delete_permission(self, request, obj=None):
        return False


class SomenteLeituraAdmin(SemApagarAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(FormaPagamento)
class FormaPagamentoAdmin(SemApagarAdmin):
    list_display = ["nome", "tipo", "ativa", "ordem"]


@admin.register(TaxaCartao)
class TaxaCartaoAdmin(SemApagarAdmin):
    list_display = ["forma", "bandeira", "parcelas_de", "parcelas_ate", "percentual"]


@admin.register(CaixaSessao)
class CaixaSessaoAdmin(SomenteLeituraAdmin):
    list_display = ["pk", "operador", "status", "aberto_em", "fechado_em", "diferenca"]
    list_filter = ["status"]


@admin.register(MovimentoCaixa)
class MovimentoCaixaAdmin(SomenteLeituraAdmin):
    list_display = ["criado_em", "sessao", "tipo", "valor", "descricao"]
    list_filter = ["tipo"]
