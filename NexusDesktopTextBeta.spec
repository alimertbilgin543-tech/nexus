# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
import importlib.util

hiddenimports = []
hiddenimports += collect_submodules('nexus')
if importlib.util.find_spec('keyring') is not None:
    hiddenimports += collect_submodules('keyring')


legal_files = [(name, '.') for name in ('LICENSE', 'NOTICE', 'TEXT_BETA_NOTICES.md', 'beta-text.marker')]

a = Analysis(
    ['nexus_v2_clean.py'],
    pathex=[],
    binaries=[],
    datas=legal_files,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['torch', 'torchvision', 'torchaudio', 'transformers', 'av', 'matplotlib', 'onnxruntime', 'pytest', 'vosk', 'pygame', 'pyaudio', 'speech_recognition', 'edge_tts', 'ddgs', 'primp', 'duckduckgo_search', 'lxml'],
    noarchive=False,
    optimize=0,
)
# Use Windows system libraries and the separately installed official VC++ runtime.
def is_microsoft_runtime(entry: tuple) -> bool:
    name = entry[0].replace('\\', '/').rsplit('/', 1)[-1].lower()
    prefixes = ('api-ms-win-', 'vcruntime', 'msvcp', 'ucrtbase', 'concrt', 'vcomp', 'msvcr')
    return name.startswith(prefixes) and name.endswith('.dll')


def portable_entry(entry: tuple) -> bool:
    basename = entry[0].replace('\\', '/').rsplit('/', 1)[-1].lower()
    return not is_microsoft_runtime(entry) and basename != 'opengl32sw.dll'


a.binaries = [entry for entry in a.binaries if portable_entry(entry)]
a.datas = [entry for entry in a.datas if portable_entry(entry)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='NexusDesktop',
    icon='NexusDesktop.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    version='windows-version.txt',
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='NexusDesktop')
