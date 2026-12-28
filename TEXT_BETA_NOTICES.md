# Text beta third-party notices

Nexus Desktop project code is licensed GPL-3.0-only. Third-party components retain their applicable licenses and copyrights. The pinned environment includes build-only tools. The source and notice archive identifies the shipped and build components.

| Distribution | Version | Declared license | Primary source |
| --- | --- | --- | --- |
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types |
| anyio | 4.16.0 | MIT | https://anyio.readthedocs.io/en/latest/ |
| certifi | 2026.11.20 | MPL-2.0 | https://github.com/certifi/python-certifi |
| h11 | 0.16.0 | MIT | https://github.com/python-hyper/h11 |
| httpcore | 1.0.9 | BSD-3-Clause | https://www.encode.io/httpcore |
| httpx | 0.29.0 | BSD-3-Clause | https://github.com/encode/httpx/blob/master/CHANGELOG.md |
| idna | 3.22 | BSD-3-Clause | https://github.com/kjd/idna/blob/master/HISTORY.md |
| jaraco.classes | 3.4.0 | MIT License | https://github.com/jaraco/jaraco.classes |
| jaraco.context | 6.1.2 | MIT | https://github.com/jaraco/jaraco.context |
| jaraco.functools | 4.6.0 | MIT | https://github.com/jaraco/jaraco.functools |
| keyring | 25.7.0 | MIT | https://github.com/jaraco/keyring |
| more-itertools | 11.2.1 | MIT | https://more-itertools.readthedocs.io/en/stable/ |
| ollama | 0.6.5 | MIT | https://ollama.com |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | https://packaging.pypa.io/ |
| pydantic | 2.14.4 | MIT | https://github.com/pydantic/pydantic |
| pydantic_core | 2.50.5 | MIT | https://github.com/pydantic/pydantic |
| pyinstaller | 6.22.3 | GPL with PyInstaller bundling exception | https://pyinstaller.org |
| pypdf | 7.4.2 | BSD-3-Clause | https://github.com/py-pdf/pypdf/issues |
| PyQt6 | 6.12.1 | GPL-3.0-only | https://www.riverbankcomputing.com/software/pyqt/ |
| PyQt6-Qt6 | 6.12.1 | LGPL v3 | https://www.riverbankcomputing.com/software/pyqt/ |
| PyQt6_sip | 13.13.2 | BSD-2-Clause | https://github.com/Python-SIP/sip |
| pywin32-ctypes | 0.2.3 | BSD-3-Clause | https://github.com/enthought/pywin32-ctypes |
| setuptools | 84.2.1 | MIT | https://github.com/pypa/setuptools |
| typing-inspection | 0.4.5 | MIT | https://github.com/pydantic/typing-inspection |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions/issues |
| CPython | 3.13.2 | PSF-2.0 and embedded notices | https://docs.python.org/3.13/license.html |

## Native components

- Qt Base, SVG, Image Formats, and Translations 6.12.1 are available under their applicable GPL/LGPL terms and third-party notices. All shipped Qt code DLLs are compared against the official Qt Windows MSVC2022 packages. The application uses the Qt Widgets raster renderer. Mesa/opengl32sw.dll is excluded.
- PyQt6 6.12.1 is GPLv3; PyQt6 SIP retains its BSD license.
- CPython 3.13.2 and its bundled native dependencies use the Python license and third-party notices. The executable requires a separately installed official Microsoft Visual C++ v14 x64 runtime; no Microsoft runtime installer or DLLs are distributed.
- Pydantic Core is MIT-licensed and uses statically linked Rust crates. Its exact source release and locked crate sources and notices accompany the candidate. PyInstaller's bootloader, GPLv2 with the special exception, and packaging source are included in the source evidence.
- Model weights, Ollama itself, voice libraries and search-provider libraries are separate. The portable text beta does not ship Vosk, SDL/pygame, PyAudio, Edge-TTS, ddgs/primp, or Mesa.

## Replace an LGPL library

Close the portable application and extract the release ZIP to a writable folder. DLLs are in the _internal directory. Qt library DLLs are under _internal/PyQt6/Qt6/bin and plugins under _internal/PyQt6/Qt6/plugins. Build an ABI-compatible replacement from the corresponding Qt source archive using a supported Windows x64 MSVC compiler, or install another compatible Qt build. Back up the original library, replace the matching DLL, then restart Nexus. No signature lock is imposed on the replacement. To rebuild the application with your replacement libraries, use the pinned build requirements and the portable PyInstaller spec in the source archive. See README.md for commands.

The local candidate remains subject to the release verification report. Source delivery and license obligations must be fulfilled before public binary distribution.
