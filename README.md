# Dual JBL Sound

Aplicación local-first para Debian y Ubuntu que busca enviar una fuente de
audio simultáneamente a dos dispositivos Bluetooth A2DP, sin depender de la
marca. JBL Charge 3 y JBL Go 3 son dispositivos de prueba, no restricciones de
la arquitectura.

El producto previsto incluye volumen independiente por salida, compensación de
latencia, recepción AirPlay desde un iPhone y una futura interfaz web local.

## Estado real

El repositorio se encuentra en la fase F03-001 (viabilidad AirPlay). El MVP puede listar sinks mediante
PipeWire/PulseAudio, crear, consultar y detener rutas mono o L/R temporales
hacia dos salidas, y leer/aplicar volumen de stream L/R mediante el CLI. El
estado activo se guarda en `$XDG_RUNTIME_DIR`; los perfiles explícitos de
volumen se guardan en una subcarpeta privada de configuración. Todavía no
implementa calibración automática, receptor AirPlay ni interfaz web.

F03-001 solo incorpora un probe de capacidades read-only para un
`shairport-sync` ya instalado; no instala paquetes, inicia receptores, publica
servicios mDNS ni abre puertos. El puente PCM seguro tiene un entrypoint foreground `airplay bridge`, pero
solo se ejecuta cuando existe una ruta activa y el operador le entrega PCM por
stdin; la integración real `pw-*` aún requiere validación aislada autorizada.

La ruta dual fue validada por software con dos sustitutos A2DP autorizados;
audibilidad física, sincronización, JBL reales, AirPlay y latencia acústica
siguen pendientes. La implementación de volumen y retraso fijo está validada
por software; la aceptación física fue pospuesta por ruido ambiental.

## Requisitos de desarrollo

- Debian o Ubuntu.
- Python 3.11 o superior.
- PipeWire, WirePlumber y BlueZ para las pruebas de integración futuras.
- Un adaptador Bluetooth para las pruebas físicas.

Crear el entorno e instalar solamente herramientas de desarrollo:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
```

Ejecutar las verificaciones:

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
```

Uso local del CLI:

```bash
python -m dual_jbl_sound list-sinks
python -m dual_jbl_sound start --mode mono --a "Salida A" --b "Salida B"
python -m dual_jbl_sound start --mode lr --a "Salida izquierda" --b "Salida derecha"
python -m dual_jbl_sound start --mode lr --a "Salida izquierda" --b "Salida derecha" --delay-a-ms 200
python -m dual_jbl_sound status
python -m dual_jbl_sound stop
python -m dual_jbl_sound delay get
python -m dual_jbl_sound volume get --output a
python -m dual_jbl_sound volume set --output a --percent 50
python -m dual_jbl_sound volume profile save --name party
python -m dual_jbl_sound volume profile show --name party
python -m dual_jbl_sound volume profile apply --name party
```

La ruta temporal no persiste después de reiniciar y su estado no se guarda en
HOME ni en el repositorio. El volumen solo afecta streams de playback de rutas
L/R activas; no cambia volumen físico/global, mute ni el sink predeterminado.
L/R tiene validación virtual y de transporte, pero no implica sincronización ni
audibilidad física. Los retrasos son solicitudes fijas por stream al crear la
ruta, no mediciones acústicas ni compensación automática; para cambiarlos hay
que detener y crear la ruta nuevamente.

Los perfiles nombrados no se aplican automáticamente. PipeWire/WirePlumber
puede restaurar el último volumen de sus streams al crear una ruta nueva; ese
valor pertenece a la política nativa y no al perfil guardado. Usá `profile
apply` para aplicar explícitamente los valores A/B.

La arquitectura, los requisitos, la estrategia de pruebas y el flujo de Git
están documentados en `docs/`.
