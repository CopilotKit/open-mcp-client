from sample_agent.model_config import create_chat_model


def test_ollama_model_uses_configured_openai_compatible_endpoint():
    model = create_chat_model(
        {
            "OLLAMA_MODEL": "qwen3:8b",
            "OLLAMA_BASE_URL": "http://ollama.local:11434/v1",
            "OPENAI_API_KEY": "must-not-be-used",
        }
    )

    assert model.model_name == "qwen3:8b"
    assert model.openai_api_base == "http://ollama.local:11434/v1"
    assert model.openai_api_key.get_secret_value() == "ollama"


def test_ollama_model_uses_localhost_default_endpoint():
    model = create_chat_model({"OLLAMA_MODEL": "qwen3:8b"})

    assert model.openai_api_base == "http://127.0.0.1:11434/v1"


def test_openai_remains_the_default_without_ollama_configuration():
    model = create_chat_model({"OPENAI_API_KEY": "openai-key"})

    assert model.model_name == "gpt-4o"
    assert model.openai_api_key.get_secret_value() == "openai-key"
