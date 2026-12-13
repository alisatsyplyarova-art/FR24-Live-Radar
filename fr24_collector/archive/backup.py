"""Verified file-based backup and non-destructive restore for Collector data."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import uuid
from typing import Iterable

from .json_store import ArchiveError, atomic_replace_bytes, atomic_write_json
from .repositories import TrackRepository


BACKUP_SCHEMA_VERSION = 1
BACKUP_CATEGORIES = frozenset({"settings", "archive", "captures", "logs"})


class BackupError(RuntimeError):
    pass


@dataclass(frozen=True)
class BackupResult:
    path: Path
    file_count: int
    total_bytes: int
    categories: tuple[str, ...]


@dataclass(frozen=True)
class BackupVerification:
    valid: bool
    file_count: int
    total_bytes: int
    errors: tuple[str, ...]


@dataclass(frozen=True)
class RestoreResult:
    source_backup: Path
    safety_backup: Path
    restored_files: int
    errors: tuple[str, ...]
    preserved_extra_files: bool = True


class BackupManager:
    """Create verified snapshots and restore by safe file merge, never deleting extras."""

    def __init__(
        self,
        *,
        root: str | Path,
        settings_path: str | Path,
        archive_writer=None,
        track_repository: TrackRepository | None = None,
        har_path: str | Path | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.settings_path = Path(settings_path).resolve()
        try:
            self.settings_path.relative_to(self.root)
        except ValueError as exc:
            raise BackupError("Settings file must be inside the Collector root for backup") from exc
        self.backup_root = self.root / "backups" / "snapshots"
        self.archive_writer = archive_writer
        self.track_repository = track_repository
        self.har_path = Path(har_path).expanduser().resolve() if har_path else None

    @contextmanager
    def _snapshot_lock(self):
        with ExitStack() as stack:
            if self.archive_writer is not None:
                stack.enter_context(self.archive_writer.snapshot_lock(timeout=120))
            if self.track_repository is not None:
                stack.enter_context(self.track_repository.maintenance_lock)
            yield

    @staticmethod
    def _safe_relative(value: str) -> Path:
        if not isinstance(value, str) or "\\" in value or "\x00" in value or ":" in value:
            raise BackupError(f"Unsafe backup path: {value!r}")
        relative = PurePosixPath(value)
        if relative.is_absolute() or not relative.parts or any(part in {"..", "."} for part in relative.parts):
            raise BackupError(f"Unsafe backup path: {value!r}")
        return Path(*relative.parts)

    def _excluded(self, path: Path) -> bool:
        try:
            resolved = path.resolve()
            resolved.relative_to(self.backup_root.resolve())
            return True
        except ValueError:
            pass
        try:
            resolved.relative_to(self.root)
        except ValueError:
            return True
        if self.har_path is not None and resolved == self.har_path:
            return True
        lowered = path.name.lower()
        if path.is_symlink() or lowered in {".env", "cookies.json", "auth.json", "secrets.json"}:
            return True
        if lowered.endswith((".har", ".env", ".cookie", ".token", ".secret")):
            return True
        return False

    def _collect_files(self, categories: tuple[str, ...]) -> list[tuple[Path, str]]:
        files: list[tuple[Path, str]] = []
        if "settings" in categories and self.settings_path.is_file() and not self._excluded(self.settings_path):
            try:
                relative = self.settings_path.relative_to(self.root).as_posix()
            except ValueError:
                relative = "config/settings.json"
            files.append((self.settings_path, relative))

        for category in ("archive", "captures", "logs"):
            if category not in categories:
                continue
            directory = self.root / category
            if not directory.exists():
                continue
            for source in sorted(directory.rglob("*")):
                if not source.is_file() or self._excluded(source):
                    continue
                relative = source.relative_to(self.root).as_posix()
                files.append((source, relative))

        unique: dict[str, Path] = {}
        for source, relative in files:
            if relative in unique:
                raise BackupError(f"Duplicate relative backup path: {relative}")
            unique[relative] = source
        return [(source, relative) for relative, source in sorted(unique.items())]

    @staticmethod
    def _sha256(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    def _verify_records(self, directory: Path, records: list[dict]) -> tuple[list[str], int]:
        errors: list[str] = []
        total = 0
        for record in records:
            try:
                relative = self._safe_relative(record["path"])
                target = directory / relative
                if target.is_symlink():
                    raise BackupError("Backup file must not be a symlink")
                try:
                    target.resolve().relative_to(directory.resolve())
                except ValueError as exc:
                    raise BackupError("Backup file resolves outside backup directory") from exc
                content = target.read_bytes()
                total += len(content)
                if len(content) != record["size_bytes"]:
                    errors.append(f"{record['path']}: size mismatch")
                if self._sha256(content) != record["sha256"]:
                    errors.append(f"{record['path']}: SHA-256 mismatch")
            except Exception as exc:
                errors.append(f"{record.get('path', '<unknown>')}: {type(exc).__name__}: {exc}")
        return errors, total

    def create_backup(
        self,
        *,
        categories: Iterable[str] = ("settings", "archive"),
    ) -> BackupResult:
        normalized = tuple(sorted(set(categories)))
        if not normalized or any(category not in BACKUP_CATEGORIES for category in normalized):
            raise BackupError("Backup categories must be a non-empty subset of settings/archive/captures/logs")
        self.backup_root.mkdir(parents=True, exist_ok=True)
        moment = datetime.now(timezone.utc)
        run_id = moment.strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
        temporary = Path(tempfile.mkdtemp(prefix=".backup-", dir=self.backup_root))
        final_path = self.backup_root / f"backup_{run_id}"
        records: list[dict] = []
        total_bytes = 0
        try:
            with self._snapshot_lock():
                for source, relative in self._collect_files(normalized):
                    content = source.read_bytes()
                    target = temporary / self._safe_relative(relative)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("wb") as stream:
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                    stat = source.stat()
                    records.append({
                        "path": relative,
                        "size_bytes": len(content),
                        "sha256": self._sha256(content),
                        "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    })
                    total_bytes += len(content)

                errors, verified_bytes = self._verify_records(temporary, records)
                if errors or verified_bytes != total_bytes:
                    raise BackupError("Backup verification failed: " + "; ".join(errors))
                manifest = {
                    "schema_version": BACKUP_SCHEMA_VERSION,
                    "complete": True,
                    "created_at": moment.isoformat(),
                    "categories": list(normalized),
                    "file_count": len(records),
                    "total_bytes": total_bytes,
                    "files": records,
                }
                atomic_write_json(temporary / "manifest.json", manifest)
                final_errors, final_bytes = self._verify_records(temporary, records)
                if final_errors or final_bytes != total_bytes:
                    raise BackupError("Final backup verification failed: " + "; ".join(final_errors))
                os.replace(temporary, final_path)
            return BackupResult(final_path, len(records), total_bytes, normalized)
        except Exception as exc:
            shutil.rmtree(temporary, ignore_errors=True)
            if isinstance(exc, BackupError):
                raise
            raise BackupError(f"Backup creation failed: {type(exc).__name__}: {exc}") from exc

    def verify_backup(self, backup_path: str | Path) -> BackupVerification:
        directory = Path(backup_path).resolve()
        try:
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if manifest.get("schema_version") != BACKUP_SCHEMA_VERSION or manifest.get("complete") is not True:
                raise BackupError("Backup manifest is incomplete or unsupported")
            records = manifest.get("files")
            if not isinstance(records, list):
                raise BackupError("Backup manifest files must be a list")
            errors, total = self._verify_records(directory, records)
            if len(records) != manifest.get("file_count"):
                errors.append("Manifest file_count mismatch")
            if total != manifest.get("total_bytes"):
                errors.append("Manifest total_bytes mismatch")
            return BackupVerification(not errors, len(records), total, tuple(errors))
        except Exception as exc:
            return BackupVerification(False, 0, 0, (f"{type(exc).__name__}: {exc}",))

    def list_backups(self) -> list[Path]:
        if not self.backup_root.exists():
            return []
        return [
            path for path in sorted(self.backup_root.glob("backup_*"), reverse=True)
            if path.is_dir() and self.verify_backup(path).valid
        ]

    def restore_backup(self, backup_path: str | Path) -> RestoreResult:
        source = Path(backup_path).resolve()
        errors: list[str] = []
        restored = 0
        with self._snapshot_lock():
            verification = self.verify_backup(source)
            if not verification.valid:
                raise BackupError(
                    "Restore refused: backup verification failed: "
                    + "; ".join(verification.errors)
                )
            manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
            categories = tuple(manifest["categories"])
            safety_backup = self.create_backup(categories=categories)
            for record in manifest["files"]:
                try:
                    relative = self._safe_relative(record["path"])
                    content = (source / relative).read_bytes()
                    target = self.root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        target.resolve().relative_to(self.root)
                    except ValueError as exc:
                        raise BackupError("Restore target resolves outside Collector root") from exc
                    atomic_replace_bytes(target, content)
                    restored += 1
                except Exception as exc:
                    errors.append(f"{record.get('path', '<unknown>')}: {type(exc).__name__}: {exc}")
        return RestoreResult(
            source_backup=source,
            safety_backup=safety_backup.path,
            restored_files=restored,
            errors=tuple(errors),
        )
