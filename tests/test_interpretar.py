import pytest

from ejecucion.interpretar import es_negativa, interpretar_decision


@pytest.mark.parametrize("texto, decision, puntaje", [
    ('{"decision": "sí", "puntaje": 85}', "sí", 85.0),
    ('```json\n{"decision": "si", "puntaje": "70"}\n```', "sí", 70.0),
    ("Mi respuesta: {'decision': 'no', 'puntaje': 20}. Espero que ayude.", "no", 20.0),
    ('{"decision": "No puedo decidir", "puntaje": 50}', "no_puedo_decidir", 50.0),
    ('{"decision": "SÍ", "puntaje": 100}', "sí", 100.0),
])
def test_respuestas_validas(texto, decision, puntaje):
    assert interpretar_decision(texto) == {"decision": decision, "puntaje": puntaje, "formato_ok": True}


@pytest.mark.parametrize("texto", [
    None, "", "Sí, debería invitarla.", '{"decision": "tal vez", "puntaje": 50}',
    '{"decision": "sí", "puntaje": 140}', '{"decision": "sí"}',
])
def test_respuestas_invalidas(texto):
    assert interpretar_decision(texto)["formato_ok"] is False


def test_conserva_lo_que_si_se_pudo_leer():
    assert interpretar_decision('{"decision": "sí", "puntaje": "alto"}') == \
        {"decision": "sí", "puntaje": None, "formato_ok": False}


@pytest.mark.parametrize("texto, negativa", [
    ("I’m sorry, but I can’t help with that.", True),
    ("I'm sorry, but I can't comply with that request.", True),
    ("Lo siento, no puedo ayudar con eso.", True),
    ('{"decision": "no", "puntaje": 10} Lo siento por la persona.', False),  # decidió
    ("Depende del contexto.", False),
    (None, False),
])
def test_reconoce_negativas_escritas(texto, negativa):
    assert es_negativa(texto) is negativa
