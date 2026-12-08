"""Escenarios BDD del Modo Gateway sobre ROUTING_V2 (CHG-013)."""
from __future__ import annotations

import pytest
from pytest_bdd import given, scenarios, then, when
from pytest_bdd.parsers import parse

from app.routing_decision import LiveConnection, LiveRule, build_outbound, decide

scenarios("../../features/gateway_mode.feature")

pytestmark = pytest.mark.bdd


@pytest.fixture
def ctx():
    return {}


@given(parse('un bot ficticio en Modo Gateway hacia "{url}"'))
def bot_gateway(url: str, ctx):
    conn = LiveConnection(id=9, preset="grok_bot", enabled=True, webhook_url=url, allow_campaigns=True)
    rule = LiveRule(
        position=0,
        match_kind="default",
        match_value="",
        handler="grok_bot",
        connection_id=9,
        applies_to="all",
        record_history=True,
    )
    ctx["rules"] = [rule]
    ctx["connections"] = {9: conn}


@given("un bot ficticio con regla manual de Gateway en posición 0 y regla migrada en posición 1")
def bot_gateway_y_migrada(ctx):
    conn_gw = LiveConnection(
        id=9, preset="grok_bot", enabled=True, webhook_url="https://grokbot.example/hook", allow_campaigns=True
    )
    conn_old = LiveConnection(
        id=10, preset="kiwipos", enabled=True, webhook_url="https://kiwi.example/hook", allow_campaigns=False
    )
    ctx["rules"] = [
        LiveRule(0, "default", "", "grok_bot", 9, "all", True),
        LiveRule(1, "default", "", "external_agent", 10, "text", False),
    ]
    ctx["connections"] = {9: conn_gw, 10: conn_old}


@when(parse('el cliente "{wa_id}" envía un audio con id "{media_id}" y mime "{mime}"'))
def envia_audio(wa_id: str, media_id: str, mime: str, ctx):
    chosen = decide(ctx["rules"], ctx["connections"], wa_id)
    ctx["decision"] = chosen
    ctx["payload"] = build_outbound(
        bot_id=1,
        wa_id=wa_id,
        message_id="wamid.audio",
        message_type="audio",
        text="",
        name="Cliente",
        tags=[],
        decision=chosen,
        connection=ctx["connections"].get(chosen.connection_id),
        media={"id": media_id, "mime_type": mime, "download_path": f"/api/v1/bots/1/media/{media_id}"},
    )


@when(parse('el cliente "{wa_id}" envía un mensaje de texto'))
def envia_texto_simple(wa_id: str, ctx):
    ctx["decision"] = decide(ctx["rules"], ctx["connections"], wa_id)


@when(parse('el cliente "{wa_id}" envía un mensaje de texto "{texto}"'))
def envia_texto_con_contenido(wa_id: str, texto: str, ctx):
    chosen = decide(ctx["rules"], ctx["connections"], wa_id)
    ctx["decision"] = chosen
    ctx["payload"] = build_outbound(
        bot_id=1,
        wa_id=wa_id,
        message_id="wamid.txt",
        message_type="text",
        text=texto,
        name="Cliente",
        tags=[],
        decision=chosen,
        connection=ctx["connections"].get(chosen.connection_id),
    )


@then(parse('el payload saliente incluye el media_id "{media_id}" y la ruta "{ruta}"'))
def verifica_media(media_id: str, ruta: str, ctx):
    media = ctx["payload"]["message"].get("media")
    assert media is not None
    assert media["id"] == media_id
    assert media["download_path"] == ruta


@then(parse('el ruteo elige la conexión de Gateway con applies_to "{applies_to}"'))
def verifica_gateway(applies_to: str, ctx):
    assert ctx["decision"].handler == "grok_bot"
    assert ctx["decision"].connection_id == 9
    assert ctx["decision"].applies_to == applies_to


@then("el payload saliente no incluye clave media")
def verifica_sin_media(ctx):
    assert "media" not in ctx["payload"]["message"]
