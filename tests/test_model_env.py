import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-test"))
from server import resolve_model_name  # noqa: E402


def test_llm_model_wins_over_openai_model():
    env = {"LLM_MODEL": "from-llm", "OPENAI_MODEL": "from-openai"}
    assert resolve_model_name(env.get, "") == "from-llm"


def test_openai_model_is_used_when_llm_model_is_empty():
    env = {"OPENAI_MODEL": "from-openai"}
    assert resolve_model_name(env.get, "") == "from-openai"


def test_ini_and_default():
    assert resolve_model_name(lambda _key: "", "from-ini") == "from-ini"
    assert resolve_model_name(lambda _key: "", "") == "glm-5.3-flash"
