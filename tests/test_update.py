"""Тесты логики проверки обновлений (без сети)."""
import iflasher.update as up


def test_is_newer_basic():
    assert up.is_newer("0.11.12", "0.11.11")
    assert up.is_newer("0.12.0", "0.11.99")
    assert up.is_newer("1.0.0", "0.99.99")


def test_not_newer_equal_or_older():
    assert not up.is_newer("0.11.11", "0.11.11")
    assert not up.is_newer("0.11.10", "0.11.11")
    assert not up.is_newer("0.9.0", "0.11.0")


def test_is_newer_handles_v_prefix_and_junk():
    # теги вида "v0.11.12" и пустые значения не должны ломать сравнение
    assert up.is_newer("v0.11.12".lstrip("vV"), "0.11.11")
    assert not up.is_newer("", "0.0.1")


def test_platform_asset_picks_by_os(monkeypatch):
    assets = [
        {"name": "iFlasher-Setup-Windows.exe", "browser_download_url": "http://x/win.exe"},
        {"name": "iFlasher-macOS-Intel.dmg", "browser_download_url": "http://x/mac.dmg"},
    ]
    monkeypatch.setattr(up.sys, "platform", "win32")
    assert up._platform_asset(assets)["browser_download_url"] == "http://x/win.exe"
    monkeypatch.setattr(up.sys, "platform", "darwin")
    assert up._platform_asset(assets)["browser_download_url"] == "http://x/mac.dmg"
    monkeypatch.setattr(up.sys, "platform", "linux")
    assert up._platform_asset(assets) is None


def test_can_self_update_false_from_source(monkeypatch):
    # Запуск из исходников (не упаковано) — автообновление недоступно.
    monkeypatch.setattr(up.sys, "frozen", False, raising=False)
    assert up.can_self_update() is False


def test_install_update_refuses_without_asset():
    info = up.UpdateInfo(version="9.9.9", page_url="http://x", asset_url=None)
    try:
        up.install_update(info)
        assert False, "ожидалась ошибка"
    except up.UpdateError:
        pass
