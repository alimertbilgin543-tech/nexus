from __future__ import annotations

import base64
import ctypes
import os
import re
import subprocess
import threading
import time
import unicodedata
from ctypes import wintypes

from nexus.core.labels import formatted, label, message
from nexus.tools.registry import Tool, ToolContext, register_tool


class PowerShellRunner:
    """
    Komutları çalıştırmadan önce kara liste ve risk analizinden geçirir.
    Döndürülen tuple: (çalıştırılabilir, mesaj, yüksek_risk)
    """

    _BLOCKED: list[tuple[str, str]] = [
        (r"\b(iex|invoke-expression|invoke-command|icm)\b",
         "ENGELLENDİ — Dolaylı/doğrudan script çalıştırma kalıbı."),
        (r"\b(net\.webclient|downloadstring|downloadfile|openread)\b",
         "ENGELLENDİ — Riskli .NET ağ/dosya erişimi."),
        (r"\[convert\]\s*::\s*frombase64(?:string)?\b",
         "ENGELLENDİ — Base64 ile gizlenmiş komut/içerik çözme girişimi."),
        (r"\badd-type\b",
         "ENGELLENDİ — Dinamik .NET türü/assembly yükleme girişimi."),
        (r"\[reflection\.assembly\]\s*::\s*load\b|\breflection\.emit\b",
         "ENGELLENDİ — Reflection ile dinamik kod yükleme/üretme girişimi."),
        (r"\[?scriptblock\]?\s*::\s*create|\binvoke-scriptblock\b",
         "ENGELLENDİ — Dinamik PowerShell script bloğu çalıştırma girişimi."),
        (r"\bstart-bitstransfer\b",
         "ENGELLENDİ — BITS üzerinden dosya indirme girişimi."),
        (r"\bset-executionpolicy\b|(?<![\w-])-executionpolicy\s*(?:bypass|unrestricted)(?!\w)",
         "ENGELLENDİ — PowerShell yürütme politikasını gevşetme girişimi."),
        (r"(?<![\w-])-(?:encodedcommand|enc)(?!\w)",
         "ENGELLENDİ — Kodlanmış PowerShell komutu çalıştırma girişimi."),
        (r"\bnew-object\s+(?:system\.)?net\.webclient\b|\b(?:system\.)?net\.webclient\b",
         "ENGELLENDİ — .NET WebClient ile ağ erişimi/indirme girişimi."),
        (r"\bstart-process\b",
         "ENGELLENDİ — Harici süreç başlatma girişimi."),
        (r"\[\s*char\s*\](?:0x0*69|105).{0,40}\[\s*char\s*\](?:0x0*65|101).{0,40}\[\s*char\s*\](?:0x0*78|120)",
         "ENGELLENDİ — Karakter kodlarıyla komut gizleme girişimi."),
        (r"\b(certutil|bitsadmin|mshta|regsvr32|rundll32)\b",
         "ENGELLENDİ — Riskli sistem yürütme/indirme aracı."),
        (r"\b(set-mppreference|disable-realtimeprotection|windefend)\b",
         "ENGELLENDİ — Windows güvenlik ayarı değiştirme girişimi."),
    ]

    _HIGH_RISK: list[str] = [
        r"\b(set-netfirewallprofile|new-netfirewallrule|remove-netfirewallrule)\b",
        r"\b(stop-service|restart-service|set-service)\b",
        r"\b(remove-item|format-volume|clear-disk|diskpart)\b",
        r"\b(netsh|stop-process|shutdown|restart-computer|stop-computer)\b",
        r"\b(reg\s+(add|delete)|remove-itemproperty|set-itemproperty)\b",
    ]

    _READ_ONLY_PREFIXES: tuple[str, ...] = (
        "get-", "test-", "measure-", "select-", "where-", "format-",
    )
    _KNOWN_MODIFYING_PREFIXES: tuple[str, ...] = (
        "add-", "clear-", "copy-", "disable-", "enable-", "install-",
        "move-", "new-", "register-", "remove-", "rename-", "restart-",
        "set-", "start-", "stop-", "uninstall-", "unregister-", "update-",
    )

    @staticmethod
    def is_elevated() -> bool:
        """Detect an elevated Windows token; do not run user scripts as admin."""
        if os.name != "nt":
            return False
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            # Fail closed if Windows cannot report the token's elevation state.
            return True

    @staticmethod
    def _create_process_job(process: subprocess.Popen[str]) -> wintypes.HANDLE:
        """Contain descendants in a kill-on-close Windows Job Object."""
        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )]

        class BasicLimitInformation(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class ExtendedLimitInformation(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimitInformation),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "Windows Job Object oluşturulamadı")

        information = ExtendedLimitInformation()
        information.BasicLimitInformation.LimitFlags = 0x2000 | 0x8  # kill-on-close, max process count
        information.BasicLimitInformation.ActiveProcessLimit = 16
        configured = kernel32.SetInformationJobObject(
            handle, 9, ctypes.byref(information), ctypes.sizeof(information),
        )
        assigned = configured and kernel32.AssignProcessToJobObject(
            handle, wintypes.HANDLE(int(process._handle)),
        )
        if not assigned:
            error = ctypes.get_last_error()
            kernel32.CloseHandle(handle)
            raise OSError(error, "PowerShell süreci Job Object sınırına alınamadı")
        return handle

    @staticmethod
    def _stop_process_tree(process: subprocess.Popen[str], job: wintypes.HANDLE | None) -> None:
        if job:
            try:
                ctypes.windll.kernel32.TerminateJobObject(job, 1)
            except OSError:
                pass
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                except OSError:
                    pass

    @staticmethod
    def _split_command_chain(script: str) -> list[str]:
        """Split pipes and semicolons outside quoted strings."""
        parts: list[str] = []
        current: list[str] = []
        quote: str | None = None
        escaped = False
        for char in script:
            if escaped:
                current.append(char)
                escaped = False
                continue
            if char == "`":
                current.append(char)
                escaped = True
                continue
            if quote is not None:
                current.append(char)
                if char == quote:
                    quote = None
                continue
            if char in {"'", '"'}:
                quote = char
                current.append(char)
            elif char in {";", "|", "\n", "\r"}:
                segment = "".join(current).strip()
                if segment:
                    parts.append(segment)
                current.clear()
            else:
                current.append(char)
        tail = "".join(current).strip()
        if tail:
            parts.append(tail)
        return parts

    @classmethod
    def analyze(cls, script: str) -> tuple[bool, str, bool]:
        if not isinstance(script, str) or not script.strip() or "\x00" in script:
            return False, "ENGELLENDİ — Boş veya geçersiz komut.", False
        source = unicodedata.normalize("NFKC", str(script)).casefold()
        original = "".join(char for char in source if unicodedata.category(char) != "Cf")
        normalized = re.sub(r"""[\s'"`+$()]""", "", original)
        candidates = (original, normalized)

        # Boşluk ve ayraçlar kaldırılınca komut, sonraki argümana bitişebilir.
        # IEX ve kısa kodlu çalıştırma anahtarlarını normalize edilmiş metinde
        # önek olarak da yakala.
        if re.search(r"iex|invoke-expression|invoke-command", normalized):
            return False, "ENGELLENDİ — Dolaylı/doğrudan script çalıştırma kalıbı.", False
        if re.search(r"-(?:encodedcommand|enc)", normalized):
            return False, "ENGELLENDİ — Kodlanmış PowerShell komutu çalıştırma girişimi.", False
        if re.search(r"-executionpolicy(?:bypass|unrestricted)", normalized):
            return False, "ENGELLENDİ — PowerShell yürütme politikasını gevşetme girişimi.", False

        for candidate in candidates:
            for pattern, reason in cls._BLOCKED:
                if re.search(pattern, candidate):
                    return False, reason, False

            if re.search(r"\b(remove-item|ri|del|erase)\b", candidate) and re.search(
                r"(c:\\windows|system32|\$env:windir|c:\\program files)", candidate
            ):
                return False, "ENGELLENDİ — Kritik sistem dizininde silme girişimi.", False

            if re.search(r"\b(invoke-webrequest|iwr|invoke-restmethod|irm)\b", candidate) and re.search(
                r"\.(exe|bat|cmd|ps1|vbs|scr|msi|zip)\b", candidate
            ):
                return False, "ENGELLENDİ — Yürütülebilir dosya indirme kalıbı.", False

        high_risk = False
        for segment in cls._split_command_chain(original):
            command_source = segment.strip()
            # PowerShell call/operator prefixes do not change the command's risk.
            command_source = re.sub(r"^[\s.&]+", "", command_source)
            match = re.search(r"([a-z][\w-]*)(?=\s|$)", command_source)
            command_name = match.group(1) if match else ""
            command_normalized = re.sub(r"""[\s'"`+$()]""", "", command_source)
            # Check each command independently so a benign first pipeline stage
            # cannot lower the risk of a later modifying stage.
            for candidate in (command_source, command_normalized):
                for pattern in cls._HIGH_RISK:
                    if re.search(pattern, candidate):
                        high_risk = True
            cmdlet_names = re.findall(r"\b[a-z]+-[a-z]+\b", command_source)
            if any(not name.startswith(cls._READ_ONLY_PREFIXES) for name in cmdlet_names):
                high_risk = True
            if command_name and not command_name.startswith(cls._READ_ONLY_PREFIXES):
                high_risk = True

            outside_quotes = cls._outside_quoted_text(command_source)
            if re.search(r"[{}]", outside_quotes):
                high_risk = True
            if ">" in outside_quotes:
                high_risk = True

        if high_risk:
            return True, "⚠️  YÜKSEK RİSKLİ — Komut bilinen salt okunur izin listesinde değil veya değişiklik yapabilir.", True
        return True, "🔒  Salt okunur komut; standart onay gerekir.", False

    @staticmethod
    def _outside_quoted_text(text: str) -> str:
        """Mask quoted text so braces and greater-than signs inside strings are data."""
        result: list[str] = []
        quote: str | None = None
        escaped = False
        for char in text:
            if escaped:
                result.append(" ")
                escaped = False
                continue
            if char == "`":
                result.append(" ")
                escaped = True
                continue
            if quote is not None:
                result.append(" ")
                if char == quote:
                    quote = None
                continue
            if char in {"'", '"'}:
                quote = char
                result.append(" ")
            else:
                result.append(char)
        return "".join(result)

    @classmethod
    def run(
        cls, script: str, timeout: int = 25,
        pre_analyzed: tuple[bool, str, bool] | None = None,
        cancel_event: threading.Event | None = None,
        working_directory: str | None = None,
    ) -> str:
        if os.name != "nt":
            return "HATA: PowerShell komutları bu sürümde yalnızca Windows'ta çalıştırılabilir."
        if cls.is_elevated():
            return "HATA: Nexus yönetici yetkisiyle çalışıyor. Güvenlik için PowerShell engellendi; uygulamayı standart kullanıcı olarak yeniden başlatın."
        allowed, reason, _ = pre_analyzed if pre_analyzed is not None else cls.analyze(script)
        if not allowed:
            return f"[GÜVENLİK FİLTRESİ]\n{reason}"
        if not script.strip():
            return "HATA: Boş komut çalıştırılamaz."
        if cancel_event is not None and cancel_event.is_set():
            return "İşlem iptal edildi; PowerShell süreci başlatılmadı."
        cwd = os.path.abspath(working_directory or os.getcwd())
        if not os.path.isdir(cwd):
            return f"HATA: PowerShell çalışma dizini bulunamadı: {cwd}"
        process: subprocess.Popen[str] | None = None
        job: wintypes.HANDLE | None = None
        try:
            wrapped_script = (
                "$ProgressPreference='SilentlyContinue'; "
                "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
                "$OutputEncoding = [Console]::OutputEncoding; "
                + script
            )
            encoded = base64.b64encode(wrapped_script.encode("utf-16le")).decode("ascii")
            process = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace",
                cwd=cwd,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW,
            )
            job = cls._create_process_job(process)
            deadline = time.monotonic() + max(1, timeout)
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    cls._stop_process_tree(process, job)
                    return "İşlem iptal edildi; PowerShell süreci ve alt süreçleri durduruldu."
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    cls._stop_process_tree(process, job)
                    return f"HATA: Komut {timeout} saniyede tamamlanamadı (timeout); süreç ağacı durduruldu."
                try:
                    stdout, stderr = process.communicate(timeout=min(0.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            proc = process
            status = "BAŞARILI" if proc.returncode == 0 else "BAŞARISIZ"
            parts  = [f"[ÇIKIŞ KODU: {proc.returncode}]  [DURUM: {status}]"]
            if stdout.strip():
                parts.append(f"[ÇIKTI]\n{stdout.strip()}")
            if stderr.strip():
                parts.append(f"[STDERR]\n{stderr.strip()}")
            return "\n".join(parts)
        except subprocess.TimeoutExpired:
            return f"HATA: Komut {timeout} saniyede tamamlanamadı (timeout)."
        except FileNotFoundError:
            return "HATA: powershell.exe bulunamadı — bu özellik yalnızca Windows'ta çalışır."
        except OSError as exc:
            if process is not None:
                cls._stop_process_tree(process, job)
            return f"HATA: PowerShell için işletim sistemi süreç sınırı kurulamadı: {exc}"
        except Exception as exc:
            return f"HATA: {exc}"
        finally:
            if job:
                ctypes.windll.kernel32.CloseHandle(job)


@register_tool
class PowerShellTool(Tool):
    name = "sistem_komutu_calistir"
    description = "Güvenlik analizinden geçirilen Windows PowerShell komutunu onayla çalıştırır."
    intents = frozenset({"SYSTEM_COMMAND"})
    requires_approval = True
    parameters = {
        "type": "object", "properties": {
            "komut": {"type": "string", "description": "Çalıştırılacak PowerShell komutu."},
        }, "required": ["komut"],
    }

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object:
        return PowerShellRunner.analyze(str(arguments.get("komut", "")))

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        if os.name != "nt":
            return "HATA: PowerShell komutları yalnızca Windows'ta çalıştırılabilir."
        if PowerShellRunner.is_elevated():
            return "HATA: Nexus yönetici yetkisiyle çalışıyor; PowerShell kullanıcı komutları güvenlik için engellendi."
        if not str(arguments.get("komut", "")).strip():
            return "HATA: Boş komut."
        if isinstance(prepared, tuple) and not prepared[0]:
            return f"[GÜVENLİK FİLTRESİ]\n{prepared[1]}"
        return None

    def needs_approval(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> bool:
        return isinstance(prepared, tuple) and bool(prepared[0])

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        command = str(arguments.get("komut", "")).strip()
        allowed, reason, high_risk = prepared if isinstance(prepared, tuple) else (False, label('Analiz yok', getattr(context.config, "LANGUAGE", "tr")), True)
        title = label('⛔  YÜKSEK RİSK UYARISI' if high_risk else "🔒  POWERSHELL ONAYI", getattr(context.config, "LANGUAGE", "tr"))
        working_directory = os.path.abspath(os.getcwd())
        prompt = (
            formatted("Yapılacak işlem: Windows PowerShell komutunu çalıştırma\nUygulama yöntemi: Güvenlik analizinden geçirilen komut PowerShell'de bir kez çalıştırılır; süre sınırı {1} saniyedir. İşlem yükseltilmiş yetkiyle açılmaz; Windows Job Object iptal ve zaman aşımında alt süreçleri birlikte durdurur.\nÇalışma dizini: {3}\nRisk değerlendirmesi: {5}\n\nÇalıştırılacak komut:\n{7}\n\nKomutun etkileri yukarıdaki içeriğe bağlıdır. Çalıştırılmasını onaylıyor musunuz?", getattr(context.config, "LANGUAGE", "tr"), {'1': f'{context.config.POWERSHELL_TIMEOUT}', '3': f'{working_directory}', '5': message(reason, getattr(context.config, 'LANGUAGE', 'tr')), '7': f'{command}'})
        )
        return title, prompt

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        command = str(arguments.get("komut", "")).strip()
        analysis = prepared if isinstance(prepared, tuple) else None
        return PowerShellRunner.run(
            command, context.config.POWERSHELL_TIMEOUT,
            pre_analyzed=analysis,
            cancel_event=context.cancel_event,
            working_directory=os.path.abspath(os.getcwd()),
        )

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        folded = result.casefold()
        if "iptal edildi" in folded:
            return "⚙️ PowerShell komutu iptal edildi"
        if folded.startswith("hata") or "güvenlik filtresi" in folded:
            return "⚠️ PowerShell komutu çalıştırılamadı"
        return "⚙️ PowerShell komutu çalıştırıldı"
