import factory

from apps.core.models import Usuario

SENHA_PADRAO = "senha-de-teste-123"


class UsuarioFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Usuario
        django_get_or_create = ("username",)

    username = factory.Sequence(lambda n: f"usuario{n}")
    first_name = factory.Faker("first_name", locale="pt_BR")
    password = factory.django.Password(SENHA_PADRAO)
    papel = Usuario.Papel.OPERADOR


class OperadorFactory(UsuarioFactory):
    papel = Usuario.Papel.OPERADOR


class AdminFactory(UsuarioFactory):
    papel = Usuario.Papel.ADMIN
