# Сборка для Windows x64

Для сборки нужны 64-разрядный Python 3.12 с pip и компилятор C# из .NET Framework 4.x по пути `%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`. Запускайте команды PowerShell из корня репозитория.

```powershell
py -3.12 .\windows\prepare.py
py -3.12 .\windows\package.py
```

Первая команда скачивает Windows Embeddable Python 3.12.10, языковые данные русского и английского OCR и пакеты из [requirements.txt](requirements.txt) в `windows/build`. Для новой сборки используйте чистую папку сборки. Вторая команда компилирует [запускатель](Launcher.cs) и [установщик](Setup.cs), упаковывает модули из [modules.txt](modules.txt) и проверяет содержимое. Ключи издателя и доступ к почте для сборки не нужны. Для запуска с собственным каналом обновлений замените адрес и открытый ключ в [personal_update.py](app/personal_update.py).

Результат находится в `dist/MailPilot-Personal-1.0.0/MailPilot-Setup-1.0.0.exe`. Команды ниже проверяют результат и распаковывают его в отдельный каталог для тестов без ярлыка и регистрации в автозапуске.

```powershell
$exe = (Resolve-Path '.\dist\MailPilot-Personal-1.0.0\MailPilot-Setup-1.0.0.exe').Path
$test = Join-Path $env:TEMP ('MailPilot-test-' + [guid]::NewGuid().ToString('N'))
$proc = Start-Process -FilePath $exe -ArgumentList '--test-install', ('"' + $test + '"') -Wait -PassThru -WindowStyle Hidden
if ($proc.ExitCode -ne 0) { throw 'Установка не прошла проверку' }
$env:PERSONAL_TEST_INSTALL = Join-Path $test 'Programs\MailPilot-Personal-1.0.0'
& "$env:PERSONAL_TEST_INSTALL\runtime\python.exe" -B -X utf8 -m unittest discover -s tests -v
```

Тесты используют синтетические письма и временные базы. Они не требуют доступа к реальному ящику. Временный каталог распаковки можно удалить после проверки.

Для повторного использования уже подготовленной среды вместо загрузки зависимостей укажите команду `py -3.12 .\windows\package.py --source КАТАЛОГ`. Здесь нужен корень чистой тестовой установки с подкаталогами `runtime` и `components/tessdata`. Приложение, запускатель и установщик собираются из исходников. [Лицензии, ссылки на исходники и замена библиотек](../notices/windows/WINDOWS.md).
