"""Pruebas de Modo Gateway sobre ROUTING_V2 (CHG-013): audio entrante, campañas y panel."""
from __future__ import annotations

import types
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import admin, bots, client as client_panel, db, main, meta_provider, routing_decision, routing_v2, whatsapp_client


def _decision_gateway() -> routing_decision.Decision:
    return routing_decision.Decision(
        handler="grok_bot",
        reason="default",
        connection_id=9,
        webhook_url="https://grokbot.example/hook",
        applies_to="all",
        record_history=True,
    )


def _connection_gateway() -> routing_decision.LiveConnection:
    return routing_decision.LiveConnection(
        id=9,
        preset="grok_bot",
        enabled=True,
        webhook_url="https://grokbot.example/hook",
        allow_campaigns=True,
    )


def test_build_outbound_incluye_media_para_audio_y_lo_omite_en_texto():
    payload_audio = routing_decision.build_outbound(
        bot_id=7,
        wa_id="5215550100044",
        message_id="wamid.audio1",
        message_type="audio",
        text="",
        name="Cliente Audio",
        tags=[],
        decision=_decision_gateway(),
        connection=_connection_gateway(),
        media={
            "id": "media_audio_99",
            "mime_type": "audio/ogg; codecs=opus",
            "download_path": "/api/v1/bots/7/media/media_audio_99",
        },
    )
    assert payload_audio["message"]["type"] == "audio"
    assert payload_audio["message"]["media"] == {
        "id": "media_audio_99",
        "mime_type": "audio/ogg; codecs=opus",
        "download_path": "/api/v1/bots/7/media/media_audio_99",
    }

    payload_text = routing_decision.build_outbound(
        bot_id=7,
        wa_id="5215550100044",
        message_id="wamid.txt1",
        message_type="text",
        text="hola",
        name="Cliente Texto",
        tags=[],
        decision=_decision_gateway(),
        connection=_connection_gateway(),
    )
    assert "media" not in payload_text["message"]


async def test_dispatch_inbound_propaga_audio_al_webhook_saliente(monkeypatch):
    regla = routing_decision.LiveRule(
        position=0,
        match_kind="default",
        match_value="",
        handler="grok_bot",
        connection_id=9,
        applies_to="all",
        record_history=True,
    )
    conexion = _connection_gateway()
    captured: dict = {}

    async def fake_post(url: str, body: dict, secret: str) -> bool:
        captured["url"] = url
        captured["body"] = body
        captured["secret"] = secret
        return True

    monkeypatch.setattr(routing_v2, "_load", AsyncMock(return_value=([regla], {9: conexion})))
    monkeypatch.setattr(routing_v2, "_assignment", AsyncMock(return_value=None))
    monkeypatch.setattr(routing_v2, "_tags", AsyncMock(return_value=set()))
    monkeypatch.setattr(routing_v2, "_remember", AsyncMock())
    monkeypatch.setattr(routing_v2, "_secret", AsyncMock(return_value="hmac-ficticio"))
    monkeypatch.setattr(routing_v2, "_post", fake_post)
    monkeypatch.setattr(db, "save_message", AsyncMock())

    bot = bots.BotContext(7, 1, "demo", "Bot Demo", "phone-1", "token-ficticio")
    msg = {
        "wa_id": "5215550100044",
        "message_id": "wamid.audio2",
        "type": "audio",
        "text": "",
        "media_id": "media_audio_777",
        "media_mime": "audio/ogg; codecs=opus",
        "name": "Ana",
    }
    handled = await routing_v2.dispatch_inbound(bot, msg, {})
    assert handled is True
    assert captured["url"] == "https://grokbot.example/hook"
    assert captured["secret"] == "hmac-ficticio"
    assert captured["body"]["message"]["media"] == {
        "id": "media_audio_777",
        "mime_type": "audio/ogg; codecs=opus",
        "download_path": "/api/v1/bots/7/media/media_audio_777",
    }


def test_media_proxy_rechaza_secreto_en_query_y_routing_apagado(monkeypatch):
    cliente = TestClient(main.app)
    r_query = cliente.get("/api/v1/bots/7/media/media_audio_99?api_key=secreto")
    assert r_query.status_code == 400
    assert "URL" in r_query.json()["detail"]

    monkeypatch.setattr(db, "is_routing_v2_enabled", AsyncMock(return_value=False))
    r_off = cliente.get(
        "/api/v1/bots/7/media/media_audio_99",
        headers={"Authorization": "Bearer llave-ficticia"},
    )
    assert r_off.status_code == 409


