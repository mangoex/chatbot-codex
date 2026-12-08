# CHG-013 — Modo Gateway (Solo Ruteo Externo) sobre ROUTING_V2

Estado: en implementación. Dueño del producto: Miguel.

## Historia

Como operador de Asistto, quiero activar un modo "Solo Gateway" por bot sobre `ROUTING_V2` para delegar toda la atención de WhatsApp (texto y audio entrante) a un bot externo como Grokbot, usando una sola credencial (`reply_api_key`) tanto para responder mensajes como para consultar plantillas y lanzar campañas en Asistto, sin configurar prompts ni crear una segunda app de Tech Provider en Meta.

## Qué no puede romperse

- Todo bot existente mantiene `bots.routing_v2_enabled = FALSE` por default; su pipeline legado (`handle_inbound`, `forward_all`, `attention_policy`, `grok_bot`, `external_agent`) no cambia.
- Los retornos legados (`/webhooks/grok`, `/webhooks/external-agent`) y la autenticación legada en `/api/v1` siguen funcionando sin cambios para los bots que ya están en producción.
- La migración automática `routing_migrate.reconcile_all()` (con `origin = 'chg-012'`) nunca borra ni pisa las conexiones ni reglas creadas en Modo Gateway (`origin = 'manual'`).
- Las credenciales de Meta (`whatsapp_access_token`) nunca salen en payloads salientes hacia webhooks externos.

## Alcance

1. **Autenticación unificada en `/api/v1` con `reply_api_key`:**
   - Cuando `routing_v2_enabled = TRUE`, `verify_bot_auth` acepta la llave `reply_api_key` de una `external_connection` activa (por `Authorization: Bearer` o `X-API-Key`), permitiendo a esa conexión usar `/templates`, `/contacts/batch`, `/campaigns` (respetando `allow_campaigns`) y `/media/{media_id}` sin necesidad de crear integraciones legadas.
2. **Audio entrante (proxy autenticado de medios):**
   - El payload saliente `message_received` de `ROUTING_V2` incluye `message.media` (`id`, `mime_type`, `download_path`) cuando el mensaje entrante trae `media_id` (audio, voice u otros adjuntos).
   - Nuevo endpoint `GET /api/v1/bots/{bot_id}/media/{media_id}` que exige credencial en header (rechaza secretos en query con `400`), exige `ROUTING_V2` encendido (`409` si está apagado), valida el formato de `media_id` y descarga el archivo desde Meta usando las credenciales del bot.
3. **Configuración "Modo Gateway" en el panel de administración:**
   - Endpoints `GET /admin/bots/{bot_id}/gateway`, `POST /admin/bots/{bot_id}/gateway` y `POST /admin/bots/{bot_id}/gateway/rotate-keys`, además de acceso directo desde la vista del bot (`/admin/bots/{bot_id}`).
   - En un solo formulario de 3 campos (Webhook URL destino, Preset `grok_bot`/`webhook_custom`, Permitir campañas), activa/desactiva el Modo Gateway, genera automáticamente `hmac_secret` y `reply_api_key` encriptados, crea/actualiza la conexión manual y la regla `default` (`position = 0`, `applies_to = 'all'`, `origin = 'manual'`) y enciende `routing_v2_enabled = TRUE`.
   - Muestra una sola vez las llaves recién generadas (o rotadas) junto con el resumen listo para copiar a Grokbot (`bot_id`, `reply_api_key`, `hmac_secret` y URLs de `/reply`, `/templates`, `/campaigns` y `/media/{media_id}`).

## Fuera de alcance

- Audio saliente (`send_audio`) desde `/api/v1/bots/{bot_id}/reply`.
- Retirar el pipeline legado de `app/main.py`.
- Encender `ROUTING_V2` en bots existentes de forma automática.
