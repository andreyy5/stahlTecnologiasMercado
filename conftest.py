import pytest

from apps.core.tests.factories import AdminFactory, OperadorFactory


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
