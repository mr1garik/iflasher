"""Системное уведомление и звук о завершении длительной операции.

Всё «мягко»: любая ошибка платформенного вызова проглатывается — уведомление
не критично. Звук работает почти везде; визуальное уведомление — на macOS через
osascript, на Linux через notify-send, на Windows — через PowerShell (best-effort).
"""
from __future__ import annotations

import shutil
import subprocess
import sys

_DEVNULL = subprocess.DEVNULL


def beep() -> None:
    """Короткий системный звук «готово»."""
    try:
        if sys.platform.startswith("win"):
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        elif sys.platform == "darwin":
            subprocess.Popen(["afplay", "/System/Library/Sounds/Glass.aiff"],
                             stdout=_DEVNULL, stderr=_DEVNULL)
        else:
            snd = "/usr/share/sounds/freedesktop/stereo/complete.oga"
            if shutil.which("paplay"):
                subprocess.Popen(["paplay", snd], stdout=_DEVNULL, stderr=_DEVNULL)
            elif shutil.which("canberra-gtk-play"):
                subprocess.Popen(["canberra-gtk-play", "-i", "complete"],
                                 stdout=_DEVNULL, stderr=_DEVNULL)
    except Exception:
        pass


def _win_toast(title: str, body: str) -> None:
    """Всплывающее уведомление Windows через WinRT из PowerShell (без зависимостей)."""
    t = title.replace("'", " ")
    b = body.replace("'", " ")
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] > $null;"
        "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$t = $x.GetElementsByTagName('text');"
        f"$t.Item(0).AppendChild($x.CreateTextNode('{t}')) > $null;"
        f"$t.Item(1).AppendChild($x.CreateTextNode('{b}')) > $null;"
        "$n = [Windows.UI.Notifications.ToastNotification]::new($x);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('iFlasher')"
        ".Show($n);"
    )
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                     stdout=_DEVNULL, stderr=_DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def notify(title: str, body: str, *, sound: bool = True) -> None:
    """Показать системное уведомление и (по умолчанию) проиграть звук."""
    try:
        if sys.platform == "darwin":
            safe_t = title.replace('"', "").replace("\\", "")
            safe_b = body.replace('"', "").replace("\\", "")
            subprocess.Popen(
                ["osascript", "-e", f'display notification "{safe_b}" with title "{safe_t}"'],
                stdout=_DEVNULL, stderr=_DEVNULL)
        elif sys.platform.startswith("win"):
            _win_toast(title, body)
        elif shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "iFlasher", title, body],
                             stdout=_DEVNULL, stderr=_DEVNULL)
    except Exception:
        pass
    if sound:
        beep()
