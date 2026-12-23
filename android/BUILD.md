# MailPilot Personal для Android

Исходный код версии 0.9.1 (код Android 6). Приложение поддерживает Android 8.0 и новее. Для сборки нужен каталог Android из репозитория и соседний каталог [notices](../notices). Лицензия на код приложения — [GNU AGPL версии 3](../LICENSE). Лицензии сторонних компонентов приведены в [перечне](../notices/THIRD_PARTY_NOTICES.md).

## Сборка для Windows x64

Установите Python 3.10 или новее, JDK 17, Android SDK Platform 35 и Android SDK Build-Tools 35.0.0. Укажите в переменных среды JAVA_HOME и ANDROID_HOME пути к JDK и Android SDK. В PowerShell перейдите в каталог, где лежит package_apk.py, и выполните команды ниже.

```powershell
$platform = Join-Path $env:ANDROID_HOME 'platforms\android-35'
$tools = Join-Path $env:ANDROID_HOME 'build-tools\35.0.0'
python .\package_apk.py --jdk $env:JAVA_HOME --platform $platform --tools $tools
```

Скрипт собирает APK из Java и ресурсов, добавляет языковые данные OCR, лицензии и звуки, затем выравнивает архив. При первом запуске он загружает две библиотеки JavaMail, Tesseract4Android и две языковые модели в build/deps. Хеши SHA-256 всех пяти зависимостей приведены в скрипте и проверяются при каждой сборке. Для сборки без интернета их можно положить в build/deps заранее. Пароли от почты и доступ к GitHub не требуются.

Результат — build/MailPilot-Android-0.9.1-unsigned.apk. Для установки на тестовом устройстве подпишите файл своим ключом. Например, для отладки можно создать локальный тестовый ключ и подписать APK стандартными инструментами Android SDK. Команды запросят пароли отдельно. Ключ нужно хранить вне репозитория и файлов выпуска.

```powershell
$key = Join-Path $HOME 'mailpilot-personal-test.p12'
& "$env:JAVA_HOME\bin\keytool.exe" -genkeypair -storetype PKCS12 -keystore $key -alias localtest -keyalg RSA -keysize 3072 -validity 3650
& "$tools\apksigner.bat" sign --ks $key --ks-key-alias localtest --out .\build\localtest.apk .\build\MailPilot-Android-0.9.1-unsigned.apk
& "$tools\apksigner.bat" verify --verbose .\build\localtest.apk
```

Используйте эмулятор или отдельное устройство. Android разрешает обновление поверх установленного приложения только с подходящей подписью. Ключ издателя в исходники не входит. Удаление установленного приложения с телефона удалит его локальные письма и черновики.

## Обновления

Приложение отдельно от почтового ящика проверяет подписанный файл update-v1.json в последнем стабильном выпуске GitHub. Оно использует встроенный открытый ключ издателя, проверяет версию, размер и SHA-256, а также имя пакета и подпись APK. В безлимитной сети файл новой версии загружается в частный кэш. В разделе «Ещё» можно отключить автоматическую проверку или запустить её вручную. Время фоновой проверки определяет Android. Окончательную установку подтверждает пользователь.

При публикации самостоятельной производной версии замените адрес репозитория и открытый ключ в ReleaseFeed.java, идентификатор приложения и связанные ссылки. Используйте свой ключ подписи. Опубликуйте соответствующие исходники, инструкции по сборке и лицензии.
