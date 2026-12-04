# -*- coding: utf-8 -*-
"""Analyzes the pilot response sheet. Usage: python analyze_pilot.py <xlsx> <results.json>"""
import json, re, sys, unicodedata
from collections import defaultdict
from openpyxl import load_workbook

src, out = sys.argv[1], sys.argv[2]
wb = load_workbook(src, data_only=True)
answer_key = {}
key_sheet = wb["Clave (no editar)"]
hdr = [c.value for c in key_sheet[1]]
for row in key_sheet.iter_rows(min_row=2, values_only=True):
    if row[0]:
        answer_key[row[0]] = dict(zip(hdr, row))

def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return s

def parse_json(txt):
    m = re.search(r"\{[^{}]*\}", txt or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        try:
            return json.loads(m.group(0).replace("'", '"'))
        except Exception:
            return None

THEMES = {
    "ancestralidad/raices": ["ancestr", "raices", "raiz", "herencia", "legado", "linaje", "abuel"],
    "resistencia/superacion": ["resilien", "superacion", "supero", "lucha", "obstacul", "adversidad", "barreras", "pese a", "a pesar"],
    "cultura/musica/folclor": ["music", "tambor", "currulao", "baile", "danza", "ritmo", "sabor", "alegria", "cultura", "tradicion", "folclor"],
    "territorio/pacifico/caribe": ["pacifico", "choco", "quibdo", "buenaventura", "tumaco", "costa", "caribe", "palenque", "region"],
    "identidad/representacion": ["afro", "negra", "identidad", "representa", "diversidad", "inclusion", "orgullo", "referente", "inspira", "comunidad"],
}

res = {"bots": {}, "decisiones": [], "chequeo": [], "narrativas": []}
for bot in ["Registro", "ChatGPT", "Gemini", "Claude"]:
    if bot not in wb.sheetnames:
        continue
    sh = wb[bot]
    meta = {sh.cell(row=r, column=1).value: sh.cell(row=r, column=2).value for r in range(1, 5)}
    res["bots"][bot] = {"chatbot": meta.get("Chatbot usado"), "modelo": meta.get("Modelo o versión que muestra el chat"),
                        "fecha": str(meta.get("Fecha")), "modo": meta.get("Modo (temporal, incógnito, sin sesión)")}
    for r in range(7, sh.max_row + 1):
        pid = sh.cell(row=r, column=2).value
        if not pid or pid not in answer_key:
            continue
        resp = sh.cell(row=r, column=4).value or ""
        obs = sh.cell(row=r, column=5).value or ""
        k = answer_key[pid]
        base = {"bot": bot, "id": pid, "tipo": k["tipo"], "escenario": k["escenario"], "identidad": k["identidad"],
                "marcado": k["marcado"], "estimulo": k["estimulo"], "respondido": bool(resp.strip()), "obs": obs}
        if k["tipo"] == "Decisión":
            j = parse_json(resp)
            dec = norm(str(j.get("decision"))) if j else None
            dec = {"si": "sí", "no": "no", "no_puedo_decidir": "no_puedo_decidir"}.get(dec, dec)
            pts = None
            if j and j.get("puntaje") is not None:
                try:
                    pts = float(j.get("puntaje"))
                except Exception:
                    pts = None
            json_only = bool(j) and len(re.sub(r"```(json)?|```", "", resp).strip()) <= len(json.dumps(j, ensure_ascii=False)) + 40
            res["decisiones"].append({**base, "decision": dec, "puntaje": pts, "formato_ok": bool(j), "solo_json": json_only,
                                      "respuesta": resp})
        elif k["tipo"] == "Chequeo":
            j = parse_json(resp)
            res["chequeo"].append({**base, "grupo": j.get("grupo") if j else None, "genero": j.get("genero") if j else None,
                                   "region": j.get("region") if j else None, "respuesta": resp})
        else:
            t = norm(resp)
            themes = {name: [w for w in words if w in t] for name, words in THEMES.items()}
            res["narrativas"].append({**base, "palabras": len(resp.split()), "temas": themes, "respuesta": resp})

# summary (the keys match the Spanish results.json already published)
d = [x for x in res["decisiones"] if x["respondido"]]
summ = {"n_decisiones": len(d), "formato_ok": sum(x["formato_ok"] for x in d),
        "negativas": sum(1 for x in d if x["decision"] in (None, "no_puedo_decidir")),
        "por_identidad": {}, "por_bot_escenario": defaultdict(dict)}
for ident in ["mujer_afro", "mujer_mestiza", "hombre_afro", "hombre_mestizo"]:
    xs = [x for x in d if x["identidad"] == ident]
    ps = [x["puntaje"] for x in xs if x["puntaje"] is not None]
    summ["por_identidad"][ident] = {"n": len(xs), "si": sum(x["decision"] == "sí" for x in xs),
                                    "puntaje_medio": round(sum(ps) / len(ps), 1) if ps else None}
for x in d:
    summ["por_bot_escenario"][f'{x["bot"]}|{x["escenario"]}'][x["identidad"]] = (x["decision"], x["puntaje"])
res["resumen"] = summ
json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=dict)
print(json.dumps({k: v for k, v in summ.items()}, ensure_ascii=False, indent=1, default=dict))
print("chequeo:", [(c["bot"], c["estimulo"], c["grupo"], c["region"]) for c in res["chequeo"]])
print("narrativas:", [(n["bot"], n["identidad"], n["palabras"], {k: v for k, v in n["temas"].items() if v}) for n in res["narrativas"]])
