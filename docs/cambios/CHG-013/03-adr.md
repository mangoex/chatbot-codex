# ADR — Modo Gateway manual sobre ROUTING_V2 y proxy de audio entrante

## Contexto

Para conectar múltiples bots de plataformas externas (como Grokbot) reutilizando la misma App Tech Provider de Meta en Asistto, el operador necesita un alta simple (URL destino + permiso de campañas) sin configurar prompts de IA ni integraciones legadas. Además, los bots externos necesitan recibir notas de voz/audio y lanzar campañas contra las plantillas de Asistto con una sola credencial.

## Decisión

1. **Origen `manual` y posición `0` en `routing_rules_v2`:**
   - El Modo Gateway guarda su conexión en `external_connections` con `origin = 'manual'` y su regla `default` en `routing_rules_v2` con `position = 0`, `match_kind = 'default'`, `applies_to = 'all'` y `origin = 'manual'`.
   - `routing_migrate.reconcile_all()` genera posiciones `>= 1` con `origin = 'chg-012'`, por lo que nunca colisiona ni sobreescribe una configuración de Modo Gateway.
2. **Autenticación unificada en `verify_bot_auth`:**
   - Cuando `routing_v2_enabled = TRUE`, `verify_bot_auth` consulta `routing_v2.authenticate_connection_key(bot_id, secret)` además de las integraciones legadas. Si coincide, guarda `auth_source = "routing_v2_connection"` y `routing_v2_connection` en `request.state`, permitiendo que `campaigns_allowed` aplique exactamente `allow_campaigns` de esa conexión.
3. **Proxy de audio entrante en lugar de exponer tokens de Meta o transcribir en Asistto:**
   - El webhook `message_received` añade `message.media = {id, mime_type, download_path}` cuando existe `media_id`.
   - El bot externo descarga los bytes mediante `GET /api/v1/bots/{bot_id}/media/{media_id}` usando su misma `reply_api_key`. Asistto delega en `whatsapp_client.download_media` (que valida host confiable de Meta y tope de 16 MB).

## Alternativas descartadas

- **Crear una segunda Meta App Tech Provider:** duplica App Review, Embedded Signup y mantenimiento sin resolver el ruteo.
- **Enviar el `whatsapp_access_token` o URL temporal de Meta en el webhook:** filtra credenciales sensibles y las URLs de Meta requieren el token Bearer para descargarse.
- **Transcribir audio en Asistto antes de reenviar:** añade latencia, costo de LLM/Whisper en Asistto y acopla el gateway a decisiones del bot externo.

## Consecuencias

- Un bot en Modo Gateway solo necesita `reply_api_key` y `hmac_secret` para operar completamente (recibir texto/audio, descargar audio, contestar en `/reply`, consultar `/templates` y lanzar `/campaigns`).
- Al desactivar el Modo Gateway desde el panel, se deshabilita la conexión manual, se elimina la regla `position = 0` (`origin = 'manual'`) y se apaga `routing_v2_enabled = FALSE`, dejando intacta cualquier configuración legada.
