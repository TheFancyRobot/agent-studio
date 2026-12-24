import pytest

from agent_studio import storage


@pytest.fixture(autouse=True)
def key_store(monkeypatch):
    keys = {}

    class Store:
        def set_password(self, service, name, value):
            keys[service, name] = value

        def delete_password(self, service, name):
            del keys[service, name]

        def get_password(self, service, name):
            return keys.get((service, name))

    monkeypatch.delenv("STUDIO_KEY_FILE", raising=False)
    monkeypatch.delenv("STUDIO_KEY_STORE", raising=False)
    monkeypatch.setattr(storage, "DEFAULT_STORE", "keyring")
    monkeypatch.setattr(storage, "_keyring", Store)
    return keys
