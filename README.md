# Dual JBL Sound

Aplicación local-first para Debian y Ubuntu que busca enviar una fuente de
audio simultáneamente a dos dispositivos Bluetooth A2DP, sin depender de la
marca. JBL Charge 3 y JBL Go 3 son dispositivos de prueba, no restricciones de
la arquitectura.

El producto previsto incluye volumen independiente por salida, compensación de
latencia, recepción AirPlay desde un iPhone y una futura interfaz web local.

## Estado real

El repositorio se encuentra en la fase F02-001. El MVP puede listar sinks mediante
PipeWire/PulseAudio y crear, consultar y detener rutas mono o L/R temporales
hacia dos salidas mediante el CLI. El estado activo se guarda únicamente en
`$XDG_RUNTIME_DIR` para permitir start/status/stop en procesos separados.
Todavía no implementa control de volumen o latencia, receptor AirPlay ni
interfaz web.

La ruta dual fue validada por software con dos sustitutos A2DP autorizados;
audibilidad física, sincronización, JBL reales, AirPlay y latencia siguen
pendientes.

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
python -m dual_jbl_sound status
python -m dual_jbl_sound stop
```

La ruta temporal no persiste después de reiniciar y su estado no se guarda en
HOME ni en el repositorio. L/R tiene validación virtual y de transporte, pero no
implica sincronización ni audibilidad física.

La arquitectura, los requisitos, la estrategia de pruebas y el flujo de Git
están documentados en `docs/`.
