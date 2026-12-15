"""Vendas no admin técnico: só consulta. Venda nunca se apaga nem se edita por aqui."""

from django.contrib import admin

from .models import ItemVenda, Pagamento, Venda


class SomenteLeitura:
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ItemVendaInline(SomenteLeitura, admin.TabularInline):
    model = ItemVenda
    extra = 0


class PagamentoInline(SomenteLeitura, admin.TabularInline):
    model = Pagamento
    extra = 0


@admin.register(Venda)
class VendaAdmin(SomenteLeitura, admin.ModelAdmin):
    list_display = ["pk", "finalizada_em", "operador", "total", "status"]
    list_filter = ["status", "operador"]
    date_hierarchy = "finalizada_em"
    inlines = [ItemVendaInline, PagamentoInline]
