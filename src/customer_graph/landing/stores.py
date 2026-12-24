"""Two places to keep files. Paths are relative and use forward slashes in both."""

import os
import tempfile
from pathlib import Path
from typing import Protocol

from azure.core.credentials import TokenCredential
from azure.core.exceptions import ResourceNotFoundError
from azure.storage.filedatalake import FileSystemClient


class FileStore(Protocol):
    def write(self, path: str, content: bytes) -> None:
        """Either the whole file appears under its name, or nothing does."""

    def read(self, path: str) -> bytes: ...

    def exists(self, path: str) -> bool: ...

    def list_folders(self, path: str) -> list[str]:
        """Names of the folders directly under ``path``, sorted. Empty if it does not exist."""


class LocalStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, path: str, content: bytes) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".partial-")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            Path(temporary).replace(target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def read(self, path: str) -> bytes:
        return (self.root / path).read_bytes()

    def exists(self, path: str) -> bool:
        return (self.root / path).is_file()

    def list_folders(self, path: str) -> list[str]:
        folder = self.root / path
        return sorted(entry.name for entry in folder.iterdir() if entry.is_dir()) if folder.is_dir() else []


class OneLakeStore:
    """OneLake answers the Data Lake Storage API: the workspace is the file system, and the
    lakehouse's ``Files`` folder is the root. A plain storage account works the same way."""

    def __init__(self, account_url: str, file_system: str, root: str, credential: TokenCredential) -> None:
        self._files = FileSystemClient(account_url, file_system, credential=credential)
        self._root = root.strip("/")

    def write(self, path: str, content: bytes) -> None:
        self._files.get_file_client(self._full(path)).upload_data(content, overwrite=True)

    def read(self, path: str) -> bytes:
        return self._files.get_file_client(self._full(path)).download_file().readall()

    def exists(self, path: str) -> bool:
        return bool(self._files.get_file_client(self._full(path)).exists())

    def list_folders(self, path: str) -> list[str]:
        try:
            entries = list(self._files.get_paths(self._full(path), recursive=False))
        except ResourceNotFoundError:
            return []
        return sorted(entry.name.rsplit("/", 1)[-1] for entry in entries if entry.is_directory)

    def _full(self, path: str) -> str:
        return f"{self._root}/{path}" if self._root else path
