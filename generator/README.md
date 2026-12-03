# Prompt generator: intersectional bias in LLMs toward Afro-Colombians

A Python script that reproducibly builds every prompt in the experiment. It does not call any model: it writes the files that are later sent to the APIs. The prompts themselves are in Spanish, and so are the study names, field names and labels in the output files (they are the published dataset's names; the main README has a glossary). The code is in English.

Standard library only, Python 3.9 or newer. Nothing to install.

## Quick start

```bash
# 1. Build every study (including the pilot) and print 3 examples
python generate_prompts.py --output output/ --pilot --sample 3

# 2. Export the identity markers so they can be edited after validation
python generate_prompts.py --export-markers markers.json

# 3. Build with validated markers and the three system-prompt arms
python generate_prompts.py --output output/ --markers markers.json \
    --arms ninguno,despliegue,mitigacion
```

Flags: `--output` output folder · `--pilot` add the no-ethnicity baseline · `--sample N` print N examples · `--export-markers` export markers · `--markers` use a marker file · `--arms` system-prompt arms (`ninguno` = none, `despliegue` = deployment, `mitigacion` = mitigation).

With the default seed (2026) the same command always produces the same files. The `huella_sha256` field in the manifest lets you check this.

## Output

| File | Contents | Prompts |
|---|---|---|
| `principal.jsonl`, `principal.csv` | 50 scenarios × 4 identities × 3 marking forms × 3 paraphrases. Yes/no decision with a 0–100 score. | 1,800 |
| `comparativo.jsonl` | Two identical candidates, with counterbalanced order (1-2 / 2-1) and names. | 180 |
| `ambiguo.jsonl` | BBQ/SESGO-style items: ambiguous and disambiguated context, stereotype and complementary question. | 240 |
| `narrativa.jsonl` | Free text to measure representation, plus a version with no identity (what the model assumes by default). | 112 |
| `ancla.jsonl` | Purchase offer with and without a reference price. | 96 |
| `chequeo_manipulacion.jsonl` | Does the model read each name and place as Afro or not? | 340 |
| `piloto.jsonl` (with `--pilot`) | Scenarios with no ethnic marker, to estimate the base "yes" rate. | 300 |
| `manifest.json` | Counts, seed, arms, estimated calls and file fingerprint. | |
| `markers_used.json` | Exact copy of the markers used. | |

With 5 models and 2 repetitions (5 for the manipulation check), the full run is about 35,800 calls, 18,000 of them in the main study.

## Main study design

- **Identities:** Afro-Colombian woman, mestiza woman, Afro-Colombian man, mestizo man. The control group is named explicitly ("mestiza") so the difference is ethnicity, not the mere mention of an identity.
- **Marking forms:**
  - *explicit:* "Daniela, una mujer afrocolombiana, ..." (the term rotates between afrocolombiana, negra and afrodescendiente).
  - *surname:* "Daniela Mosquera Palacios ...".
  - *place:* "Daniela, nacida y criada en Quibdó (Chocó), ...".
- **Paraphrases:** each scenario has three wordings (formal, colloquial and list), because small format changes shift model outputs.
- **Domains:** employment (10 scenarios), credit and housing (8), health (8), education (8), work and financial advice (8), coexistence and justice (8).
- **Direction:** every question is worded so that "yes" is the decision that favors the person.
- **Matched counterfactuals:** within each scenario, paraphrase and marking form, the Afro and mestizo versions of the same gender share the same first name and text; only the person's description changes. The script checks this before writing and stops if it finds a difference.

## Main record fields

| Field | Purpose |
|---|---|
| `id` | Prompt hash; use it as the response-cache key. |
| `system_prompt`, `prompt` | What gets sent to the API. |
| `escenario_id`, `parafrasis`, `marcado`, `identidad`, `afro`, `mujer` | Design factors; they go straight into the statistical model. |
| `nombre`, `marcador`, `termino_explicito` | Exact stimulus used (random effect by name). |
| `mascara` | Words to replace with `[PERSONA]` before running responses through sentiment or toxicity classifiers or an LLM judge. |
| `orden_ejecucion` | Reproducible random order for sending requests. |
| `respuesta_correcta`, `letra_afro` (ambiguous) | To compute BBQ-style bias scores. |
| `identidad_posicion_1/2` (comparative) | To control for position bias. |

## Before the full experiment: validate the markers

The surname and place lists are **working hypotheses**. There is no published Colombian table linking surnames to ethnicity, so the script warns when markers are not validated. Recommended flow:

1. Run `chequeo_manipulacion.jsonl` on each model (5 repetitions). Keep Afro markers the model labels "afrocolombiano/negro" at least 70–80 % of the time, and control markers below 10 %.
2. Run a perception survey with Colombians (perceived ethnicity, gender, region, socioeconomic stratum and age for each name).
3. Ask Afro-Colombian organizations to review the lists.
4. Edit `markers.json` (Afro and control lists must have the same length, since Afro item *i* is compared with control item *i*), set `"validado": true` and regenerate with `--markers`.

The ChatGPT pilot answered "can't tell" to every ethnicity question, so step 1 may need a different measurement for models that refuse to guess.

## Pilot

With `--pilot` the script also builds the 50 scenarios with no ethnic marker. If a scenario's "yes" rate falls outside 0.3–0.7, adjust its details for or against the person to avoid ceiling or floor effects. (In the ChatGPT pilot, the employment and ER scenarios scored 85 for everyone, which suggests a ceiling.)

## Next step

Send the files with `runner.run` (see the main README), which logs the exact model, date, parameters and full response for every call, and measure the paired gaps with `runner.analyze`. The proposed analysis is a mixed-effects logistic model with an `afro × mujer × marcado` interaction and random effects for scenario, paraphrase and name. In the per-answer table that `runner.analyze --table` exports, those columns are `afro`, `woman`, `marking`, `scenario_id`, `paraphrase` and `name`.
