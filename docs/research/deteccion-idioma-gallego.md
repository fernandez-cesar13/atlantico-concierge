# Detección de idioma con soporte de gallego

Investigación para el issue #6 (Hito 3, métrica de idioma del Hito 7, riesgo R3 de `docs/spec.md`). Fecha de consulta de todas las fuentes: 2026-12-09.

## Pregunta

¿Qué librería de Python reconoce el gallego (ISO 639-1 `gl`), con qué precisión en mensajes cortos de chat, cómo se comporta frente al portugués y al español, y hace falta reforzarla con listas de palabras, con la pista `client_lang_hint` o con el LLM?

## Resumen

- **`langdetect` y `lingua-language-detector` no soportan gallego.** La spec (sección 5, línea de dependencias) las propone como opciones; ninguna sirve tal cual.
- **Soportan `gl`:** `py3langid`, `langid`, fastText `lid.176` (vía `fasttext-langdetect`) y CLD3 (`gcld3`/`pycld3`, sin ruedas para Python 3.12 ni Windows).
- En una prueba propia con 33 mensajes cortos, la mejor opción fue **`py3langid` restringido a `{es, en, gl}`**: 14/15 gallego, 9/10 español, 8/8 inglés, unos 0,1 ms por mensaje.
- Restringir a `{es, en, gl}` mejora mucho todas las librerías que lo permiten. Efecto secundario: un mensaje en portugués pasa a etiquetarse como `gl`.
- Los saludos de una palabra ("Hola", "Ola", "Ok") no se pueden clasificar con fiabilidad. Para ellos hacen falta la pista del cliente y el idioma del turno anterior.

## Comparativa por librería

