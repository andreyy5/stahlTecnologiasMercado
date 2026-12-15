import factory

from apps.clientes.models import Cliente


class ClienteFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Cliente

    nome = factory.Sequence(lambda n: f"Cliente {n}")
    telefone = ""
