# MailPilot Personal 0.9.1

Код приложения распространяется по [GNU Affero General Public License, версия 3](AGPL-3.0.txt) (AGPL-3.0-only). Программа предоставляется без гарантии. Сторонние компоненты сохраняют собственные условия и авторские права.

* [Исходники MailPilot Personal 0.9.1 и инструкции по сборке](https://github.com/diggiti92/MailPilot-Personal/tree/v0.9.1)
* [Архив исходников этой версии](https://github.com/diggiti92/MailPilot-Personal/archive/refs/tags/v0.9.1.zip)
* [Полный комплект уведомлений, лицензий и ссылок на исходники библиотек](https://github.com/diggiti92/MailPilot-Personal/tree/v0.9.1/notices)

На Windows этот документ и тексты лицензий лежат в папке `notices` установки. В APK документы для Android находятся в `assets/notices`. Лицензии отдельных файлов и сохранённые в них сведения об авторах также применяются.

## Распознавание текста

Обе версии содержат языковые данные [tessdata_fast 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0) по [Apache License 2.0](Apache-2.0.txt). Файлы совпадают с [русской](https://github.com/tesseract-ocr/tessdata_fast/blob/4.1.0/rus.traineddata) и [английской](https://github.com/tesseract-ocr/tessdata_fast/blob/4.1.0/eng.traineddata) моделями этого выпуска.

This software is based in part on the work of the Independent JPEG Group.

## Android

| Компонент | Условия и уведомления | Исходники |
| --- | --- | --- |
| Jakarta Mail for Android 1.6.7 | [EPL-2.0 с условием о вторичной лицензии GPL-2.0 с Classpath Exception](android/android-mail-1.6.7/LICENSE.md) · [NOTICE](android/android-mail-1.6.7/NOTICE.md) | [Архив](https://repo.maven.apache.org/maven2/com/sun/mail/android-mail/1.6.7/android-mail-1.6.7-sources.jar) |
| Android Activation 1.6.7 | [Условия Eclipse и Classpath Exception](android/android-activation-1.6.7/LICENSE.md) · [NOTICE](android/android-activation-1.6.7/NOTICE.md) | [Архив](https://repo.maven.apache.org/maven2/com/sun/mail/android-activation/1.6.7/android-activation-1.6.7-sources.jar) |
| Tesseract4Android 4.9.0 | [Apache-2.0](android/Tesseract4Android-4.9.0.txt) | [Код и сборка](https://github.com/adaptech-cz/Tesseract4Android/tree/4.9.0) |
| Tesseract OCR 5.5.1 | [Apache-2.0](Apache-2.0.txt) | [В составе Tesseract4Android](https://github.com/adaptech-cz/Tesseract4Android/tree/4.9.0/tesseract4android/src/main/cpp/tesseract) |
| Leptonica 1.85.0 | [BSD-2-Clause](android/Leptonica-1.85.0.txt) | [Код](https://github.com/DanBloomberg/leptonica/tree/1.85.0) |
| libjpeg 9f | [IJG](android/libjpeg-9f.txt) | [Код](https://github.com/adaptech-cz/Tesseract4Android/tree/4.9.0/tesseract4android/src/main/cpp/libjpeg) |
| libpng 1.6.48 | [PNG Reference Library License](android/libpng-1.6.48.txt) | [Код](https://github.com/adaptech-cz/Tesseract4Android/tree/4.9.0/tesseract4android/src/main/cpp/libpng) |

Библиотеки Jakarta Mail и Activation используются без изменений исходного кода. Их [общий проект и скрипты сборки](https://github.com/jakartaee/mail-api/tree/1.6.7) опубликованы отдельно. Classpath Exception относится к указанным библиотекам и сохраняется в прилагаемых текстах.

## Windows

Библиотеки Qt, PySide6 и Shiboken6 версии 6.8.3 подключаются динамически по GNU LGPL v3. PyMuPDF 1.25.5 использует MuPDF 1.25.6 с GNU AGPL v3. [Тексты лицензий, исходники библиотек и сведения об их замене](https://github.com/diggiti92/MailPilot-Personal/blob/v0.9.1/notices/windows/WINDOWS.md) доступны также в файле `windows/WINDOWS.md` комплекта лицензий для Windows.
