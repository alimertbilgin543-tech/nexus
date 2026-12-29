# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules
import importlib.util

hiddenimports = []
hiddenimports += collect_submodules('nexus')
if importlib.util.find_spec('keyring') is not None:
    hiddenimports += collect_submodules('keyring')


# Vosk loads its native library through CFFI, so module discovery alone misses it.
optional_binaries = collect_dynamic_libs('vosk') if importlib.util.find_spec('vosk') else []
legal_files = [(name, '.') for name in ('LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md')]

a = Analysis(
    ['nexus_v2_clean.py'],
    pathex=[],
    binaries=optional_binaries,
    datas=legal_files,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['torch', 'torchvision', 'torchaudio', 'transformers', 'av', 'matplotlib', 'onnxruntime', 'pytest'],
    noarchive=False,
    optimize=0,
)
# The Linux and macOS FLAC encoders cannot be used by this Windows build.
a.datas = [entry for entry in a.datas if entry[0].replace('\\', '/') not in {
    'speech_recognition/flac-linux-x86', 'speech_recognition/flac-linux-x86_64',
    'speech_recognition/flac-mac',
}]
# Use Windows system libraries and the separately installed official VC++ runtime.
def is_microsoft_runtime(entry: tuple) -> bool:
    name = entry[0].replace('\\', '/').rsplit('/', 1)[-1].lower()
    prefixes = ('api-ms-win-', 'vcruntime', 'msvcp', 'ucrtbase', 'concrt', 'vcomp', 'msvcr')
    return name.startswith(prefixes) and name.endswith('.dll')


a.binaries = [entry for entry in a.binaries if not is_microsoft_runtime(entry)]
a.datas = [entry for entry in a.datas if not is_microsoft_runtime(entry)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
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
