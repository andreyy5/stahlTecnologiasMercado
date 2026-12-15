from django.contrib import admin

from .models import Cliente


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("nome", "apelido", "telefone", "ativo")
    list_filter = ("ativo",)
    search_fields = ("nome", "nome_busca", "telefone_busca", "cpf")
    readonly_fields = ("criado_por", "criado_em")

    def save_model(self, request, obj, form, change):
        if not change and obj.criado_por_id is None:
            obj.criado_por = request.user
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        return False
