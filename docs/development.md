# Разработка и повторная проверка

Прочитайте [AGENTS.md](../AGENTS.md). Сборка Windows использует встраиваемый CPython x64 3.12.10, WinForms и WebView2. Окно отображает исходный `frontend`. Файлы, выбранные в окне, передаются через WebView2 как объекты File. Остальные запросы перехватывает обработчик WebResourceRequested. Зарезервированное имя `headlab.invalid` существует только внутри окна. Python обрабатывает запросы через ASGI в `backend/desktop.py`, без Uvicorn и сетевого порта. Ввод и вывод между процессами идут по приватным каналам. При закрытии окна Python завершает начатые операции и выходит.

## Из исходников

Для сборки EXE на Windows нужны .NET Framework 4.8 с системным компилятором C# и [Microsoft.Web.WebView2 1.0.3537.50](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3537.50). Для работы окна нужен системный WebView2 Runtime. Команды для PowerShell из корня исходников при установленном Python 3.12 x64

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe lab.py --check
$sdk = Join-Path $env:TEMP 'microsoft.web.webview2.1.0.3537.50.nupkg'
Invoke-WebRequest 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.3537.50/microsoft.web.webview2.1.0.3537.50.nupkg' -OutFile $sdk
.\.venv\Scripts\python.exe tools\build_desktop.py $sdk
& '.\MAEST Head Lab.exe'
```

В готовой папке используйте `.\runtime\python.exe` вместо интерпретатора виртуального окружения. Не устанавливайте пакеты в `runtime`. Сборщик проверяет SHA-256 входного пакета и создаёт EXE и `win-x64` с библиотеками и лицензией. Закрывайте программу перед пересборкой. При запуске EXE первым выбирается `runtime`, затем `.venv`.

В Linux используйте `python3.12 -m venv .venv`, затем интерпретатор `.venv/bin/python`. Команда `python lab.py --get-model` скачивает официальные веса с проверкой целостности. Переменная `HEADLAB_MODEL` задаёт существующий путь к тем же весам. Путь `HEADLAB_DB` задаёт файл SQLite, вся папка рядом с ним относится к одному проекту. Выделяйте отдельный каталог на каждую базу. Вариант для автоматических тестов сервера — `python lab.py --no-browser --port 8099`.

Для CUDA используйте отдельную копию исходников без `runtime`. В её `.venv` установите вместо двух CPU-пакетов согласованные версии `torch` и `torchaudio` 2.8.0 из [официального индекса](https://pytorch.org/get-started/previous-versions/), остальные зависимости оставьте прежними. Параметр устройства влияет на MAEST. По умолчанию выбран CPU.

## Проверки без обучения

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python -m playwright install chromium
python tools/verify_ui.py
```

На Windows после сборки запустите `python tools/verify_desktop.py`. Скрипт открывает форму из собранного EXE на временных WAV, SQLite и ZIP, проверяет справку, использует системные диалоги сохранения и закрывает окно. Параметр `--checkpoint` включает инференс, `--screenshots` задаёт каталог для семи снимков. Тест настольного приложения не запускает HTTP-сервер. Отдельная проверка браузера `verify_ui.py` использует временный сервер на 127.0.0.1.

Для проверки на официальных весах задайте `HEADLAB_MODEL` и `HEADLAB_VERIFY_MODEL=1` в окружении, затем повторите pytest. В проверку браузера можно передать `--browser` с полным путём к Chromium и `--checkpoint` с путём к файлу MAEST. Все операции с данными происходят во временном каталоге. Проверка запрашивает форму запуска и закрывает её без подтверждения. Файлы контрольной головы содержат фиксированные веса.

Тест `tests/test_e2e.py` действительно обновляет параметры на синтетических примерах. Он по умолчанию пропускается. Только при отдельном разрешении на тестовое обучение можно установить `HEADLAB_ALLOW_TEST_TRAINING=1`.

## Повторная упаковка

Для архива Windows добавьте в каталог входов `microsoft.web.webview2.1.0.3537.50.nupkg` и запускайте сборщик на Windows x64. Он соберёт EXE заново из каталога `desktop`. Рабочая папка `data` в архив не включается.

`python tools/build_windows.py` создаёт архив исходников в `dist`. Для переносимого варианта положите в отдельную папку оригинальный [встраиваемый пакет CPython](https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip) и точные wheel-файлы Windows из [списка с хэшами](../tools/windows-lock.json). Источники пакетов — PyPI и CPU-индекс PyTorch. Передайте их каталог командой `python tools/build_windows.py --inputs D:\LabWheels`. Допускается несколько каталогов. Сборщик проверяет все 36 хэшей и контрольные суммы ZIP. Статические библиотеки компоновки, инструменты сборки расширений Torch и шаблоны запуска setuptools не нужны приложению.

Сторонние библиотеки сохраняют свои лицензии и уведомления в каталоге runtime. Для maest-infer 0.2.0 в комплекте присутствуют исходники Python, LICENSE и NOTICE. См. [репозиторий проекта](https://github.com/openmirlab/maest-infer). Веса upstream скачиваются отдельно. Шрифт и иконки описаны в [frontend/NOTICES.txt](../frontend/NOTICES.txt).

