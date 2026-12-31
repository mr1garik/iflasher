<div align="center">

# iFlasher

**Обслуживание iPhone на компьютере — прошивка, скачивание iOS и диагностика аккумулятора.**
Для **Windows**, **Mac (Apple Silicon)** и **Linux**. Лёгкая, на русском и английском, рассчитана на слабые ПК.

[![Релиз](https://img.shields.io/github/v/release/mr1garik/iflasher?label=релиз&color=e06231)](https://github.com/mr1garik/iflasher/releases/latest)
[![Платформы](https://img.shields.io/badge/платформы-Windows%20%7C%20macOS%20%7C%20Linux-211c18)](https://github.com/mr1garik/iflasher/releases/latest)
[![Язык](https://img.shields.io/badge/язык-RU%20%2F%20EN-8c8178)](#)

<img src="docs/screenshots/overview.png" width="820" alt="iFlasher — светлая и тёмная темы">

</div>

<p align="center"><a href="https://github.com/mr1garik/iflasher/stargazers"><img src="https://img.shields.io/github/stars/mr1garik/iflasher?style=social" alt="GitHub stars"></a></p>

> ⭐ **Если программа помогает в работе, поставьте звезду — так её быстрее найдут другие мастерские.** Другие проекты автора: [iOS Panic Reader](https://github.com/mr1garik/ios-panic-reader) · [iActivator](https://github.com/mr1garik/iActivator) · [Vault](https://github.com/mr1garik/vault)

## ⬇️ Скачать

Готовые установщики — на странице **[релизов](https://github.com/mr1garik/iflasher/releases/latest)**:

| Система | Файл | Что нужно |
|---|---|---|
| 🪟 **Windows 10/11** | `iFlasher-Setup-Windows.exe` | **Apple Devices** (Microsoft Store) или **iTunes** — ставят USB-драйвер |
| 🍎 **Mac (M1/M2/M3/M4)** | `iFlasher-macOS-AppleSilicon.dmg` | ничего; первый запуск — правый клик → «Открыть» |

## Возможности

### 🔧 Прошивка
Обновление iOS **с сохранением данных**, восстановление со сбросом, вход/выход из Recovery и подсказка по DFU.
Перед стартом — проверки: заряд, модель, подпись Apple, свободное место, формат внешнего диска.
Во время прошивки показывается **оценка оставшегося времени**.

<img src="docs/screenshots/flash.png" width="760" alt="Вкладка прошивки">

### 📥 Скачивание прошивок
Новейшая подписанная iOS, с докачкой после обрыва и проверкой контрольной суммы.
**Два режима** для нескольких телефонов: выбрать модели (каждой — своя актуальная iOS) или выбрать одну версию iOS и отметить, на какие модели её скачать.

<img src="docs/screenshots/multi.png" width="820" alt="Два режима выбора прошивок">

### 📱 Несколько телефонов сразу
Вкладка «Несколько» находит все подключённые iPhone и шьёт их параллельно (с ограничением одновременности для слабых ПК; общий кэш — распаковка один раз).

### 🔋 Аккумулятор
Здоровье, циклы, ёмкость, температура, привязка. Мастер **замены батареи** со сравнением «было → стало» и честным вердиктом, действительно ли АКБ новая и исправная. Здоровье показывается **двумя способами** (iOS и расчёт по ёмкостям) с подсветкой расхождения.

<p>
  <img src="docs/screenshots/battery-replace.png" width="410" alt="Мастер замены батареи">
  <img src="docs/screenshots/battery-health.png" width="410" alt="Здоровье двумя способами">
</p>

> **Честно:** iFlasher не обнуляет циклы и не перерисовывает процент здоровья — по USB это невозможно
> (данные хранятся в чипе батареи, их меняет аппаратный программатор), а нужно лишь затем, чтобы
> выдать б/у АКБ за новую. iFlasher, наоборот, помогает **распознать** такую подделку.

### 🌍 Два языка
Русский и английский — переключатель **RU/EN** в правом верхнем углу, выбор запоминается.
*The interface is available in Russian and English — use the RU/EN switch in the top-right corner.*

## Установка из исходников (для разработки)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   Mac: source .venv/bin/activate
pip install -r requirements.txt
python -m iflasher gui
```

- **Windows:** нужен **Apple Devices** (Microsoft Store) или **iTunes** — они ставят USB-драйвер.
- **Mac:** дополнительно ничего не нужно. Python берите с python.org (в нём есть Tkinter, на котором построено окно).
- **Linux:** поставьте утилиты прошивки из репозитория дистрибутива, например в Debian/Ubuntu:
  `sudo apt install libimobiledevice-utils idevicerestore`. Для Tkinter может понадобиться `python3-tk`.
  Есть и готовая сборка — архив **iFlasher-Linux-x86_64.tar.gz** в разделе релизов: распакуйте и запустите `./iFlasher/iFlasher`
  (утилиты `idevicerestore`/`irecovery` всё равно ставятся из дистрибутива — приложение найдёт их через PATH).

### Утилиты прошивки
Прошивку выполняют `idevicerestore` и `irecovery` из проекта libimobiledevice. Положите их сюда:

```
bin/windows/idevicerestore.exe, irecovery.exe (+ .dll)
bin/macos/idevicerestore, irecovery
```

Либо установите в систему (программа найдёт их через PATH). Сборка GitHub Actions собирает их сама и кладёт в установщики Windows и macOS; в Linux-архив они не входят — ставьте их пакетом дистрибутива (см. выше).

## Командная строка

```bash
python -m iflasher gui                     # окно программы
python -m iflasher library D:\Прошивки     # список прошивок в папке
python -m iflasher flash файл.ipsw         # прошить конкретным файлом
python -m iflasher flash файл.ipsw --erase # восстановить со сбросом
python -m iflasher exit-recovery           # вывести из Recovery
python -m iflasher battery                 # диагностика АКБ
python -m iflasher battery-save bat.json   # сохранить данные старой батареи до замены
```

## Скорость прошивки
Сама установка iOS идёт внутри телефона и занимает одинаковое время в любой программе. iFlasher ускоряет
подготовку: распаковка на быстрый локальный диск, «Быстрый режим» (сохранённая распаковка для повторной
прошивки той же версии), прошивки не скачиваются повторно.

## Защита от ошибок
- Откат на старую iOS с сохранением данных запрещён (ведёт к потере данных).
- Если в прошивке нет сценария обновления, «Обновить» не запустится — иначе телефон был бы молча стёрт.
- Компьютер не засыпает, внешний HDD не останавливается во время прошивки.

## Тесты

```bash
pytest
```
