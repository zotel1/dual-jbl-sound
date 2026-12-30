# Dual JBL Sound

Aplicación local-first para Debian y Ubuntu que busca enviar una fuente de
audio simultáneamente a dos dispositivos Bluetooth A2DP, sin depender de la
marca. JBL Charge 3 y JBL Go 3 son dispositivos de prueba, no restricciones de
la arquitectura.

El producto previsto incluye volumen independiente por salida, compensación de
latencia, recepción AirPlay desde un iPhone y una futura interfaz web local.

## Estado real

El repositorio se encuentra en la fase de fundación. El MVP actual puede listar
sinks mediante `pactl`, seleccionar consultas y persistir configuración local.
Todavía no implementa el motor PipeWire, reproducción simultánea, control de
volumen o latencia, receptor AirPlay ni interfaz web.

La compatibilidad Bluetooth, AirPlay y la sincronización física están pendientes
de validación con dispositivos reales.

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

La arquitectura, los requisitos, la estrategia de pruebas y el flujo de Git
están documentados en `docs/`.