def test_media_proxy_descarga_audio_con_reply_api_key(monkeypatch):
    bot = bots.BotContext(7, 1, "demo", "Bot Demo", "phone-1", "token-meta-ficticio")
    conn_row = {"id": 9, "preset": "grok_bot", "allow_campaigns": True, "handoff_timeout_minutes": 1440}
    monkeypatch.setattr(db, "is_routing_v2_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(bots, "resolve_by_bot_id", AsyncMock(return_value=bot))
    monkeypatch.setattr(routing_v2, "authenticate_connection_key", AsyncMock(return_value=conn_row))
    download_mock = AsyncMock(return_value=(b"OggS-audio-bytes", "audio/ogg"))
    monkeypatch.setattr(whatsapp_client, "download_media", download_mock)

    cliente = TestClient(main.app)
    r_bad_id = cliente.get(
        "/api/v1/bots/7/media/invalido$id",
        headers={"Authorization": "Bearer llave-gateway"},
    )
    assert r_bad_id.status_code == 400

    r_ok = cliente.get(
        "/api/v1/bots/7/media/media_audio_99",
        headers={"Authorization": "Bearer llave-gateway"},
    )
    assert r_ok.status_code == 200
    assert r_ok.content == b"OggS-audio-bytes"
    assert r_ok.headers["content-type"].startswith("audio/ogg")
    download_mock.assert_awaited_once_with(
        "media_audio_99",
        access_token="token-meta-ficticio",
        max_bytes=16 * 1024 * 1024,
    )


def test_templates_y_campaigns_aceptan_reply_api_key_sin_integraciones_legadas(monkeypatch):
    bot = bots.BotContext(7, 1, "demo", "Bot Demo", "phone-1", "token-meta-ficticio")
    monkeypatch.setattr(db, "is_routing_v2_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(bots, "resolve_by_bot_id", AsyncMock(return_value=bot))
    monkeypatch.setattr(db, "get_active_bot_integration", AsyncMock(return_value=None))
    monkeypatch.setattr(
        meta_provider,
        "list_message_templates",
        AsyncMock(return_value={"data": [{"name": "bienvenida_v1", "status": "APPROVED"}]}),
    )
    monkeypatch.setattr(
        db,
        "get_bot_whatsapp_number",
        AsyncMock(return_value={"waba_id": "waba-1", "phone_number_id": "phone-1"}),
    )
    monkeypatch.setattr(db, "create_broadcast", AsyncMock(return_value=55))
    monkeypatch.setattr("app.client.process_broadcast_queue", AsyncMock())

    # 1. Con allow_campaigns=False: templates funciona, campaigns responde 403
    conn_no_camp = {"id": 9, "preset": "grok_bot", "allow_campaigns": False, "handoff_timeout_minutes": 1440}
    monkeypatch.setattr(routing_v2, "authenticate_connection_key", AsyncMock(return_value=conn_no_camp))
    cliente = TestClient(main.app)

    r_tpl = cliente.get("/api/v1/bots/7/templates", headers={"X-API-Key": "llave-gateway"})
    assert r_tpl.status_code == 200
    assert r_tpl.json()["templates"][0]["name"] == "bienvenida_v1"

    r_denied = cliente.post(
        "/api/v1/bots/7/campaigns",
        json={
            "name": "Campaña Gateway",
            "template_name": "bienvenida_v1",
            "audience": {"type": "recipients", "recipients": [{"wa_id": "5215550100044"}]},
        },
        headers={"X-API-Key": "llave-gateway"},
    )
    assert r_denied.status_code == 403

    # 2. Con allow_campaigns=True: campaigns responde 202
    conn_yes_camp = {"id": 9, "preset": "grok_bot", "allow_campaigns": True, "handoff_timeout_minutes": 1440}
    monkeypatch.setattr(routing_v2, "authenticate_connection_key", AsyncMock(return_value=conn_yes_camp))
    r_ok = cliente.post(
        "/api/v1/bots/7/campaigns",
        json={
            "name": "Campaña Gateway",
            "template_name": "bienvenida_v1",
            "audience": {"type": "recipients", "recipients": [{"wa_id": "5215550100044"}]},
        },
        headers={"Authorization": "Bearer llave-gateway"},
    )
    assert r_ok.status_code == 202
    assert r_ok.json()["campaign_id"] == 55


def _response_html(resp) -> str:
    if hasattr(resp, "body"):
        return resp.body.decode("utf-8")
    return str(getattr(resp, "content", ""))


async def test_admin_gateway_page_guarda_rota_y_desactiva(monkeypatch):
    req = types.SimpleNamespace(
        session={"user": "admin", "role": "agency_admin", "client_id": None, "name": "Admin"},
        base_url="https://asistto.example/",
    )
    bot_row = {"id": 7, "client_id": 1, "name": "Bot Grok", "client_name": "Cliente", "phone_number_id": "p1", "status": "active"}
    monkeypatch.setattr(admin.db, "get_bot", AsyncMock(return_value=bot_row))
    monkeypatch.setattr(
        routing_v2,
        "get_gateway_config",
        AsyncMock(
            return_value={
                "enabled": True,
                "webhook_url": "https://grokbot.example/hook",
                "preset": "grok_bot",
                "allow_campaigns": True,
                "has_reply_api_key": True,
                "has_hmac_secret": True,
                "connection_id": 9,
            }
        ),
    )

    page = await admin.bot_gateway_page(req, 7)
    html_out = _response_html(page)
    assert "/admin/bots/7/gateway" in html_out
    assert "https://grokbot.example/hook" in html_out
    assert "/api/v1/bots/7/reply" in html_out
    assert "/api/v1/bots/7/campaigns" in html_out
    assert "/api/v1/bots/7/media/{media_id}" in html_out

    save_mock = AsyncMock(
        return_value={
            "enabled": True,
            "webhook_url": "https://grokbot.example/hook",
            "preset": "grok_bot",
            "allow_campaigns": True,
            "reply_api_key": "rk_ficticia_123",
            "hmac_secret": "hs_ficticio_456",
            "keys_generated": True,
        }
    )
    monkeypatch.setattr(routing_v2, "save_gateway_config", save_mock)
    saved = await admin.save_bot_gateway_route(
        req,
        7,
        gateway_enabled="on",
        webhook_url="https://grokbot.example/hook",
        preset="grok_bot",
        allow_campaigns="on",
    )
    if hasattr(saved, "status_code"):
        assert saved.status_code == 200
    saved_html = _response_html(saved)
    assert "rk_ficticia_123" in saved_html
    assert "hs_ficticio_456" in saved_html
    save_mock.assert_awaited_once_with(
        7,
        webhook_url="https://grokbot.example/hook",
        preset="grok_bot",
        allow_campaigns=True,
    )

    disable_mock = AsyncMock()
    monkeypatch.setattr(routing_v2, "disable_gateway_mode", disable_mock)
    disabled = await admin.save_bot_gateway_route(
        req,
        7,
        gateway_enabled="",
        webhook_url="https://grokbot.example/hook",
        preset="grok_bot",
        allow_campaigns="",
    )
    if hasattr(disabled, "status_code"):
        assert disabled.status_code == 302
    disable_mock.assert_awaited_once_with(7)

    rotate_mock = AsyncMock(
        return_value={
            "enabled": True,
            "webhook_url": "https://grokbot.example/hook",
            "preset": "grok_bot",
            "allow_campaigns": True,
            "reply_api_key": "rk_nueva_789",
            "hmac_secret": "hs_nuevo_012",
            "keys_generated": True,
        }
    )
    monkeypatch.setattr(routing_v2, "rotate_gateway_keys", rotate_mock)
    rotated = await admin.rotate_bot_gateway_keys_route(req, 7)
    if hasattr(rotated, "status_code"):
        assert rotated.status_code == 200
    assert "rk_nueva_789" in _response_html(rotated)
    rotate_mock.assert_awaited_once_with(7)


class _FakeConnCtx:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


async def test_routing_v2_gateway_crud_helpers(monkeypatch):
    executed: list[tuple[str, tuple]] = []

    class FakeConn:
        def __init__(self):
            self.existing_conn = None
            self.secret_names: list[str] = []

        async def execute(self, sql, *args):
            executed.append((sql.strip(), args))

        async def fetchrow(self, sql, *args):
            if "INSERT INTO external_connections" in sql:
                self.existing_conn = {"id": 42, "preset": args[1], "webhook_url": args[3], "allow_campaigns": args[4], "enabled": True}
                return {"id": 42}
            if "FROM external_connections" in sql:
                return self.existing_conn
            return None

        async def fetch(self, sql, *args):
            if "FROM external_connection_secrets" in sql:
                return [{"secret_name": name} for name in self.secret_names]
            return []

    fake_conn = FakeConn()
    monkeypatch.setattr(db, "acquire", lambda: _FakeConnCtx(fake_conn))
    monkeypatch.setattr(db, "is_routing_v2_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr("app.secure_store.encrypt_secret", lambda v: f"enc:{v}")

    # Validación de URL inválida
    with pytest.raises(ValueError):
        await routing_v2.save_gateway_config(7, webhook_url="ftp://mala.example")

    # Crear configuración de Gateway genera ambas llaves y enciende routing_v2_enabled
    created = await routing_v2.save_gateway_config(
        7, webhook_url="https://grokbot.example/hook", preset="grok_bot", allow_campaigns=True
    )
    assert created["enabled"] is True
    assert created["keys_generated"] is True
    assert created["reply_api_key"].startswith("rk_")
    assert created["hmac_secret"].startswith("hs_")
    assert any("UPDATE bots SET routing_v2_enabled = TRUE" in sql for sql, _ in executed)

    # Consultar configuración devuelve estado activo
    fake_conn.secret_names = ["reply_api_key", "hmac_secret"]
    cfg = await routing_v2.get_gateway_config(7)
    assert cfg["enabled"] is True
    assert cfg["webhook_url"] == "https://grokbot.example/hook"
    assert cfg["has_reply_api_key"] is True
    assert cfg["has_hmac_secret"] is True

    # Rotar llaves genera nuevos valores
    rotated = await routing_v2.rotate_gateway_keys(7)
    assert rotated["reply_api_key"].startswith("rk_")
    assert rotated["reply_api_key"] != created["reply_api_key"]
    assert rotated["hmac_secret"].startswith("hs_")
    assert rotated["hmac_secret"] != created["hmac_secret"]

    # Desactivar apaga el flag y elimina regla manual en posición 0
    await routing_v2.disable_gateway_mode(7)
    assert any("DELETE FROM routing_rules_v2" in sql for sql, _ in executed)
    assert any("UPDATE bots SET routing_v2_enabled = FALSE" in sql for sql, _ in executed)


async def test_client_panel_gateway_sidebar_y_rutas(monkeypatch):
    session = {"user": "hannia", "role": "client_admin", "client_id": 1, "name": "Hannia"}
    layout_html = client_panel._layout("Panel", "<div id='panel-gateway'></div>", session, active_tab="gateway")
    assert "Modo Gateway" in layout_html
    assert "switchTab('gateway')" in layout_html

    req = types.SimpleNamespace(session=session)
    monkeypatch.setattr(client_panel, "_require_bot_editor", AsyncMock(return_value={"id": 212}))
    save_mock = AsyncMock(
        return_value={
            "enabled": True,
            "reply_api_key": "rk_client_123",
            "hmac_secret": "hs_client_456",
            "keys_generated": True,
        }
    )
    monkeypatch.setattr(routing_v2, "save_gateway_config", save_mock)
    r_save = await client_panel.client_gateway_save(
        req,
        212,
        gateway_enabled="on",
        webhook_url="https://grokbot.example/hook",
        preset="grok_bot",
        allow_campaigns="on",
    )
    if hasattr(r_save, "status_code"):
        assert r_save.status_code == 302
    assert session["_gateway_keys_212"]["reply_api_key"] == "rk_client_123"
    assert session["_gateway_keys_212"]["hmac_secret"] == "hs_client_456"

    rotate_mock = AsyncMock(
        return_value={
            "enabled": True,
            "reply_api_key": "rk_client_rotada",
            "hmac_secret": "hs_client_rotado",
            "keys_generated": True,
        }
    )
    monkeypatch.setattr(routing_v2, "rotate_gateway_keys", rotate_mock)
    r_rot = await client_panel.client_gateway_rotate_keys(req, 212)
    if hasattr(r_rot, "status_code"):
        assert r_rot.status_code == 302
    assert session["_gateway_keys_212"]["reply_api_key"] == "rk_client_rotada"

    disable_mock = AsyncMock()
    monkeypatch.setattr(routing_v2, "disable_gateway_mode", disable_mock)
    await client_panel.client_gateway_save(req, 212, gateway_enabled=None)
    disable_mock.assert_awaited_once_with(212)
