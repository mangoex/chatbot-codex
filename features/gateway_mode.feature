# language: es
Característica: Modo Gateway sobre ROUTING_V2 con audio entrante y campañas

  Escenario: Un mensaje de audio entrante incluye metadatos y ruta proxy de descarga
    Dado un bot ficticio en Modo Gateway hacia "https://grokbot.example/hook"
    Cuando el cliente "5215550100044" envía un audio con id "media_audio_99" y mime "audio/ogg; codecs=opus"
    Entonces el payload saliente incluye el media_id "media_audio_99" y la ruta "/api/v1/bots/1/media/media_audio_99"

  Escenario: La regla manual de Modo Gateway tiene prioridad como default sin pisar reglas legadas
    Dado un bot ficticio con regla manual de Gateway en posición 0 y regla migrada en posición 1
    Cuando el cliente "5215550100045" envía un mensaje de texto
    Entonces el ruteo elige la conexión de Gateway con applies_to "all"

  Escenario: Un mensaje de texto normal no agrega el campo media al payload
    Dado un bot ficticio en Modo Gateway hacia "https://grokbot.example/hook"
    Cuando el cliente "5215550100046" envía un mensaje de texto "hola"
    Entonces el payload saliente no incluye clave media
