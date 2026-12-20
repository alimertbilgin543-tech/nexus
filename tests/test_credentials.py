"""Sağlayıcı değiştiğinde ve HTTP yönlendirmesinde anahtar sınırları."""

import sys
import urllib.request
from types import SimpleNamespace

import pytest

from nexus.core.config import Config
from nexus.core.diagnostics import _openai_models
from nexus.core.providers import OpenAICompatibleProvider


def test_endpoint_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = {"openai_api_key": "legacy"}
    backend = SimpleNamespace(
        get_password=lambda service, account: keys.get(account),
        set_password=lambda service, account, value: keys.update({account: value}),
    )
    monkeypatch.setitem(sys.modules, "keyring", backend)
    config = Config()
    config.select_openai_endpoint("https://one.example/v1")
    assert not config.OPENAI_API_KEY
    assert config.set_openai_api_key("example-only")
    config.select_openai_endpoint("https://two.example/v1")
    assert not config.OPENAI_API_KEY
    config.select_openai_endpoint("https://one.example/v1/")
    assert config.openai_credentials() == ("https://one.example/v1", "example-only")
    monkeypatch.setitem(sys.modules, "keyring", None)
    config.select_openai_endpoint("https://one.example/v2")
    assert not config.OPENAI_API_KEY
    assert not config.set_openai_api_key("session-only")
    config.select_openai_endpoint("https://one.example/v2/")
    assert config.OPENAI_API_KEY == "session-only"
    config.select_openai_endpoint("https://two.example/v1")
    assert not config.OPENAI_API_KEY


@pytest.mark.parametrize("mode", ["chat", "stream", "diagnostics"])
def test_credentials_do_not_follow_redirects(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    def inspect(request: urllib.request.Request, timeout: float) -> None:
        assert request.get_header("Authorization") == "Bearer example-only"
        redirected = urllib.request.HTTPRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://two.example/other"
        )
        assert redirected is not None and redirected.get_header("Authorization") is None
        raise InterruptedError("checked")

    monkeypatch.setattr(urllib.request, "urlopen", inspect)
    url = "https://one.example/v1"
    with pytest.raises((InterruptedError, RuntimeError), match="checked"):
        if mode == "diagnostics":
            _openai_models(url, "example-only")
        else:
            response = OpenAICompatibleProvider(url, "example-only").chat(
                messages=[], stream=mode == "stream"
            )
            if mode == "stream":
                list(response)
