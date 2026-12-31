"""pywebview desktop shell for Ableton Live Arrangement 2 Session."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from .als import AlsError
from .prepare import prepare_set

_FILE_TYPES = ("Ableton Live Set (*.als)",)
_MAX_RECENTS = 8


def _recents_file() -> Path:
    override = os.environ.get("ARRANGEMENT2SESSION_RECENTS_FILE")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".ableton_live_arrangement_2_session" / "recents.json"


def _load_recents() -> list[dict]:
    try:
        data = json.loads(_recents_file().read_text(encoding="utf-8"))
        return [item for item in data if isinstance(item, dict) and item.get("path")][:_MAX_RECENTS]
    except (OSError, ValueError, TypeError):
        return []


def _save_recents(recents: list[dict]) -> None:
    path = _recents_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(recents, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


class Api:
    """Methods callable from JS via ``window.pywebview.api``."""

    def __init__(self, window=None) -> None:
        self.window = window
        self._last_dir: str | None = None

    def _dialog_type(self):
        import webview

        file_dialog = getattr(webview, "FileDialog", None)
        if file_dialog is not None:
            return file_dialog.OPEN
        return webview.OPEN_DIALOG

    def _start_dir(self) -> str:
        candidates = [self._last_dir, str(Path.home() / "Music"), str(Path.home())]
        for candidate in candidates:
            if candidate and Path(candidate).is_dir():
                return candidate
        return ""

    def _preview(self, path: Path) -> dict:
        try:
            preview = prepare_set(str(path), apply=False)
        except AlsError as exc:
            return {"ok": False, "error": str(exc), "path": str(path)}
        except Exception as exc:
            return {
                "ok": False,
                "error": f"'{path.name}' could not be read: {exc}",
                "path": str(path),
            }
        recents = [item for item in _load_recents() if item.get("path") != preview["path"]]
        recents.insert(0, {"name": preview["name"], "path": preview["path"]})
        _save_recents(recents[:_MAX_RECENTS])
        return {"ok": True, "preview": preview}

    def choose_set(self) -> dict:
        if self.window is None:
            return {"ok": False, "error": "The app window is not available."}
        try:
            selection = self.window.create_file_dialog(
                self._dialog_type(),
                directory=self._start_dir(),
                allow_multiple=False,
                file_types=_FILE_TYPES,
            )
        except Exception as exc:  # pragma: no cover - OS/dialog dependent
            return {"ok": False, "error": f"The file dialog could not be opened: {exc}"}
        if not selection:
            return {"ok": True, "cancelled": True}
        chosen = selection[0] if isinstance(selection, (list, tuple)) else str(selection)
        if not chosen:
            return {"ok": True, "cancelled": True}
        path = Path(chosen).expanduser()
        self._last_dir = str(path.parent)
        return self._preview(path)

    def load_set(self, path: str) -> dict:
        return self._preview(Path(str(path)).expanduser())

    def prepare(self, path: str, add_next: bool = True, warp_overrides=None,
                ignore_tempo: bool = False) -> dict:
        try:
            report = prepare_set(
                str(path),
                apply=True,
                add_next=bool(add_next),
                warp_overrides=dict(warp_overrides or {}),
                ignore_tempo=bool(ignore_tempo),
            )
            return {"ok": True, "report": report}
        except AlsError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error": f"Unexpected error while preparing the set: {exc}"}

    def get_recents(self) -> dict:
        return {"ok": True, "recents": _load_recents()}

    def remove_recent(self, path) -> dict:
        recents = [item for item in _load_recents() if item.get("path") != str(path)]
        _save_recents(recents)
        return {"ok": True, "recents": recents}

    def open_url(self, url: str) -> dict:
        try:
            import webbrowser

            webbrowser.open(str(url))
            return {"ok": True}
        except Exception as exc:  # pragma: no cover
            return {"ok": False, "error": str(exc)}

    def open_path(self, path: str) -> dict:
        target = Path(str(path)).expanduser()
        if not target.exists():
            return {"ok": False, "error": "File not found."}
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            elif os.name == "nt":
                os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(target)])
            return {"ok": True}
        except Exception as exc:  # pragma: no cover
            return {"ok": False, "error": str(exc)}

    def reveal(self, path: str) -> dict:
        target = Path(str(path)).expanduser()
        if not target.exists():
            return {"ok": False, "error": "File not found."}
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(target)])
            elif os.name == "nt":
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target.parent)])
            return {"ok": True}
        except Exception as exc:  # pragma: no cover
            return {"ok": False, "error": str(exc)}


def _web_dir() -> Path:
    if getattr(sys, "frozen", False):
        bundle_dir = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        candidate = bundle_dir / "ableton_live_arrangement_2_session" / "web"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent / "web"


def main() -> None:
    try:
        import webview
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(
            "pywebview is not installed. Please run first:\n"
            "  python -m pip install -r requirements.txt"
        ) from exc

    index = _web_dir() / "index.html"
    if not index.is_file():
        raise SystemExit(f"Missing GUI file: {index}")

    api = Api()
    window = webview.create_window(
        "Ableton Live Arrangement 2 Session",
        url=index.as_uri(),
        js_api=api,
        width=1120,
        height=900,
        min_size=(860, 640),
        resizable=True,
        background_color="#d2d2d2",
        text_select=True,
    )
    api.window = window
    debug = bool(os.environ.get("A2S_DEBUG"))
    webview.start(debug=debug)


if __name__ == "__main__":  # pragma: no cover
    main()
