"""Проверка модуля драйверов (iflasher/drivers.py)."""
from iflasher import drivers


def test_status_ok_on_non_windows(monkeypatch):
    monkeypatch.setattr(drivers, "is_windows", lambda: False)
    assert drivers.driver_status() == "ok"


def test_status_missing_when_service_refuses(monkeypatch):
    monkeypatch.setattr(drivers, "is_windows", lambda: True)

    def refuse(*_a, **_kw):
        raise ConnectionRefusedError()

    monkeypatch.setattr(drivers.socket, "create_connection", refuse)
    assert drivers.driver_status() == "missing"


def test_status_unknown_on_other_error(monkeypatch):
    monkeypatch.setattr(drivers, "is_windows", lambda: True)

    def timeout(*_a, **_kw):
        raise TimeoutError()

    monkeypatch.setattr(drivers.socket, "create_connection", timeout)
    assert drivers.driver_status() == "unknown"


def test_open_store_uses_web_on_non_windows(monkeypatch):
    monkeypatch.setattr(drivers, "is_windows", lambda: False)
    opened = {}
    monkeypatch.setattr(drivers.webbrowser, "open", lambda url: opened.setdefault("url", url))
    drivers.open_store()
    assert opened["url"] == drivers.STORE_WEB


def test_store_product_id_present():
    assert "9NP83LWLPZ9K" in drivers.STORE_PROTOCOL
    assert "9NP83LWLPZ9K" in drivers.STORE_WEB
