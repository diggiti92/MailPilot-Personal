# MailPilot Personal 0.9.1 для Windows

[Программа, условия и исходники](../THIRD_PARTY_NOTICES.md) · [Исходные архивы PyPI и SHA-256](PYTHON_SOURCES.md)

## Qt и Python

Приложение использует Qt 6.8.3, PySide6 Essentials 6.8.3 и Shiboken6 6.8.3 на условиях [GNU LGPL v3](LGPL-3.0.txt) вместе с [GNU GPL v3](GPL-3.0.txt). Copyright © The Qt Company Ltd. and contributors. Из пакета Qt выбраны Core, Gui, Widgets, SVG и подключаемые модули для интерфейса и изображений. Библиотеки поставлены как отдельные файлы без изменений кода.

Вы можете изучать, изменять и заменять эти библиотеки, а также исследовать программу для отладки своих изменений. Для замены закройте приложение, сохраните копию установки и в её каталоге `runtime/Lib/site-packages` замените PySide6 и shiboken6 совместимыми сборками для Python 3.12 x64. Библиотеки Qt и модули находятся в PySide6 и PySide6/plugins. Для собственных изменений можно собрать приложение заново из исходников.

* [Qt 6.8.3 со скриптами сборки](https://download.qt.io/archive/qt/6.8/6.8.3/single/qt-everywhere-src-6.8.3.tar.xz) и [отдельные модули](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/).
* [PySide6 и Shiboken6, исходники 6.8.3](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/pyside-setup-everywhere-src-6.8.3.tar.xz) и [репозиторий](https://github.com/pyside/pyside-setup/tree/v6.8.3).
* [Сведения об авторах и версиях компонентов Qt](qt/COPYRIGHTS.txt), [лицензии и уведомления](qt/). Перечень включает компоненты исходного дерева, часть которых активируется только при определённых параметрах сборки.
* [CPython 3.12.10](https://www.python.org/ftp/python/3.12.10/Python-3.12.10.tar.xz) · [Лицензия PSF и уведомления сборки Windows](Python-3.12.10.txt). В том числе [libffi](libffi.txt), [Expat](Expat.txt), [SQLite 3.49.1](https://sqlite.org/2025/sqlite-src-3490100.zip) (public domain) и [OpenSSL 3.0.16](https://github.com/openssl/openssl/tree/openssl-3.0.16) ([Apache-2.0](../Apache-2.0.txt)). Для распространяемых компонентов Microsoft Visual C++ действуют условия Microsoft Corporation, воспроизведённые в разделе Additional Conditions for this Windows binary build.

## Чтение PDF

* [PyMuPDF 1.25.5](https://github.com/pymupdf/PyMuPDF/tree/1.25.5) от Artifex Software, Inc. и участников проекта используется на условиях [GNU AGPL v3](../AGPL-3.0.txt) с сохранением [GNU GPL v3](GPL-3.0.txt) для отдельных модулей с такой пометкой.
* [MuPDF 1.25.6](https://github.com/ArtifexSoftware/mupdf/tree/1.25.6), Copyright © 2004–2024 Artifex Software, Inc., AGPL-3.0-or-later. [Архив исходников](https://mupdf.com/downloads/archive/mupdf-1.25.6-source.tar.gz). Для сборки из Git используйте тег 1.25.6 с [подмодулями указанной ревизии](https://github.com/ArtifexSoftware/mupdf/tree/1.25.6/thirdparty).
* В [каталоге mupdf](mupdf/) находятся уведомления для jbig2dec, MuJS, FreeType, Gumbo, HarfBuzz, JPEG, Little CMS, OpenJPEG, zlib, Tesseract, Leptonica и Extract. Для шрифтов действуют условия [Droid](MuPDF-Droid.txt), [Source Han Serif](MuPDF-Han.txt), [Noto](MuPDF-Noto.txt) и [URW](MuPDF-URW.txt). [Исходные файлы шрифтов](https://github.com/ArtifexSoftware/mupdf/tree/1.25.6/resources/fonts).

## Библиотеки для обработки документов и обмена данными

Версии и лицензии приводятся для файлов поставки. [Точные исходники пакетов Python](PYTHON_SOURCES.md) доступны для загрузки без регистрации.

| Компонент | Текст лицензии |
| --- | --- |
| cffi 2.1.1 | [MIT-0](cffi-2.1.1/LICENSE) |
| cryptography 44.0.3 | [Apache-2.0 или BSD-3-Clause](cryptography-44.0.3/), включает [OpenSSL 3.4.1](https://github.com/openssl/openssl/tree/openssl-3.4.1) под Apache-2.0 |
| et_xmlfile 2.0.0 | [MIT и дополнительные уведомления](et_xmlfile-2.0.0/) |
| lxml 6.1.3 | [BSD-3-Clause](lxml-6.1.3/LICENSE.txt), [лицензии отдельных компонентов](lxml-6.1.3/LICENSES.txt) и [ElementTree](ElementTree.txt) |
| openpyxl 3.1.5 | [MIT](openpyxl-3.1.5/LICENCE.rst) |
| Pillow 11.2.1 | [MIT-CMU и лицензии включённых библиотек](pillow-11.2.1/LICENSE) |
| pycparser 3.1 | [BSD-3-Clause](pycparser-3.1/LICENSE) |
| python-docx 1.1.2 | [MIT](python_docx-1.1.2/LICENSE) |
| typing_extensions 4.16.0 | [PSF-2.0](typing_extensions-4.16.0/LICENSE) |

В lxml для Windows используются libxml2 2.11.9, libxslt 1.1.45, zlib 1.3.2 и libiconv 1.17.1 ([GNU LGPL v2.1](LGPL-2.1.txt)). [Исходники и конфигурация lxml](https://github.com/lxml/lxml/tree/lxml-6.1.3) и [сборка зависимостей Windows](https://github.com/lxml/libxml2-win-binaries/tree/2026.05.17) доступны для пересборки. При замене статически связанной библиотеки соберите изменённую зависимость и lxml из указанных исходников, затем замените пакет lxml совместимым.

This software is based in part on the work of the Independent JPEG Group.

Portions of this software are copyright © 1996–2025 The FreeType Project (www.freetype.org). All rights reserved.
