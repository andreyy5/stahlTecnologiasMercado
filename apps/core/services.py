"""Regras dos usuários do sistema (cadastro feito pelo admin, em Configurações > Usuários)."""

from .models import Usuario


class ErroUsuario(Exception):
    pass


def validar_mudanca_de_usuario(usuario: Usuario, *, papel: str, ativo: bool, feita_por: Usuario):
    """Impede que a loja fique sem administrador (e que o admin se tranque para fora).

    Levanta ErroUsuario com a explicação. `usuario` ainda tem os valores de antes.
    """
    vira_admin = ativo and (papel == Usuario.Papel.ADMIN or usuario.is_superuser)
    if usuario.pk == feita_por.pk:
        if not ativo:
            raise ErroUsuario("Você não pode desativar o seu próprio usuário.")
        if not vira_admin:
            raise ErroUsuario("Você não pode tirar o seu próprio papel de administrador.")
    if usuario.is_admin and not vira_admin:
        outros_admins = [
            outro
            for outro in Usuario.objects.filter(is_active=True).exclude(pk=usuario.pk)
            if outro.is_admin
        ]
        if not outros_admins:
            raise ErroUsuario("A loja precisa de pelo menos um administrador ativo.")
