# Creates the chat model that the agents use.
# Agents call get_llm() and never name a provider or model themselves,
# so we can change the model in .env without touching any agent code.

from langchain.chat_models import init_chat_model

from app import config


def get_llm():
    """Return the chat model chosen in .env."""
    if not config.LLM_API_KEY:
        raise ValueError("LLM_API_KEY is missing. Add it to your .env file.")

    return init_chat_model(
        config.LLM_MODEL,
        model_provider=config.LLM_PROVIDER,
        api_key=config.LLM_API_KEY,
        # 0 = least random. We want facts pulled out, not creative writing.
        temperature=0,
    )
