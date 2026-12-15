"""Admin técnico. Movimentos, lotes, entradas e inventários são só leitura aqui:
quem muda estoque são os services (e nada é apagado)."""

from django.contrib import admin

from .models import Entrada, Fornecedor, Inventario, LoteValidade, MovimentoEstoque


class SomenteLeituraAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Fornecedor)
class FornecedorAdmin(admin.ModelAdmin):
    list_display = ["nome", "telefone", "documento", "ativo"]
    search_fields = ["nome", "documento"]

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MovimentoEstoque)
class MovimentoEstoqueAdmin(SomenteLeituraAdmin):
    list_display = ["criado_em", "produto", "tipo", "quantidade", "saldo_apos", "criado_por"]
    list_filter = ["tipo"]
    search_fields = ["produto__nome", "motivo"]
    list_select_related = ["produto", "criado_por"]


@admin.register(Entrada)
class EntradaAdmin(SomenteLeituraAdmin):
    list_display = ["pk", "data", "fornecedor", "status", "valor_total"]
    list_filter = ["status"]


@admin.register(Inventario)
class InventarioAdmin(SomenteLeituraAdmin):
    list_display = ["pk", "descricao", "categoria", "status", "criado_em"]
    list_filter = ["status"]


@admin.register(LoteValidade)
class LoteValidadeAdmin(SomenteLeituraAdmin):
    list_display = ["produto", "validade", "quantidade_restante", "quantidade_inicial"]
