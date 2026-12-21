from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shutil
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from nexus.core.labels import formatted, label
from nexus.storage.db import Database
from nexus.storage.repositories import Repository
from nexus.tools.registry import Tool, ToolContext, register_tool


class FileService:
    """Path-safe file operations used by the registered file tools."""
    _READ_LIMIT_CHARS = 25_000
    _UNDO_MAX_FILE_BYTES = 10 * 1024 * 1024
    _UNDO_MAX_RECORDS = 200
    _UNDO_MAX_BACKUP_BYTES = 500 * 1024 * 1024

    @staticmethod
    def _canonical_path(path: Path) -> Path | None:
        """Resolve links and, on Windows, expand an existing 8.3 path prefix."""
        try:
            resolved = path.resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            return None
        if os.name != "nt":
            return resolved
        try:
            import ctypes
            from ctypes import wintypes

            api = ctypes.WinDLL("kernel32", use_last_error=True).GetLongPathNameW
            api.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
            api.restype = wintypes.DWORD
            suffix: list[str] = []
            existing = resolved
            while not existing.exists() and existing.parent != existing:
                suffix.insert(0, existing.name)
                existing = existing.parent
            buffer = ctypes.create_unicode_buffer(32768)
            length = api(str(existing), buffer, len(buffer))
            if length == 0 or length >= len(buffer):
                return resolved
            canonical = buffer.value
            if canonical.startswith("\\\\?\\UNC\\"):
                canonical = "\\\\" + canonical[8:]
            elif canonical.startswith("\\\\?\\"):
                canonical = canonical[4:]
            return Path(canonical).joinpath(*suffix).resolve(strict=False)
        except (AttributeError, OSError, RuntimeError, ValueError):
            return resolved

    @staticmethod
    def resolve_user_path(
        filepath: str, allowed_roots: Sequence[str] | None = None,
    ) -> str | None:
        """Resolve a path and allow it only beneath an explicitly permitted folder."""
        try:
            if filepath is None or "\x00" in str(filepath):
                return None
            requested = os.path.expandvars(os.path.expanduser(str(filepath).strip().strip('"')))
            if not requested.strip() or "\x00" in requested:
                return None
            home = Path.home()
            roots_source = [str(home)] if allowed_roots is None else list(allowed_roots)
            roots = [
                FileService._canonical_path(Path(os.path.expandvars(os.path.expanduser(root))))
                for root in roots_source if str(root).strip()
            ]
            roots = [root for root in roots if root is not None and root.is_dir()]
            if not roots:
                return None

            candidate = Path(requested)
            if not candidate.is_absolute():
                normalized = requested.replace("\\", os.sep).replace("/", os.sep)
                first_part = Path(normalized).parts[0] if Path(normalized).parts else ""
                if first_part.casefold() in {"desktop", "documents", "belgelerim"}:
                    candidate = home / normalized
                else:
                    candidate = roots[0] / normalized
            full = FileService._canonical_path(candidate)
            if full is None:
                return None
            for root in roots:
                try:
                    common = os.path.commonpath((str(root), str(full)))
                except ValueError:
                    continue
                if os.path.normcase(os.path.normpath(common)) == os.path.normcase(
                    os.path.normpath(str(root))
                ):
                    return str(full)
            # commonpath() prevents sibling-prefix matches such as work/work2.
            return None
        except (OSError, RuntimeError, TypeError, ValueError):
            return None

    @staticmethod
    def path_is_safe(filepath: str, allowed_roots: Sequence[str] | None = None) -> bool:
        """Check whether a path resolves beneath one of the permitted folders."""
        return FileService.resolve_user_path(filepath, allowed_roots) is not None

    @staticmethod
    def _is_sensitive_path(path: str) -> bool:
        """Kimlik bilgisi veya uygulama sırrı barındırabilecek yolları işaretler."""
        try:
            expanded = os.path.expandvars(os.path.expanduser(str(path).strip().strip('"')))
            normalized = os.path.realpath(os.path.abspath(expanded)).replace("\\", "/").casefold()
        except (OSError, TypeError, ValueError):
            normalized = str(path).replace("\\", "/").casefold()

        parts = [part for part in normalized.split("/") if part]
        sensitive_names = {
            ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".netrc", ".git-credentials",
        }
        if any(part in sensitive_names for part in parts):
            return True
        if any(part == ".env" or part.startswith(".env.") for part in parts):
            return True
        if any(parts[index:index + 2] == [".config", "gcloud"] for index in range(len(parts) - 1)):
            return True

        sensitive_terms = ("credential", "token", "cookie")
        for index in range(len(parts) - 1):
            if parts[index:index + 2] != ["appdata", "roaming"]:
                continue
            if index + 2 == len(parts) or any(
                term in part for part in parts[index + 2:] for term in sensitive_terms
            ):
                return True
        return False

    @staticmethod
    def _hash_file(filepath: str) -> str:
        digest = hashlib.sha256()
        with open(filepath, "rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _remove_pruned_backups(paths: list[str]) -> None:
        for path in paths:
            try:
                os.remove(path)
            except FileNotFoundError:
                continue
            except OSError:
                continue

    @staticmethod
    def _undo_backup_path(undo_directory: str, target: str, previous_sha256: str) -> str:
        timestamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
        filename = os.path.basename(target) or "dosya"
        return os.path.join(undo_directory, f"{timestamp}_{previous_sha256[:8]}_{filename}")

    @staticmethod
    def write_file(
        filepath: str,
        content: str,
        *,
        database: Database | None = None,
        undo_directory: str | None = None,
        tool_name: str = "dosya_yaz",
        expected_sha256: str | None = None,
        batch_id: str | None = None,
        language: str = "tr",
        allowed_roots: Sequence[str] | None = None,
    ) -> str:
        full = FileService.resolve_user_path(filepath, allowed_roots)
        if full is None:
            return "HATA: Dosya yolu izinli çalışma alanlarının dışında veya henüz klasör izni tanımlanmadı."
        if expected_sha256 is not None and (full != filepath or not os.path.isfile(full)):
            return "HATA: Onay sırasında hedef dosya değişti; güvenlik için geri alma durduruldu."
        backup_path: str | None = None
        record_id: int | None = None
        restore_path = ""
        repository = Repository(database) if database is not None else None
        created = not os.path.exists(full)
        if expected_sha256 is not None and created:
            return "HATA: Yalnızca normal dosyalar güncellenebilir."
        backup_skipped = False
        backup_size = 0
        previous_sha256: str | None = None
        replaced = False
        new_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
        try:
            parent = os.path.dirname(full)
            if parent:
                os.makedirs(parent, exist_ok=True)

            if not created:
                if not os.path.isfile(full):
                    return "HATA: Yalnızca normal dosyalar güncellenebilir."
                backup_size = os.path.getsize(full)
                previous_sha256 = FileService._hash_file(full)
                if expected_sha256 is not None and (
                    previous_sha256 != expected_sha256 or backup_size > FileService._UNDO_MAX_FILE_BYTES
                ):
                    return "HATA: Dosya yedeklenirken içerik değişti; yazma işlemi iptal edildi."
                if backup_size > FileService._UNDO_MAX_FILE_BYTES:
                    backup_skipped = True
                    backup_size = 0
                else:
                    undo_root = (
                        os.path.abspath(os.path.expanduser(undo_directory))
                        if undo_directory else
                        os.path.join(os.path.dirname(database.path), "undo")
                        if database is not None else ""
                    )
                    if undo_root:
                        os.makedirs(undo_root, exist_ok=True)
                        backup_path = FileService._undo_backup_path(
                            undo_root, full, previous_sha256,
                        )
                        shutil.copy2(full, backup_path)
                        if FileService._hash_file(backup_path) != previous_sha256:
                            os.remove(backup_path)
                            return "HATA: Dosya yedeklenirken içerik değişti; yazma işlemi iptal edildi."
                        backup_size = os.path.getsize(backup_path)

            if repository is not None:
                record_id = repository.add_undo_record(
                    tool_name,
                    full,
                    backup_path,
                    previous_sha256,
                    new_sha256,
                    created=created,
                    backup_skipped=backup_skipped,
                    backup_size=backup_size, batch_id=batch_id,
                )
            temporary_path = ""
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", newline="", delete=False, dir=parent,
                    prefix=".nexus-write-", suffix=".tmp",
                ) as fh:
                    temporary_path = fh.name
                    fh.write(content)
                    fh.flush()
                    os.fsync(fh.fileno())
                if not created:
                    shutil.copystat(full, temporary_path)
                if FileService._hash_file(temporary_path) != new_sha256:
                    raise OSError("Geçici dosyanın özeti beklenen içerikle eşleşmedi.")
                if created:
                    if os.path.lexists(full):
                        raise OSError("Hedef dosya yazma sırasında başka bir işlem tarafından oluşturuldu.")
                elif (FileService.resolve_user_path(full, allowed_roots) != full
                      or FileService._hash_file(full) != previous_sha256):
                    raise OSError("Hedef dosya yazma hazırlanırken değişti; üzerine yazılmadı.")
                os.replace(temporary_path, full)
                replaced = True
                temporary_path = ""
            finally:
                if temporary_path and os.path.exists(temporary_path):
                    os.remove(temporary_path)

            verb = "güncellendi" if not created else "oluşturuldu"
            message = formatted("✅  Dosya {1}: {3}", language, {"1": label(verb, language), "3": full})
            if repository is not None and record_id is not None:
                if created:
                    message += label("\n↶ Bu dosya geri alınabilir (geri almada dosya silinir).", language)
                elif backup_skipped:
                    message += label("\n⚠️ Önceki dosya 10 MB sınırını aştığı için geri alma yedeği alınmadı.", language)
                else:
                    message += label("\n↶ Önceki sürüm için geri alma kaydı oluşturuldu.", language)
                pruned_paths = repository.prune_undo_records(
                    FileService._UNDO_MAX_RECORDS,
                    FileService._UNDO_MAX_BACKUP_BYTES,
                )
                FileService._remove_pruned_backups(pruned_paths)
            executable_extensions = {
                ".exe", ".com", ".dll", ".so", ".dylib", ".msi", ".scr", ".jar",
                ".ps1", ".psm1", ".bat", ".cmd", ".sh", ".bash", ".zsh", ".command",
                ".py", ".pyw", ".vbs", ".wsf", ".hta", ".js", ".mjs", ".cjs",
                ".pl", ".rb", ".desktop",
            }
            extension = os.path.splitext(full)[1].casefold()
            has_shebang = content.lstrip().startswith("#!")
            with open(full, "rb") as fh:
                file_signature = fh.read(4)
            executable_signatures = {
                b"MZ", b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
                b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
            }
            is_executable = (
                extension in executable_extensions or has_shebang
                or file_signature[:2] == b"MZ" or file_signature in executable_signatures
            )
            if os.name != "nt" and os.access(full, os.X_OK):
                is_executable = True
            if is_executable:
                message += label("\n⚠️ Bu dosya çalıştırılabilir bir betik/dosya olabilir; Nexus dosyayı otomatik çalıştırmaz.", language)
            return message
        except (OSError, ValueError) as exc:
            # A batch handles late failures as a group. Keep the verified backup
            # and undo row so an intervening external edit cannot be overwritten.
            if batch_id and replaced:
                return f"Dosya yazma hatası: {exc}"
            if repository is not None and record_id is not None:
                repository.delete_undo_record(record_id)
            try:
                current_matches_write = replaced and (
                    os.path.isfile(full) and FileService._hash_file(full) == new_sha256
                )
                if created and current_matches_write:
                    os.remove(full)
                elif not created and backup_path and current_matches_write:
                    parent = os.path.dirname(full)
                    with tempfile.NamedTemporaryFile(
                        mode="wb", delete=False, dir=parent,
                        prefix=".nexus-restore-", suffix=".tmp",
                    ) as temporary:
                        restore_path = temporary.name
                        with open(backup_path, "rb") as source:
                            shutil.copyfileobj(source, temporary, length=1024 * 1024)
                        temporary.flush()
                        os.fsync(temporary.fileno())
                    shutil.copystat(backup_path, restore_path)
                    os.replace(restore_path, full)
                    restore_path = ""
            except OSError:
                pass
            if restore_path and os.path.exists(restore_path):
                try:
                    os.remove(restore_path)
                except OSError:
                    pass
            if backup_path:
                try:
                    os.remove(backup_path)
                except OSError:
                    pass
            return f"Dosya yazma hatası: {exc}"

    @staticmethod
    def undo_record(
        database: Database,
        record: dict[str, object],
        expected_current_sha256: str | None,
        allowed_roots: Sequence[str] | None = None,
    ) -> str:
        target = FileService.resolve_user_path(
            str(record.get("target_path", "")), allowed_roots,
        )
        if target is None or (record.get("batch_id") and target != record.get("target_path")):
            return "HATA: Geri alma hedefi izinli çalışma alanlarının dışında."
        temporary_path = ""
        try:
            if os.path.lexists(target) and not os.path.isfile(target):
                return "HATA: Geri alma hedefi normal bir dosya değil; kayıt değiştirilmedi."
            current_sha256 = FileService._hash_file(target) if os.path.isfile(target) else None
            if current_sha256 != expected_current_sha256:
                return "HATA: Onay penceresinden sonra hedef dosya değişti; güvenlik için geri alma durduruldu."
            if bool(record.get("created")):
                if current_sha256 is None:
                    action = "oluşturulan dosya zaten silinmiş"
                else:
                    os.remove(target)
                    action = "oluşturulan dosya silindi"
            else:
                backup_path = str(record.get("backup_path") or "")
                previous_sha256 = str(record.get("previous_sha256") or "")
                if not backup_path or not os.path.isfile(backup_path):
                    return "HATA: Geri alma yedeği bulunamadı; hedef dosya değiştirilmedi."
                if FileService._hash_file(backup_path) != previous_sha256:
                    return "HATA: Geri alma yedeğinin özeti uyuşmuyor; hedef dosya değiştirilmedi."
                parent = os.path.dirname(target)
                with tempfile.NamedTemporaryFile(
                    mode="wb", delete=False, dir=parent,
                    prefix=".nexus-undo-", suffix=".tmp",
                ) as temporary:
                    temporary_path = temporary.name
                    with open(backup_path, "rb") as source:
                        shutil.copyfileobj(source, temporary, length=1024 * 1024)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                shutil.copystat(backup_path, temporary_path)
                if FileService._hash_file(temporary_path) != previous_sha256:
                    raise OSError("Geri alma yedeği değişti.")
                if FileService.resolve_user_path(target, allowed_roots) != target:
                    raise OSError("Hedef dosya değişti.")
                latest_sha256 = FileService._hash_file(target) if os.path.isfile(target) else None
                if latest_sha256 != expected_current_sha256:
                    raise OSError("Onay sırasında hedef dosya değişti; güvenlik için geri alma durduruldu.")
                os.replace(temporary_path, target)
                temporary_path = ""
                action = "önceki dosya sürümü geri yüklendi"

            repository = Repository(database)
            if not repository.mark_undo_applied(int(record["id"])):
                return "HATA: Dosya geri alındı ancak kayıt durumu güncellenemedi."
            if record.get("backup_path"):
                try:
                    os.remove(str(record["backup_path"]))
                except OSError:
                    pass
            return f"✅ Dosya geri alındı: {action} — {target}"
        except (OSError, KeyError, TypeError, ValueError) as exc:
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass
            return f"Dosya geri alma hatası: {exc}"

    @staticmethod
    def read_file(filepath: str, allowed_roots: Sequence[str] | None = None) -> str:
        full = FileService.resolve_user_path(filepath, allowed_roots)
        if full is None:
            return "HATA: Dosya yolu izinli çalışma alanlarının dışında veya henüz klasör izni tanımlanmadı."
        try:
            if not os.path.isfile(full):
                return "HATA: Dosya bulunamadı veya normal bir dosya değil."
            with open(full, encoding="utf-8", errors="replace") as fh:
                data = fh.read(FileService._READ_LIMIT_CHARS + 1)
            truncated = len(data) > FileService._READ_LIMIT_CHARS
            if truncated:
                data = data[:FileService._READ_LIMIT_CHARS]
            notice = (
                f"\n\n⚠️ Dosya çok uzun; ilk {FileService._READ_LIMIT_CHARS:,} karakter gösterildi."
                if truncated else ""
            )
            return f"📄  İçerik — {full}:\n\n{data}{notice}"
        except (OSError, ValueError) as exc:
            return f"Dosya okuma hatası: {exc}"