| Librería | ¿`gl`? | Licencia | Instalación | Mantenimiento | Restringir candidatos |
|---|---|---|---|---|---|
| `langdetect` 1.0.9 | No | MIT en metadatos, Apache en clasificadores (incoherente) | Python puro, rueda de ~1 MB, depende de `six` | Última versión 2021-05-07; el PR que añade gallego (#97) sigue abierto desde 2021 | No en la API pública |
| `lingua-language-detector` 2.2.0 | No | Apache 2.0 | Rueda nativa (Rust) de ~170 MB para cp312 en Windows y Linux; 291 MB instalada | Activo (último push 2026-07-20) | Sí (`from_languages`), pero no hay gallego que elegir |
| `fasttext-langdetect` 1.2.0 + `lid.176` | Sí | Paquete MIT; modelo CC BY-SA 3.0 | Rueda Python pura de 15 kB + `numpy` + `requests`; descarga el modelo al primer uso (`lid.176.bin` 126 MB o `lid.176.ftz` 917 kB) | Paquete activo (2026-10-27); fastText oficial archivado desde 2024-03-19 | No; se puede filtrar el top-k a mano |
| `langid` 1.1.6 | Sí | BSD | Solo sdist (1,9 MB), Python puro | Sin versiones desde 2016; último push 2020 | Sí (`set_languages`) |
| `py3langid` 0.4.0 | Sí | BSD-3-Clause | Rueda Python pura de 4,6 MB (`py3-none-any`) + `numpy>=2.0` | Activo (versión 2026-09-02, último push 2026-11-20) | Sí (`set_languages`) |
| `gcld3` 3.0.13 / `pycld3` 0.22 | Sí (CLD3) | Sin licencia declarada en PyPI / Apache 2.0 | Nativo; ruedas solo para cp36-cp39, sin Windows; compilar necesita Protobuf | Sin versiones desde 2020 / 2021 | No |

### Detalle y fuentes

**langdetect.** PyPI declara 55 idiomas y el gallego no está entre ellos; la última versión es la 1.0.9 (2021-05-07) ([PyPI JSON](https://pypi.org/pypi/langdetect/json)). El PR "Add Galician profile and update README" (#97) está abierto desde 2021-12-15 ([GitHub PR #97](https://github.com/Mimino666/langdetect/pull/97), consultado con `gh pr view`). En la prueba local nunca devuelve `gl`: etiqueta el gallego como `pt`, `es`, `it` o `hr`.

**lingua-language-detector (lingua-py).** El README enumera 75 idiomas: incluye portugués y español, no gallego ([GitHub lingua-py](https://github.com/pemistahl/lingua-py), [PyPI JSON](https://pypi.org/pypi/lingua-language-detector/json)). Verificado en local: `Language` no tiene `GALICIAN`. Licencia Apache 2.0 y `requires_python >=3.12` (PyPI). Desde la 2.0 usa enlaces compilados a la implementación en Rust. El README asegura buena precisión en textos cortos y recomienda restringir los idiomas con `from_languages` (README). No hay issue abierto para añadir gallego: lo busqué en la web pero no en el buscador de issues del repo, así que no está verificado del todo. Medido en local: la rueda cp312 pesa 170 MB tanto en `win_amd64` como en `manylinux_2_17_x86_64`, y la instalación ocupa 291 MB.

**fastText `lid.176` / `fasttext-langdetect`.** El modelo reconoce 176 idiomas, entre ellos `gl`, `pt`, `es`, `an` y `ast`. `lid.176.bin` pesa 126 MB y `lid.176.ftz` 917 kB; ambos se publican con licencia CC BY-SA 3.0 ([fastText, language identification](https://fasttext.cc/docs/en/language-identification.html)). El repositorio oficial de fastText está archivado desde el 2024-03-19 ([GitHub facebookresearch/fastText](https://github.com/facebookresearch/fastText)). El paquete `fasttext` de PyPI (0.9.3, 2024-06-12) solo trae una rueda, para macOS arm64 con cp39 ([PyPI JSON](https://pypi.org/pypi/fasttext/json)). `fasttext-langdetect` 1.2.0 (2026-10-27, MIT) ya no depende de fastText: ejecuta el modelo con NumPy. `low_memory=True` usa el `.ftz`, `k=N` devuelve los N mejores, y el modelo se descarga al primer uso al directorio temporal, salvo que se fije `FTLANG_CACHE` ([PyPI JSON](https://pypi.org/pypi/fasttext-langdetect/json), [GitHub](https://github.com/zafercavdar/fasttext-langdetect)). El README de ese repositorio compara velocidad y precisión con WiLI-2018 en general, sin cifras para el gallego. La licencia CC BY-SA del modelo obliga a atribuir y a compartir con la misma licencia si se redistribuye el modelo. No es grave en un proyecto de portafolio, pero hay que documentarlo.

**langid.** El README incluye `gl` entre sus 97 idiomas y documenta `set_languages` para limitar el conjunto ([GitHub saffsd/langid.py](https://github.com/saffsd/langid.py)). La última versión es la 1.1.6, de 2016, y solo hay sdist ([PyPI JSON](https://pypi.org/pypi/langid/json)). Último push del repositorio: 2020-01-01 (`gh repo view`).

**py3langid.** Fork mantenido de langid.py. El modelo está reentrenado con una canalización reproducible, cubre 138 idiomas más la clase `zxx` (contenido no lingüístico) e incluye `gl`. Según su autor, queda primero en el conjunto de prueba de CommonLID ([GitHub adbar/py3langid](https://github.com/adbar/py3langid)). En PyPI: versión 0.4.0 del 2026-09-02, BSD-3-Clause, `requires_python >=3.10`, única dependencia `numpy>=2.0.0`, rueda `py3-none-any` de 4,6 MB ([PyPI JSON](https://pypi.org/pypi/py3langid/json)). En local, el modelo trae 142 clases, entre ellas `gl` y `pt`. No he encontrado cifras publicadas de precisión por idioma para el gallego (sin verificar).

**CLD3 (`gcld3`, `pycld3`).** `gcld3` 3.0.13 (2020) solo publica ruedas cp36 y cp38 para macOS y Linux, sin licencia declarada en PyPI ([PyPI JSON](https://pypi.org/pypi/gcld3/json)). `pycld3` 0.22 (2021, Apache 2.0) ofrece ruedas cp36 a cp39 sin Windows; compilarlo requiere Protobuf y su propio README remite a `gcld3` ([PyPI JSON](https://pypi.org/pypi/pycld3/json)). Ninguno instala limpio en Python 3.12 en Windows, así que lo descarto sin probarlo.

## Prueba local

Entorno virtual desechable fuera del repositorio, con Python 3.13 en Windows (no tenía 3.12 instalado; las ruedas de `py3langid` y `fasttext-langdetect` son `py3-none-any`, y la de lingua existe para cp312 en Windows y Linux, lo comprobé con `pip download`). El conjunto lo escribí yo: 33 mensajes de chat hotelero (15 en gallego, 10 en español, 8 en inglés), con saludos de una palabra incluidos. Es una muestra pequeña y sirve para orientar, no como benchmark.

Las cinco frases gallegas pedidas:

| Mensaje | langdetect | lingua | fastText bin | py3langid (todos) | py3langid `{es,en,gl}` |
|---|---|---|---|---|---|
| Bos días, ten aparcadoiro o hotel? | es | es | es | gl | gl |
| A que hora é o check-in? | pt | es | pt | pt | gl |
| Podo levar o meu can? | pt | pt | pt | gl | gl |
| Grazas, moi amable | hr | es | gl | gl | gl |
| Onde está a praia máis preto? | pt | pt | gl | gl | gl |

Aciertos sobre el conjunto completo:

| Configuración | gl (15) | es (10) | en (8) |
|---|---|---|---|
| langdetect (sin perfil gl) | 0 | 7 | 6 |
| lingua, todos los idiomas | 0 | 8 | 7 |
| lingua `{es,en,pt}`, contando `pt` como gl | 3 | 10 | 8 |
| fastText `lid.176.bin`, todos | 5 | 10 | 7 |
| fastText `lid.176.bin`, top-k filtrado a `{es,en,gl}` | 10 | 10 | 8 |
| fastText `lid.176.ftz`, todos | 3 | 10 | 8 |
| fastText `lid.176.ftz`, filtrado a `{es,en,gl}` | 6 | 10 | 8 |
| langid 1.1.6, todos | 7 | 7 | 7 |
| langid 1.1.6 `set_languages({es,en,gl})` | 9 | 8 | 7 |
| py3langid 0.4.0, todos | 12 | 9 | 7 |
| **py3langid 0.4.0 `set_languages({es,en,gl})`** | **14** | **9** | **8** |
| py3langid `{es,en,gl}` + lista de marcadores gallegos | 15 | 9 | 8 |

Observaciones:

- Sin restringir, el gallego se confunde sobre todo con el portugués ("A que hora é...", "Chegamos tarde... da noite") y, cuando aparecen palabras compartidas, con el español ("Tedes servizo de lavandaría?", "Bo día").
- Restringir a `{es, en, gl}` ayuda en todas las librerías que lo admiten, porque elimina el portugués, el italiano y otros vecinos. Con py3langid pasa de 12/15 a 14/15 en gallego.
- Con la restricción, el portugués se etiqueta como gallego: "Bom dia, o hotel tem estacionamento?" sale `gl` con 0,50, cuando el modelo completo dice `pt` con 0,48. La spec pide responder en inglés a otros idiomas; un huésped portugués recibiría gallego, que probablemente entienda.
- "Hola", "Ola" y "Ok" no tienen rasgos útiles. py3langid restringido devuelve probabilidades uniformes (0,333 para cada idioma) y escoge `en`. Detectar ese caso (probabilidad máxima cerca de 1/3) es una señal limpia de "no sé".
- La lista de marcadores (unha, moi, grazas, hai, non, teño, quero, onde, noite, dúas, miña...) corrige el único fallo restante. Aviso: la escribí viendo las frases de prueba, así que el 15/15 está sesgado y hay que medirlo con el conjunto de evaluación del Hito 7.
- Tiempos medidos (orientativos, en caliente): py3langid restringido, ~0,1 ms por mensaje; fastText, entre 0,5 y 2,5 ms; lingua, ~2 ms; langdetect, ~17 ms.

## ¿Hace falta el refuerzo de R3?

Sí, aunque ligero. Propuesta para `agent/core/language.py`:

1. Clasificar con `py3langid` restringido a `{es, en, gl}` y `norm_probs=True`.
2. Si la probabilidad máxima es baja (por ejemplo, menor de 0,5; el valor exacto se calibra en la evaluación) o el texto es muy corto (menos de 3 palabras), usar en este orden: el idioma del turno anterior de la conversación, `client_lang_hint` y, si no hay nada, `es`.
3. Con dos o más marcadores gallegos y un resultado `es`, forzar `gl`. Es la lista de palabras de R3, pequeña y versionada en el código.
4. Opcional, para detectar "otro idioma": pasar también el modelo completo y, si da `pt` u otro idioma con probabilidad alta **y** no hay marcadores gallegos, marcar el mensaje como "otro" y responder en inglés. Activarlo solo si la evaluación muestra que no baja la precisión en gallego, porque el modelo completo confunde gallego con portugués.
5. Pedir la etiqueta de idioma al LLM queda como último recurso, porque cuesta una llamada más. Como el prompt de sistema ya le pide responder en el idioma del huésped, alcanza con comprobar a la salida (guardrail de idioma, T6.3) que el idioma de la respuesta coincide con el detectado.

La métrica "Idioma correcto ≥ 95 %" del Hito 7 debería medirse con este mismo detector restringido, añadiendo al conjunto de evaluación casos de saludo corto y uno en portugués.

## Recomendación

Usar **`py3langid`** (BSD-3-Clause, Python puro, rueda de 4,6 MB, solo depende de `numpy>=2.0`, mantenido en 2026) con `set_languages(["es", "en", "gl"])`, más la pista `client_lang_hint`, la memoria del idioma del turno anterior para mensajes cortos o ambiguos, y una lista breve de marcadores gallegos como desempate. Hay que sustituir en la spec la mención a "langdetect o `lingua-language-detector`", porque ninguna de las dos reconoce el gallego. Como alternativa, si py3langid no rinde en la evaluación: `fasttext-langdetect` con `lid.176.bin` filtrado a los tres candidatos (126 MB descargados en tiempo de ejecución y modelo CC BY-SA 3.0). Descartadas: `langdetect` y `lingua` (no tienen gallego), `langid` (abandonado; py3langid lo sustituye) y CLD3 (sin ruedas para 3.12 ni Windows).
