# Gate.io Listing Dashboard

Esta herramienta de línea de comandos se conecta a la API pública de Gate.io para
identificar tokens listados recientemente y mostrar métricas relevantes.

## Funcionalidades

- **Panel A** – Tokens listados en los últimos _N_ días junto con los pares disponibles.
- **Panel B** – Para cada token: capitalización de mercado (si Gate.io la expone),
  volumen negociado en 24 h y disponibilidad de contratos de futuros.
- **Panel C** – Alertas cuando un token presenta un aumento significativo de volumen
  acompañado de subidas de precio en el intervalo configurado.

## Requisitos

- Python 3.12 o superior.
- Conexión de red con acceso a `https://api.gateio.ws/`.
- `pytest` (solo para ejecutar las pruebas unitarias).

## Instalación

No se requiere instalación: el paquete está listo para ejecutarse directamente desde el
repositorio. Si se desea instalar dependencias opcionales, utilizar un entorno virtual
recomendado.

## Uso

```bash
python -m gate_dashboard --days 30 --interval 1h --volume-multiplier 2 --price-change 2
```

Parámetros principales:

- `--days`: ventana de días para considerar un token como recién listado (por defecto 30).
- `--interval`: intervalo de velas para las alertas de volumen (por defecto `1h`).
- `--volume-multiplier`: factor mínimo por el que el volumen debe multiplicarse respecto a la vela anterior para generar una alerta (por defecto `2.0`).
- `--price-change`: incremento mínimo de precio (en %) necesario para acompañar el aumento de volumen (por defecto `2.0`).
- `--timeout`: tiempo máximo de espera por petición HTTP.

## Pruebas

```bash
pytest
```

> **Nota:** En entornos sin acceso saliente, las peticiones HTTP fallarán con un error
> `403 Forbidden`. En ese caso, el panel mostrará el mensaje de error correspondiente.
