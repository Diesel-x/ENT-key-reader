# ENT Key Reader

Решение, которое превращает Android-смартфон с NFC в **тонкий считыватель-мост** для **«ЭНТ Контроль доступа»** (СКУД «ЭРА»).

**Архитектура:**
- **Телефон** — только читает сырой UID NFC-карты и отправляет его на ПК по **Wi-Fi**, **USB** или **Bluetooth SPP**. Никаких настроек форматов на телефоне нет.
- **ПК (Windows)** — вся логика и интерфейс в одной программе ([windows-receiver/receiver.py](windows-receiver/receiver.py)):
  - Форматирование (`DEC`, `DEC-10`, `HEX`, `HEX с двоеточиями`, `Wiegand-26`, `Wiegand-34`)
  - Порядок байт (`Big-Endian` / `Little-Endian`)
  - Суффикс (`Enter` / `Tab` / без суффикса)
  - Автоввод в активное окно (Win32 `SendInput` `KEYEVENTF_UNICODE`, работает при любой раскладке RU/EN)
  - Копирование в буфер обмена
  - Подавление повторных сканов, журнал последних 50 сканирований, сохранение настроек в `config.json`
  - Автоподключение `adb reverse` для USB-режима и Bluetooth RFCOMM-сервер

> **Важно:** встроенный NFC смартфона читает карты **13.56 МГц** (Mifare Classic/Ultralight/DESFire, ISO 14443). Карты **EM-Marine (125 кГц)** обычным телефоном не читаются.

---

## Структура проекта

- `android-app/` — минимальное Android-приложение (Kotlin, `minSdk 28`):
  - `MainActivity.kt` — NFC reader mode + выбор канала (`Wi-Fi` / `USB` / `Bluetooth`)
  - `NetworkSender.kt` — `POST /raw` и `GET /ping` (Wi-Fi и USB через `127.0.0.1`)
  - `BluetoothSppSender.kt` — отправка сырого JSON через Bluetooth SPP (RFCOMM)
  - `TransportSettings.kt` — сохранение выбранного канала и IP/порта
- `windows-receiver/` — Windows-приложение (чистый Python 3, **без сторонних зависимостей**):
  - `receiver.py` — GUI (`tkinter`) + HTTP-сервер + Bluetooth RFCOMM-сервер + `adb reverse` + Win32 `SendInput`
  - `formatter.py` — вся логика форматирования UID
  - `run.bat` — запуск программы

---

## 1. Запуск на ПК

Запустите `windows-receiver\run.bat` или из терминала:
```powershell
python "windows-receiver\receiver.py"
```
Дополнительные флаги (при необходимости):
- `--headless` — запуск без окна GUI (в консоли)
- `--no-type` — тестовый режим без ввода в активное окно
- `--no-adb` — не запускать `adb reverse`
- `--no-bt` — не запускать Bluetooth RFCOMM-сервер
- `--port 8765` — указать другой порт

---

## 2. Настройка каналов связи

### Wi-Fi
1. Подключите телефон и ПК к одной сети.
2. Посмотрите IP-адрес ПК в верхней строке окна `ENT Key Reader`.
3. В приложении на телефоне выберите **Wi-Fi**, введите IP и порт (`8765`), нажмите **«Проверить связь»**.

### USB (через кабель)
1. Включите **Отладку по USB** на телефоне.
2. Установите [Android Platform Tools (`adb`)](https://developer.android.com/tools/releases/platform-tools) и добавьте в `PATH`.
3. Подключите телефон кабелем — программа на ПК сама настроит `adb reverse tcp:8765 tcp:8765`.
4. На телефоне выберите **USB** и нажмите **«Проверить связь»**.

### Bluetooth (SPP / RFCOMM)
1. Спарьте телефон с Windows ПК в стандартных настройках Bluetooth.
2. Программа на ПК автоматически слушает RFCOMM-канал.
3. На телефоне выберите **Bluetooth**, выберите спаренный ПК в списке и поднесите карту.

> Примечание: на Windows Bluetooth-стек иногда требует зарегистрировать SPP-службу (или использовать Wi-Fi/USB, если на конкретном адаптере RFCOMM-сокет не принимает входящие соединения без SDP-записи). Если столкнётесь с этим — напишите, добавим регистрацию SDP через Win32 API.

---

## 3. Сборка Android-приложения

На этом ПК не установлены JDK/Android SDK, поэтому есть два варианта:

1. **GitHub Actions (без установки SDK на ПК):**
   - Залейте проект в свой репозиторий на GitHub (ветка `main` или `master`).
   - Откройте вкладку **Actions** → **Build Android APK** (запустится автоматически или вручную кнопкой **Run workflow**).
   - Скачайте артефакт **`ent-key-reader-debug-apk`**, распакуйте и установите `app-debug.apk` на телефон.
2. **Android Studio:**
   - Откройте папку `android-app/` в **Android Studio** и соберите/установите APK на телефон.
