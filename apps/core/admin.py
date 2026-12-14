from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.core.validators import RegexValidator

from .models import Configuracao, Usuario


class UsuarioChangeForm(UserChangeForm):
    novo_pin = forms.CharField(
        label="Novo PIN de autorização",
        required=False,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
        validators=[RegexValidator(r"^\d{4,8}$", "O PIN deve ter de 4 a 8 dígitos.")],
        help_text="Usado para autorizar ações sensíveis no PDV. Deixe em branco para manter.",
    )

    class Meta(UserChangeForm.Meta):
        model = Usuario


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    form = UsuarioChangeForm
    list_display = ("username", "get_full_name", "papel", "is_active", "tem_pin")
    list_filter = ("papel", "is_active")
    fieldsets = (
        *UserAdmin.fieldsets,
        ("Stahl", {"fields": ("papel", "tema_preferido", "novo_pin")}),
    )
    add_fieldsets = (
        *UserAdmin.add_fieldsets,
        ("Stahl", {"fields": ("first_name", "papel")}),
    )

    @admin.display(boolean=True, description="PIN")
    def tem_pin(self, obj):
        return obj.tem_pin

    def save_model(self, request, obj, form, change):
        pin = form.cleaned_data.get("novo_pin")
        if pin:
            obj.definir_pin(pin)
        super().save_model(request, obj, form, change)


@admin.register(Configuracao)
class ConfiguracaoAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Configuracao.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
