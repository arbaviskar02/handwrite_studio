"""Debounced watchdog folder observer for automated Markdown-to-PDF rendering."""

from __future__ import annotations

import shutil
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Optional, Set, Tuple

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

SUPPORTED_EXTENSIONS: Set[str] = {".md", ".markdown", ".txt"}


def _unique_destination(dest: Path) -> Path:
    """Avoid overwriting existing archived files by appending a timestamp suffix."""
    if not dest.exists():
        return dest
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = dest.with_name(f"{dest.stem}_{stamp}{dest.suffix}")
    counter = 1
    while candidate.exists():
        candidate = dest.with_name(f"{dest.stem}_{stamp}_{counter}{dest.suffix}")
        counter += 1
    return candidate


def _wait_for_file_stability(path: Path, timeout: float = 5.0, interval: float = 0.15) -> bool:
    """Wait briefly until a newly written file stops growing and can be read."""
    deadline = time.monotonic() + timeout
    last_size = -1
    while time.monotonic() < deadline:
        if not path.exists():
            return False
        try:
            size = path.stat().st_size
            if size >= 0 and size == last_size:
                return True
            last_size = size
        except OSError:
            pass
        time.sleep(interval)
    return path.exists()


class DebouncedNotesHandler(FileSystemEventHandler):
    """Watches a folder for ``.md``/``.txt`` files, debounces writes, renders, and archives."""

    def __init__(
        self,
        watch_dir: Path,
        render_callback: Callable[[Path, Path], Path],
        output_dir: Optional[Path] = None,
        debounce_seconds: float = 0.8,
        on_error: Optional[Callable[[Path, Exception], None]] = None,
    ) -> None:
        super().__init__()
        self.watch_dir = watch_dir.expanduser().resolve()
        self.processed_dir = self.watch_dir / "processed"
        self.output_dir = output_dir.expanduser().resolve() if output_dir else self.watch_dir
        self.render_callback = render_callback
        self.debounce_seconds = max(0.05, debounce_seconds)
        self.on_error = on_error

        self._lock = threading.Lock()
        self._timers: Dict[Path, threading.Timer] = {}
        self._processing: Set[Path] = set()
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _is_eligible(self, raw_path: Path) -> bool:
        try:
            resolved = raw_path.resolve()
        except OSError:
            return False
        if resolved.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return False
        # Ignore files inside processed/ or nested subdirectories.
        if resolved.parent != self.watch_dir:
            return False
        if resolved.name.startswith(".") or resolved.name.endswith(".tmp"):
            return False
        return True

    def _schedule(self, file_path: Path) -> None:
        resolved = file_path.resolve()
        if not self._is_eligible(resolved):
            return
        with self._lock:
            existing = self._timers.pop(resolved, None)
            if existing is not None:
                existing.cancel()
            timer = threading.Timer(self.debounce_seconds, self._handle_debounced, args=(resolved,))
            timer.daemon = True
            self._timers[resolved] = timer
            timer.start()

    def _handle_debounced(self, file_path: Path) -> None:
        with self._lock:
            self._timers.pop(file_path, None)
            if file_path in self._processing:
                return
            self._processing.add(file_path)

        try:
            if not _wait_for_file_stability(file_path):
                return
            if not file_path.exists():
                return

            pdf_target = _unique_destination(self.output_dir / f"{file_path.stem}.pdf")
            rendered_pdf = self.render_callback(file_path, pdf_target)
            archived_source = _unique_destination(self.processed_dir / file_path.name)
            shutil.move(str(file_path), str(archived_source))
            print(f"[watch] Rendered '{file_path.name}' -> '{rendered_pdf}' | archived -> '{archived_source}'")
        except Exception as exc:
            if self.on_error is not None:
                self.on_error(file_path, exc)
            else:
                print(f"[watch][error] Failed to process '{file_path.name}': {exc}", file=sys.stderr)
                traceback.print_exc()
        finally:
            with self._lock:
                self._processing.discard(file_path)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(Path(os_fsdecode(event.src_path)))

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(Path(os_fsdecode(event.src_path)))

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            dest = getattr(event, "dest_path", None)
            if dest:
                self._schedule(Path(os_fsdecode(dest)))

    def process_existing(self) -> int:
        """Process any supported files already sitting in ``watch_dir`` at startup."""
        count = 0
        for entry in sorted(self.watch_dir.iterdir()):
            if entry.is_file() and self._is_eligible(entry):
                self._handle_debounced(entry.resolve())
                count += 1
        return count

    def cancel_pending(self) -> None:
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()


def os_fsdecode(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="surrogateescape")
    return str(value)


def start_folder_watcher(
    watch_dir: Path,
    render_callback: Callable[[Path, Path], Path],
    output_dir: Optional[Path] = None,
    debounce_seconds: float = 0.8,
    process_existing_files: bool = True,
) -> Tuple[Observer, DebouncedNotesHandler]:
    """Start a watchdog Observer on ``watch_dir`` and return ``(observer, handler)``."""
    resolved = watch_dir.expanduser().resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    handler = DebouncedNotesHandler(
        watch_dir=resolved,
        render_callback=render_callback,
        output_dir=output_dir,
        debounce_seconds=debounce_seconds,
    )
    if process_existing_files:
        handler.process_existing()

    observer = Observer()
    observer.schedule(handler, str(resolved), recursive=False)
    observer.start()
    return observer, handler