class _FileTool(Tool):
    requires_approval = True

    @staticmethod
    def _path(arguments: dict[str, object]) -> str:
        return str(arguments.get("filepath", "")).strip()

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object | None:
        return FileService.resolve_user_path(
            self._path(arguments), context.config.ALLOWED_ROOTS,
        )

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        if not self._path(arguments):
            return "HATA: Dosya yolu boş. Dosyanın yolunu belirtin."
        if not isinstance(prepared, str):
            return "HATA: Yol izinli çalışma alanlarının dışında veya henüz klasör izni tanımlanmadı."
        return None

    def preflight_audit_result(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
        error: str,
    ) -> str:
        if self._path(arguments) and not isinstance(prepared, str):
            return "reddedildi"
        return super().preflight_audit_result(context, arguments, prepared, error)

    def needs_approval(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> bool:
        return isinstance(prepared, str)

    @staticmethod
    def _sensitive_warning(path: str) -> str:
        return "⚠️ HASSAS DOSYA\n\n" if FileService._is_sensitive_path(path) else ""

    @staticmethod
    def _display_path(path: str) -> str:
        resolved = FileService.resolve_user_path(path)
        if resolved is None:
            return os.path.basename(path.rstrip("/\\")) or "belirtilen dosya"
        home = os.path.realpath(os.path.expanduser("~"))
        try:
            relative = os.path.relpath(resolved, home)
            parts = relative.split(os.sep)
            if parts and parts[0].casefold() == "desktop":
                return "Masaüstü/" + "/".join(parts[1:])
            return relative.replace(os.sep, "/")
        except (OSError, ValueError):
            return os.path.basename(path.rstrip("/\\")) or path


@register_tool
class FileReadTool(_FileTool):
    name = "dosya_oku"
    description = "İzinli çalışma alanındaki dosyayı onaydan sonra okur."
    intents = frozenset({"FILE_OPS"})
    parameters = {
        "type": "object", "properties": {
            "filepath": {"type": "string", "description": "Dosya yolu."},
        }, "required": ["filepath"],
    }

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        path = str(prepared or self._path(arguments))
        warning = self._sensitive_warning(path)
        title = "⚠️ HASSAS DOSYA — 📂 DOSYA OKUMA ONAYI" if warning else "📂  DOSYA OKUMA ONAYI"
        prompt = (
            formatted('{0}Yapılacak işlem: Dosya içeriğini okuma\nUygulama yöntemi: Dosya UTF-8 olarak okunacak; bozuk karakterler değiştirme işaretiyle gösterilecek. En fazla {2} karakter alınır; daha uzun dosyalarda yalnızca baş kısmı kullanılır.\nOkunan içerik bu isteği yanıtlaması için modele aktarılır.\nHedef dosya: {4}', getattr(context.config, "LANGUAGE", "tr"), {'0': label(warning, getattr(context.config, 'LANGUAGE', 'tr')), '2': f'{FileService._READ_LIMIT_CHARS:,}', '4': f'{path}'})
        )
        return label(title, getattr(context.config, "LANGUAGE", "tr")), prompt

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        return FileService.read_file(
            str(prepared or self._path(arguments)), context.config.ALLOWED_ROOTS,
        )

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        path = self._display_path(self._path(arguments)) if self._path(arguments) else "belirtilen dosya"
        if "iptal edildi" in result.casefold():
            return f"📄 Dosya okuma iptal edildi: {path}"
        if result.startswith("HATA") or "dosya okuma hatası" in result.casefold():
            return f"⚠️ Dosya okunamadı: {path}"
        return f"📄 Dosya okundu: {path}"


@register_tool
class FileWriteTool(_FileTool):
    name = "dosya_yaz"
    description = "İzinli çalışma alanında dosya oluşturur veya günceller; kullanıcı onayı gerekir."
    intents = frozenset({"FILE_OPS"})
    parameters = {
        "type": "object", "properties": {
            "filepath": {"type": "string", "description": "Dosya yolu."},
            "content": {"type": "string", "description": "Yazılacak içerik."},
        }, "required": ["filepath", "content"],
    }

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        path = str(prepared or self._path(arguments))
        content = str(arguments.get("content", ""))
        sensitive = self._sensitive_warning(path)
        exists = os.path.exists(path)
        method = (
            label('Var olan dosyanın içeriği UTF-8 ile değiştirilecek. Önceki sürüm 10 MB veya altındaysa geri alma yedeği alınacak.', getattr(context.config, "LANGUAGE", "tr"))
            if exists else
            label('Dosya UTF-8 olarak oluşturulacak; geri alma sırasında bu yeni dosya silinecek ve gerekiyorsa eksik üst klasörler de oluşturulacak.', getattr(context.config, "LANGUAGE", "tr"))
        )
        large_file_warning = (
            label('\n⚠️ Önceki dosya 10 MB sınırını aşıyorsa güvenlik nedeniyle yedek alınmaz ve bu yazma geri alınamaz.', getattr(context.config, "LANGUAGE", "tr"))
            if exists and os.path.isfile(path)
            and os.path.getsize(path) > FileService._UNDO_MAX_FILE_BYTES else ""
        )
        title = "⚠️ HASSAS DOSYA — 📝 DOSYA YAZMA ONAYI" if sensitive else "📝  DOSYA YAZMA ONAYI"
        prompt = (
            formatted('{0}Yapılacak işlem: Dosyaya içerik yazma\nUygulama yöntemi: {2}\nHedef dosya: {4}{5}\nYazılacak içerik ({7} karakter, eksiksiz):\n{9}\n\nDosya bir betik veya çalıştırılabilir dosya türündeyse yalnızca kaydedilir; Nexus otomatik çalıştırmaz.', getattr(context.config, "LANGUAGE", "tr"), {'0': label(sensitive, getattr(context.config, 'LANGUAGE', 'tr')), '2': f'{method}', '4': f'{path}', '5': f'{large_file_warning}', '7': f'{len(content)}', '9': content or label('[Boş içerik: dosya boş bırakılacak.]', getattr(context.config, 'LANGUAGE', 'tr'))})
        )
        return label(title, getattr(context.config, "LANGUAGE", "tr")), prompt

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        try:
            return FileService.write_file(
                str(prepared or self._path(arguments)),
                str(arguments.get("content", "")),
                database=context.config.ensure_database(),
                undo_directory=context.config.UNDO_DIR,
                tool_name=self.name,
                allowed_roots=context.config.ALLOWED_ROOTS,
            )
        except (AttributeError, OSError, RuntimeError) as exc:
            return f"Dosya geri alma kaydı oluşturulamadı; yazma yapılmadı: {exc}"

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        path = self._display_path(self._path(arguments)) if self._path(arguments) else "belirtilen dosya"
        if result.startswith("✅"):
            return f"📝 Dosya yazıldı: {path}"
        if "iptal edildi" in result.casefold():
            return f"📝 Dosya yazma iptal edildi: {path}"
        return f"⚠️ Dosya yazılamadı: {path}"


@register_tool
class FolderListTool(_FileTool):
    name = "klasor_listele"
    description = "İzinli bir klasördeki dosya ve alt klasörleri listeler."
    intents = frozenset({"FILE_OPS"})
    parameters = {
        "type": "object", "properties": {
            "filepath": {"type": "string", "description": "Listelenecek klasör yolu."},
        }, "required": ["filepath"],
    }

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        error = super().preflight_error(context, arguments, prepared)
        if error:
            return error
        if not os.path.isdir(str(prepared)):
            return "HATA: Belirtilen yol bir klasör değil."
        return None

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        path = str(prepared or self._path(arguments))
        return label('📁 KLASÖR LİSTELEME ONAYI', getattr(context.config, "LANGUAGE", "tr")), formatted('Yapılacak işlem: Klasör içeriğini listeleme\nUygulama yöntemi: En fazla 300 dosya/klasör adı okunup yanıtta gösterilecek.\nHedef: {1}', getattr(context.config, "LANGUAGE", "tr"), {'1': f'{path}'})

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        try:
            entries = sorted(os.scandir(str(prepared)), key=lambda item: (not item.is_dir(follow_symlinks=False), item.name.casefold()))
            shown = entries[:300]
            lines = [f"{'📁' if item.is_dir(follow_symlinks=False) else '📄'} {item.name}" for item in shown]
            if len(entries) > len(shown):
                lines.append(f"… {len(entries) - len(shown)} öğe daha listelenmedi.")
            return "\n".join(lines) or "Klasör boş."
        except OSError as exc:
            return f"Klasör listelenemedi: {exc}"

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        return f"📁 Klasör listelendi: {self._display_path(self._path(arguments))}"


@register_tool
class FileSearchTool(_FileTool):
    name = "dosya_ara"
    description = "İzinli klasörde dosya adını glob ile veya dosya içeriğinde metin/regex ile arar."
    intents = frozenset({"FILE_OPS"})
    requires_approval = True
    parameters = {
        "type": "object", "properties": {
            "filepath": {"type": "string", "description": "Aramanın başlayacağı klasör."},
            "pattern": {"type": "string", "description": "Glob dosya adı kalıbı, ör. *.py."},
            "content_query": {"type": "string", "description": "İsteğe bağlı içerik metni."},
            "regex": {"type": "boolean", "description": "İçerik aramasını regex olarak yorumla."},
        }, "required": ["filepath", "pattern"],
    }

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        error = super().preflight_error(context, arguments, prepared)
        if error:
            return error
        if not os.path.isdir(str(prepared)):
            return "HATA: Arama yolu bir klasör değil."
        pattern = str(arguments.get("pattern", "*"))
        query = str(arguments.get("content_query", ""))
        if len(pattern) > 200 or len(query) > 500:
            return "HATA: Arama kalıbı 200, içerik sorgusu 500 karakteri aşamaz."
        if arguments.get("regex") and query:
            try:
                re.compile(query)
            except re.error as exc:
                return f"HATA: Regex geçersiz: {exc}"
        return None

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        language = getattr(context.config, "LANGUAGE", "tr")
        query = arguments.get("content_query") or label("(yalnızca dosya adı)", language)
        return label("🔎 DOSYA ARAMA ONAYI", language), (
            formatted('Yapılacak işlem: İzinli klasörde dosya ve içerik arama\nUygulama yöntemi: En fazla 2.000 dosya taranır; dosya başına 1 MB ve sonuç başına 50 eşleşme sınırı uygulanır.\nKlasör: {1}\nDosya kalıbı: {3}\nİçerik: {5}', getattr(context.config, "LANGUAGE", "tr"), {'1': f'{prepared}', '3': f"{arguments.get('pattern', '*')}", '5': str(query)})
        )

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        root = str(prepared)
        pattern = str(arguments.get("pattern", "*"))
        query = str(arguments.get("content_query", ""))
        matcher = re.compile(query) if query and arguments.get("regex") else None
        matches: list[str] = []
        scanned = 0
        for directory, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [name for name in dirs if not os.path.islink(os.path.join(directory, name))]
            for name in files:
                if context.cancel_event is not None and context.cancel_event.is_set():
                    return "Dosya arama iptal edildi."
                scanned += 1
                if scanned > 2000:
                    matches.append("… 2.000 dosyalık tarama sınırına ulaşıldı.")
                    return "\n".join(matches[:50]) or "Eşleşme bulunamadı."
                full = os.path.join(directory, name)
                if FileService.resolve_user_path(full, context.config.ALLOWED_ROOTS) is None:
                    continue
                if not fnmatch.fnmatch(name.casefold(), pattern.casefold()):
                    continue
                if query:
                    try:
                        if os.path.getsize(full) > 1_000_000:
                            continue
                        with open(full, encoding="utf-8", errors="replace") as stream:
                            content = stream.read(1_000_001)
                        found = bool(matcher.search(content)) if matcher else query.casefold() in content.casefold()
                    except OSError:
                        continue
                    if not found:
                        continue
                matches.append(full)
                if len(matches) >= 50:
                    break
            if len(matches) >= 50:
                break
        return "\n".join(matches) or "Eşleşme bulunamadı."

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        return "🔎 Dosya araması tamamlandı" if not result.startswith("HATA") else "⚠️ Dosya araması başarısız"


@register_tool
class FileEditTool(_FileTool):
    name = "dosya_duzenle"
    description = "Dosyada belirtilen metin eşleşmesini hedefli search/replace ile değiştirir; değişiklik için onay ve diff sunar."
    intents = frozenset({"FILE_OPS"})
    requires_approval = True
    parameters = {
        "type": "object", "properties": {
            "filepath": {"type": "string", "description": "Düzenlenecek dosya yolu."},
            "search": {"type": "string", "description": "Dosyada bulunması gereken tam metin."},
            "replace": {"type": "string", "description": "Yerine yazılacak metin."},
            "replace_all": {"type": "boolean", "description": "Varsayılan olarak yalnızca ilk eşleşmeyi değiştir."},
        }, "required": ["filepath", "search", "replace"],
    }

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object | None:
        path = super().prepare(context, arguments)
        if not isinstance(path, str) or not os.path.isfile(path):
            return None
        try:
            if os.path.getsize(path) > FileService._UNDO_MAX_FILE_BYTES:
                return None
            original = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        search = str(arguments.get("search", ""))
        replace = str(arguments.get("replace", ""))
        if not search or len(search) > 100_000 or len(replace) > 100_000:
            return None
        count = original.count(search)
        if not count:
            return None
        updated = original.replace(search, replace, -1 if arguments.get("replace_all") else 1)
        import difflib

        language = getattr(context.config, "LANGUAGE", "tr")
        diff = "\n".join(difflib.unified_diff(
            original.splitlines(), updated.splitlines(), fromfile=label("Önceki içerik", language),
            tofile=label("Yeni içerik", language), lineterm="",
        ))
        return {"path": path, "original": original, "updated": updated, "count": count, "diff": diff}

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        if not isinstance(prepared, dict):
            return "HATA: Düzenlenecek dosya bulunamadı, okunamadı veya aranan metin eşleşmedi."
        return None

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        if not isinstance(prepared, dict):
            return label('Dosya düzenleme', getattr(context.config, "LANGUAGE", "tr")), label('Dosya değişikliği hazırlanamadı.', getattr(context.config, "LANGUAGE", "tr"))
        return label('📝 DOSYA DÜZENLEME ONAYI', getattr(context.config, "LANGUAGE", "tr")), (
            formatted('Yapılacak işlem: {1} eşleşme içinden {3} tanesini değiştirip dosyayı güncelleme\nUygulama yöntemi: Önceki sürüm geri alma kaydına alınır; değişiklik atomik olarak yazılır.\nHedef: {5}\n\nDeğişiklik farkı:\n{7}', getattr(context.config, "LANGUAGE", "tr"), {'1': f"{prepared['count']}", '3': f"{(prepared['count'] if arguments.get('replace_all') else 1)}", '5': f"{prepared['path']}", '7': f"{str(prepared['diff'])[:12000]}"})
        )

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        if not isinstance(prepared, dict):
            return "HATA: Dosya değişikliği hazırlanamadı."
        return FileService.write_file(
            str(prepared["path"]), str(prepared["updated"]),
            database=context.config.ensure_database(), undo_directory=context.config.UNDO_DIR,
            tool_name=self.name, allowed_roots=context.config.ALLOWED_ROOTS,
        )

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        return f"📝 Dosya hedefli düzenlendi: {self._display_path(self._path(arguments))}" if result.startswith("✅") else "⚠️ Dosya düzenleme başarısız"


@register_tool
class FileDeleteTool(_FileTool):
    name = "dosya_sil"
    description = "İzinli çalışma alanındaki normal bir dosyayı açık kullanıcı onayıyla siler."
    intents = frozenset({"FILE_OPS"})
    requires_approval = True
    parameters = {"type": "object", "properties": {"filepath": {"type": "string", "description": "Silinecek dosya yolu."}}, "required": ["filepath"]}

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        error = super().preflight_error(context, arguments, prepared)
        if error:
            return error
        if not os.path.isfile(str(prepared)) or os.path.islink(str(prepared)):
            return "HATA: Yalnızca izinli klasördeki normal dosyalar silinebilir."
        return None

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        path = str(prepared or self._path(arguments))
        sensitive = self._sensitive_warning(path)
        size = os.path.getsize(path) if os.path.isfile(path) else 0
        title = label('⚠️ HASSAS DOSYA — 🗑️ DOSYA SİLME ONAYI', getattr(context.config, "LANGUAGE", "tr")) if sensitive else label('🗑️ DOSYA SİLME ONAYI', getattr(context.config, "LANGUAGE", "tr"))
        return title, formatted('{0}Yapılacak işlem: Dosya kalıcı olarak silinecek\nUygulama yöntemi: Dosya sistemi üzerinden silme yapılır; bu işlem Nexus geri alma geçmişine eklenmez.\nDosya: {2}\nBoyut: {4} bayt\n\nSilme işlemini onaylıyor musunuz?', getattr(context.config, "LANGUAGE", "tr"), {'0': label(sensitive, getattr(context.config, 'LANGUAGE', 'tr')), '2': f'{path}', '4': f'{size:,}'})

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        try:
            os.remove(str(prepared))
            return f"✅ Dosya silindi: {prepared}"
        except OSError as exc:
            return f"Dosya silinemedi: {exc}"

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        return f"🗑️ Dosya silindi: {self._display_path(self._path(arguments))}" if result.startswith("✅") else "⚠️ Dosya silinemedi"


@register_tool
class FileUndoTool(_FileTool):
    name = "dosya_geri_al"
    description = "Son dosya yazma veya düzenleme işlemini kullanıcı onayıyla geri alır."
    intents = frozenset({"FILE_OPS"})
    parameters = {"type": "object", "properties": {}, "required": []}

    def needs_approval(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> bool:
        return isinstance(prepared, dict)

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object | None:
        record = context.memory.get_latest_undo_record()
        if record is None:
            return None
        target = FileService.resolve_user_path(
            str(record.get("target_path", "")), context.config.ALLOWED_ROOTS,
        )
        if target is None:
            return {**record, "resolved_target": None, "observed_sha256": None, "conflict": False}
        if os.path.lexists(target) and not os.path.isfile(target):
            return {**record, "resolved_target": target, "observed_sha256": None, "conflict": True}
        observed = FileService._hash_file(target) if os.path.isfile(target) else None
        return {
            **record,
            "resolved_target": target,
            "observed_sha256": observed,
            "conflict": observed != record.get("new_sha256"),
        }

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        if not isinstance(prepared, dict):
            return "Geri alınabilecek bir dosya değişikliği bulunamadı."
        if not isinstance(prepared.get("resolved_target"), str):
            return "HATA: Geri alma hedefi artık izinli çalışma alanlarının içinde değil."
        if bool(prepared.get("undone")):
            return "Bu dosya değişikliği daha önce geri alınmış."
        if not bool(prepared.get("created")):
            if bool(prepared.get("backup_skipped")):
                return "Bu dosyanın eski sürümü 10 MB sınırını aştığı için geri alma yedeği yok."
            backup = str(prepared.get("backup_path") or "")
            if not backup or not os.path.isfile(backup):
                return "Geri alma yedeği bulunamadı; hedef dosyaya dokunulmadı."
        return None

    def preflight_audit_result(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
        error: str,
    ) -> str:
        if isinstance(prepared, dict) and not isinstance(prepared.get("resolved_target"), str):
            return "reddedildi"
        return super().preflight_audit_result(context, arguments, prepared, error)

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        if not isinstance(prepared, dict):
            return label('DOSYA GERİ ALMA ONAYI', getattr(context.config, "LANGUAGE", "tr")), label('Geri alınabilir bir dosya kaydı bulunamadı.', getattr(context.config, "LANGUAGE", "tr"))
        target = str(prepared.get("resolved_target", label('belirtilen dosya', getattr(context.config, "LANGUAGE", "tr"))))
        if bool(prepared.get("created")):
            operation = label('Nexus tarafından oluşturulan dosya silinecek.', getattr(context.config, "LANGUAGE", "tr"))
        else:
            operation = label('Dosyanın önceki sürümü geri yüklenerek mevcut içerik değiştirilecek.', getattr(context.config, "LANGUAGE", "tr"))
        conflict_warning = ""
        if bool(prepared.get("conflict")):
            conflict_warning = (
                label("⚠️ DOSYA SONRADAN DEĞİŞMİŞ\nHedef dosyanın özeti Nexus'un son yazdığı içerikle eşleşmiyor. Onay verirseniz mevcut, sonradan düzenlenmiş içerik de geri alma işlemiyle değişir.\n\n", getattr(context.config, "LANGUAGE", "tr"))
            )
        title = label('⚠️ DIŞ DEĞİŞİKLİK VAR — DOSYA GERİ ALMA ONAYI', getattr(context.config, "LANGUAGE", "tr")) if conflict_warning else label('↶ DOSYA GERİ ALMA ONAYI', getattr(context.config, "LANGUAGE", "tr"))
        prompt = (
            formatted('{0}Yapılacak işlem: {2}\nUygulama yöntemi: Kayıtlı son dosya değişikliğinin önceki sürümü kullanılacak.\nHedef dosya: {4}\n\nBu dosya değişikliğini geri almayı onaylıyor musunuz?', getattr(context.config, "LANGUAGE", "tr"), {'0': f'{conflict_warning}', '2': f'{operation}', '4': f'{target}'})
        )
        return label(title, getattr(context.config, "LANGUAGE", "tr")), prompt

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        if not isinstance(prepared, dict):
            return "Geri alınabilir bir dosya kaydı bulunamadı."
        try:
            return FileService.undo_record(
                context.config.ensure_database(),
                prepared,
                prepared.get("observed_sha256")
                if isinstance(prepared.get("observed_sha256"), str) else None,
                context.config.ALLOWED_ROOTS,
            )
        except (AttributeError, OSError, RuntimeError) as exc:
            return f"Dosya geri alma kaydı açılamadı: {exc}"

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        if result.startswith("✅"):
            return "↶ Dosya değişikliği geri alındı"
        return "⚠️ Dosya değişikliği geri alınamadı"
