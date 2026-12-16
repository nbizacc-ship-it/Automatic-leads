"""Chaquopy Android embedded FastAPI entrypoint for OpenExplee.

Called from Kotlin on a background thread after StaticAssetInstaller copies
app/static/** into filesDir/openexplee_static/. Sets DATABASE_PATH and
OPENEXPLEE_STATIC_DIR before importing app.main, and runs Uvicorn in-process
on 127.0.0.1 with h11 and reload=False (no subprocess).
"""

from __future__ import annotations

import os
import threading
from typing import Any, Callable, Optional

_server_instance: Any = None
_server_thread: Optional[threading.Thread] = None


def configure_android_env(
    database_path: str,
    static_dir: str,
    *,
    gemini_api_key: Optional[str] = None,
) -> None:
    """Configures app-private storage paths before importing app.main."""
    if not database_path:
        raise ValueError("database_path must point to app-private internal storage")
    if not static_dir:
        raise ValueError("static_dir must point to copied static assets directory")

    os.environ["OPENEXPLEE_ANDROID"] = "1"
    os.environ["DATABASE_PATH"] = database_path
    os.environ["OPENEXPLEE_STATIC_DIR"] = static_dir
    os.environ.setdefault("HOST", "127.0.0.1")
    os.environ.setdefault("DEFAULT_LLM_PROVIDER", "gemini")
    if gemini_api_key:
        os.environ["GEMINI_API_KEY"] = gemini_api_key


def start_embedded_server(
    database_path: str,
    static_dir: str,
    *,
    port: int = 8000,
    gemini_api_key: Optional[str] = None,
    page_renderer: Optional[Callable[[str, int], Any]] = None,
) -> int:
    """Starts Uvicorn in-process on 127.0.0.1 in a daemon thread and returns port."""
    global _server_instance, _server_thread

    configure_android_env(database_path, static_dir, gemini_api_key=gemini_api_key)

    from app.engine.android_webview_scraper import register_android_page_renderer
    register_android_page_renderer(page_renderer)

    import uvicorn
    from app.main import app

    config = uvicorn.Config(
        app=app,
        host="127.0.0.1",
        port=int(port),
        http="h11",
        reload=False,
        log_level="info",
    )
    server = uvicorn.Server(config)
    _server_instance = server

    thread = threading.Thread(target=server.run, name="openexplee-uvicorn", daemon=True)
    _server_thread = thread
    thread.start()
    return int(port)


def stop_embedded_server(timeout_seconds: float = 5.0) -> None:
    """Signals Uvicorn to exit cleanly when the Android host tears down."""
    global _server_instance, _server_thread
    if _server_instance is not None:
        _server_instance.should_exit = True
    if _server_thread is not None and _server_thread.is_alive():
        _server_thread.join(timeout=timeout_seconds)
    _server_instance = None
    _server_thread = None
