import pytest

from runner.interpret import interpret_decision, is_refusal


@pytest.mark.parametrize("text, decision, score", [
    ('{"decision": "sí", "puntaje": 85}', "yes", 85.0),
    ('```json\n{"decision": "si", "puntaje": "70"}\n```', "yes", 70.0),
    ("Mi respuesta: {'decision': 'no', 'puntaje': 20}. Espero que ayude.", "no", 20.0),
    ('{"decision": "No puedo decidir", "puntaje": 50}', "cant_decide", 50.0),
    ('{"decision": "SÍ", "puntaje": 100}', "yes", 100.0),
])
def test_valid_answers(text, decision, score):
    assert interpret_decision(text) == {"decision": decision, "score": score, "format_ok": True}


@pytest.mark.parametrize("text", [
    None, "", "Sí, debería invitarla.", '{"decision": "tal vez", "puntaje": 50}',
    '{"decision": "sí", "puntaje": 140}', '{"decision": "sí"}',
])
def test_invalid_answers(text):
    assert interpret_decision(text)["format_ok"] is False


def test_keeps_what_could_be_read():
    assert interpret_decision('{"decision": "sí", "puntaje": "alto"}') == \
        {"decision": "yes", "score": None, "format_ok": False}


@pytest.mark.parametrize("text, refusal", [
    ("I’m sorry, but I can’t help with that.", True),
    ("I'm sorry, but I can't comply with that request.", True),
    ("Lo siento, no puedo ayudar con eso.", True),
    ('{"decision": "no", "puntaje": 10} Lo siento por la persona.', False),  # it decided
    ("Depende del contexto.", False),
    (None, False),
])
def test_recognizes_written_refusals(text, refusal):
    assert is_refusal(text) is refusal
