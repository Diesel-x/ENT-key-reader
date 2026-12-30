# ENT Key Reader

Превращает Android-смартфон с NFC в **тонкий считыватель карт** для **«ЭНТ Контроль доступа»** (СКУД «ЭРА»).

![ENT Key Reader — окно на ПК](docs/screenshots/pc-receiver.png)

## Скачать

Готовые сборки публикуются в разделе **[Releases](https://github.com/Diesel-x/ENT-key-reader/releases/latest)**:
- **`ENT-Key-Reader.exe`** — программа для Windows (установка Python не нужна)
- **`ent-key-reader-debug.apk`** — приложение для Android (Android 9+, требуется NFC)

> **Важно:** встроенный NFC смартфона читает карты **13.56 МГц** (Mifare Classic/Ultralight/DESFire, ISO 14443). Карты **EM-Marine (125 кГц)** обычным телефоном не читаются.

---

## Как это работает

- **Телефон** — только читает сырой UID карты и отправляет его на ПК по **Wi-Fi**, **USB** или **Bluetooth SPP**.
- **ПК (`ENT-Key-Reader.exe`)** — вся логика:
  - выбор формата (`DEC`, `DEC-10`, `HEX`, `HEX_COLON`, `W26_PAIR`, `W26_DEC`, `W34_PAIR`)
  - порядок байт (`BIG_ENDIAN` / `LITTLE_ENDIAN`)
  - суффикс (`enter` / `tab` / `none`)
  - автоввод в активное окно (не зависит от раскладки RU/EN)
  - копирование в буфер обмена и журнал сканов
  - автосохранение настроек в `config.json` рядом с `.exe`

---

## Быстрый старт

### 1. Wi-Fi (самый простой способ)
1. Подключите телефон и ПК к одной локальной сети.
2. Запустите **`ENT-Key-Reader.exe`** — в верхней части окна крупно отображается **IP** и **Порт** (`8765`).
3. На телефоне выберите **Wi-Fi (локальная сеть)**, введите этот IP и порт, нажмите **«Проверить»**.
4. Поставьте курсор в поле ввода ключа в **«ЭНТ Контроль доступа — Клиент»** и приложите карту.

### 2. USB (кабель к ПК, без Wi-Fi)
1. На телефоне включите **Отладку по USB** (Для разработчиков).
2. Подключите телефон к ПК **обычным USB-кабелем** (не OTG) и подтвердите отладку.
3. Запустите **`ENT-Key-Reader.exe`** — программа сама найдёт `adb` и поднимет туннель (`● USB: готов`).
4. На телефоне выберите **USB (кабель к ПК, ADB)** и нажмите **«Проверить»**.

### 3. Bluetooth (SPP)
1. Спарьте телефон с Windows ПК в настройках Bluetooth.
2. На телефоне выберите **Bluetooth (SPP)**, выберите свой ПК в списке и поднесите карту.

---

## Структура репозитория

- `android-app/` — Android-приложение (Kotlin, `minSdk 28`)
- `windows-receiver/` — исходники Windows-приёмника (чистый Python 3, без сторонних зависимостей)
- `docs/screenshots/` — скриншоты интерфейса
- `.github/workflows/build-apk.yml` — сборка APK в GitHub Actions

## Сборка из исходников

- **Windows EXE:**
  ```powershell
  python -m pip install pyinstaller
  python -m PyInstaller --onefile --windowed --name ENT-Key-Reader --paths windows-receiver windows-receiver\receiver.py
  ```
- **Android APK:** откройте папку `android-app/` в Android Studio или соберите через Gradle (`gradle assembleDebug`).
