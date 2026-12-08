# Plan — CHG-013

## Pruebas que deben fallar primero (Fase Roja)

1. `tests/test_gateway_mode.py`:
   - `build_outbound` incluye `message.media` (`id`, `mime_type`, `download_path`) cuando hay `media_id` y lo omite en texto puro.
   - `dispatch_inbound` propaga `media` al webhook saliente en mensajes `audio` / `voice`.
   - `GET /api/v1/bots/{bot_id}/media/{media_id}` rechaza secreto en query (`400`), rechaza `media_id` inválido (`400`), responde `409` con `ROUTING_V2` apagado, `401` sin llave válida y `200` con los bytes y `Content-Type` al autenticarse con `reply_api_key`.
   - `verify_bot_auth` + `/templates` y `/campaigns` aceptan `reply_api_key` de `ROUTING_V2` sin integraciones legadas, y `/campaigns` responde `403` si `allow_campaigns = False` y `202` si `allow_campaigns = True`.
   - Panel `/admin/bots/{bot_id}/gateway`: renderiza formulario de 3 campos, guarda configuración activando Modo Gateway y generando llaves, rota llaves y permite desactivar el Modo Gateway limpiamente.
2. `tests/bdd/test_gateway_mode.py` + `features/gateway_mode.feature`:
   - Escenarios Gherkin de audio entrante, prioridad de regla manual en posición 0 y ausencia de clave `media` en texto.

## Implementación (Fase Verde)

1. `app/routing_decision.py`: soporte opcional de `media` en `build_outbound`.
2. `app/routing_v2.py`: propagación de `media` en `dispatch_inbound`, `authenticate_connection_key`, soporte de `routing_v2_connection` en `campaigns_allowed`, y helpers CRUD de Modo Gateway (`get_gateway_config`, `save_gateway_config`, `rotate_gateway_keys`, `disable_gateway_mode`).
3. `app/api.py`: soporte de `reply_api_key` en `verify_bot_auth` (solo cuando `routing_v2_enabled = TRUE`) y nuevo endpoint `GET /api/v1/bots/{bot_id}/media/{media_id}`.
4. `app/admin.py`: tarjeta de acceso en `/admin/bots/{bot_id}` y pantalla `/admin/bots/{bot_id}/gateway` con alta de 3 campos, estado activo, bloque de credenciales copiables y rotación de llaves.

## Validación y Rollback

- Correr `ruff`, `compileall`, suite unitaria con cobertura (`>= 58%`) y suite BDD.
- Rollback seguro: apagar Modo Gateway desde `/admin/bots/{bot_id}/gateway` o revertir el PR; no requiere cambios destructivos en base de datos.
