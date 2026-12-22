# Cinder Trace Auditor: guía en español

Documentación complementaria. La referencia principal está en inglés en el
[README](../../README.md) y en la carpeta [docs](..). Si algo difiere, manda la
versión en inglés.

## Qué es

Un procesador de trazas local y acotado para el OpenAI Agents SDK para Python.
Por cada flujo de trabajo responde dos preguntas: qué tipos de operaciones
terminaron y qué merece una revisión. Entrega solo conteos y banderas. No copia
prompts, argumentos ni resultados de herramientas, nombres, metadatos ni textos
de error.

Es un proyecto independiente de Cinder Security. No tiene asociación,
certificación ni aprobación de OpenAI.

## Qué no es

- No es una plataforma de observabilidad ni guarda el contenido de las trazas.
- No bloquea herramientas ni aplica políticas: solo observa eventos del SDK.
- No comprueba efectos fuera de la traza. Una llamada a herramienta contada no
  prueba que la acción externa haya ocurrido.
- Una bandera `review` es una señal para revisar, no un veredicto de seguridad.

## Requisitos

- Python 3.10 a 3.13.
- `openai-agents` 0.20.0 o posterior.
- Sin GPU, sin clave de API y sin servicios externos para pruebas y ejemplos.

## Instalación

Desde PyPI:

```bash
python -m pip install cinder-trace-auditor
```

O desde el código:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

Detalles en [INSTALL.md](../INSTALL.md).

## Uso

### Junto a los procesadores existentes (recomendado en aplicaciones)

```python
from agents.tracing import add_trace_processor
from cinder_trace import TraceAuditor

audit = TraceAuditor(capacity=128, max_spans=2048)
add_trace_processor(audit)
# ... tu aplicación ejecuta agentes ...
resultado = audit.drain()   # reportes, pérdidas y trazas activas
```

El exportador de OpenAI y cualquier otro procesador siguen funcionando igual y
siguen recibiendo los datos que ya recibían.

### Como único procesador (proceso dedicado)

`set_trace_processors([audit])` reemplaza todos los procesadores del proceso,
incluido el exportador por defecto de OpenAI. Úsalo solo en un proceso aparte,
por ejemplo para pruebas o auditorías locales.

## Cómo leer los resultados

`drain()` devuelve:

- `reports`: un reporte por traza terminada, en orden de finalización.
- `losses`: contadores de lo que no se pudo registrar (por ejemplo
  `evicted_traces`, `overwritten_reports`, `internal_errors`).
- `active`: trazas que siguen abiertas.

Campos de cada reporte:

| Campo | Significado |
|---|---|
| `end` | `end` (normal), `evicted` (se cerró por límite) o `shutdown` |
| `spans` | Conteo de spans terminados por tipo |
| `errors` | Spans con error |
| `guardrails_triggered` | Guardrails activados (puede indicar un control que funcionó) |
| `missing_parents` | Spans cuyo padre no se vio iniciar |
| `unfinished` | Spans que iniciaron y no terminaron |
| `truncated` | Se superó `max_spans` |
| `duplicate_start` | Inicio repetido de traza o span |
| `internal_errors` | Fallas dentro del auditor en esa traza |
| `trace_complete` | `true` si la traza terminó normal, sin spans abiertos, huérfanos ni truncados |
| `consumption` | Métricas de consumo (ver abajo) |
| `findings` | Hallazgos de consumo con código, severidad, valor y umbral |
| `review` | `true` si algo de lo anterior ocurrió, hay hallazgos o la traza no terminó normal |

Revisa siempre `losses` y `active` antes de concluir algo. Una lista de reportes
vacía no demuestra que todo salió bien.

## Consumo y denial of wallet

Cada reporte trae un bloque `consumption` con metadatos y conteos: llamadas al
modelo, tokens de entrada y salida por llamada y totales, relación
salida/entrada, llamadas a herramientas, turnos y duración. Los tokens salen de
`usage["input_tokens"]` y `usage["output_tokens"]` de los spans `generation` y
`response`. Los spans `task` y `turn` repiten esos tokens como totales y no se
suman otra vez.

Hallazgos (el auditor solo observa, no bloquea):

| Código | Severidad | Se activa cuando | Por defecto |
|---|---|---|---|
| `LOOP` | high | La misma herramienta con los mismos argumentos N veces seguidas | 3 |
| `TOOL_STORM` | medium | Más de X llamadas a herramientas en la traza | 50 |
| `BUDGET_EXCEEDED` | high | Tokens de entrada más salida por encima del presupuesto | 200,000 |
| `OUTPUT_AMPLIFICATION` | medium | Una llamada con más de 10 tokens de salida por token de entrada y al menos 1,000 de salida | 10.0 y 1,000 |
| `MISSING_SPANS` | medium | Spans abiertos o huérfanos al cerrar la traza | siempre |

```python
from cinder_trace import ConsumptionPolicy, TraceAuditor

audit = TraceAuditor(policy=ConsumptionPolicy(token_budget=50_000, max_tool_calls=20))
```

Un umbral en `None` apaga esa revisión. LOOP compara un resumen con clave del
nombre y los argumentos de la herramienta; no guarda los argumentos. Si
`RunConfig.trace_include_sensitive_data` está apagado, el SDK no registra los
argumentos, esas llamadas se cuentan en `tool_calls_without_args` y LOOP no se
activa. Detalles y razones de cada umbral en el
[README](../../README.md#consumption--denial-of-wallet).

## Privacidad

- Solo lee IDs, el tipo de span, si un guardrail se activó, si un span tiene
  error (sin leer el error), los dos conteos de tokens de cada llamada al modelo
  y, para comparar llamadas, el nombre y los argumentos de cada herramienta, que
  se convierten en un resumen con clave y se descartan.
- Los IDs se guardan como resúmenes BLAKE2b con una clave aleatoria por
  instancia, solo mientras la traza está activa. Nunca salen en los reportes.
- No usa red, no escribe archivos y no crea hilos.
- Los conteos agregados sí pueden revelar patrones de uso: trátalos como datos
  operativos internos.

Política completa: [PRIVACY.md](../PRIVACY.md).

## Límites de memoria

| Parámetro | Valor por defecto | Qué pasa al llegar al límite |
|---|---|---|
| `max_active` | igual a `capacity` | Se cierra la traza activa más antigua como `evicted` |
| `capacity` | 128 | Se sobrescribe el reporte en espera más antiguo |
| `max_spans` | 2048 | La traza se marca `truncated` |

Llama a `drain()` con regularidad para no perder reportes.

## Pruebas y ejemplos

```bash
python -m unittest discover -s tests -v
python demo.py | diff -u example.json -
python examples/basic_add_processor.py
python examples/offline_runner.py
python examples/drain_to_jsonl.py
python examples/denial_of_wallet.py
```

Ningún ejemplo llama a un modelo real ni usa la red. Más en
[examples/README.md](../../examples/README.md).

## Seguridad y soporte

- Vulnerabilidades: en privado, según [SECURITY.md](../../SECURITY.md).
- Dudas y errores: issues de GitHub, según [SUPPORT.md](../../SUPPORT.md).
- Contribuir: [CONTRIBUTING.md](../../CONTRIBUTING.md) (en inglés).

## Licencia

Apache License 2.0. Ver [LICENSE](../../LICENSE) y [NOTICE](../../NOTICE).
