from __future__ import annotations

from nexus.tools.files import FileService
from nexus.tools.weather import WeatherService
from nexus.tools.web import WebService


class NativeTools:
    """Compatibility facade for code that used the original single-file API."""
    _READ_LIMIT_CHARS = FileService._READ_LIMIT_CHARS
    resolve_user_path = staticmethod(FileService.resolve_user_path)
    path_is_safe = staticmethod(FileService.path_is_safe)
    _is_sensitive_path = staticmethod(FileService._is_sensitive_path)
    write_file = staticmethod(FileService.write_file)
    read_file = staticmethod(FileService.read_file)
    web_search = staticmethod(WebService.web_search)
    web_fetch = staticmethod(WebService.fetch_page)
    url_oku = staticmethod(WebService.fetch_page)
    weather = staticmethod(WeatherService.weather)
