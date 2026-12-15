from django.contrib import admin

from .models import Categoria, Produto


class AuditoriaAdminMixin:
    def save_model(self, request, obj, form, change):
        if not change and obj.criado_por_id is None:
            obj.criado_por = request.user
        super().save_model(request, obj, form, change)


@admin.register(Categoria)
class CategoriaAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ("nome", "cor", "ordem", "ativa")
    list_editable = ("ordem",)
    list_filter = ("ativa",)
    search_fields = ("nome",)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Produto)
class ProdutoAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = (
        "nome",
        "codigo_barras",
        "codigo_interno",
        "categoria",
        "preco_venda",
        "estoque_atual",
        "ativo",
    )
    list_filter = ("ativo", "favorito_pdv", "categoria")
    search_fields = ("nome", "nome_busca", "codigo_barras")
    list_select_related = ("categoria",)
    # Custo e estoque só mudam pelos services de estoque (Fase 2).
    readonly_fields = ("codigo_interno", "custo_medio", "estoque_atual", "criado_por", "criado_em")

    def has_delete_permission(self, request, obj=None):
        return False
