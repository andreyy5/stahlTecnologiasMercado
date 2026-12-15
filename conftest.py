import pytest
from django.core.cache import cache

from apps.core.tests.factories import AdminFactory, OperadorFactory


@pytest.fixture(autouse=True)
def _cache_limpo():
    """O banco volta a cada teste; o cache (ex.: badge de alertas) também precisa voltar."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def admin(db):
    return AdminFactory()


@pytest.fixture
def operador(db):
    return OperadorFactory()


@pytest.fixture
def cliente_admin(client, admin):
    client.force_login(admin)
    return client


@pytest.fixture
def cliente_operador(client, operador):
    client.force_login(operador)
    return client
