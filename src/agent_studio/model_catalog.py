"""Read model choices using the operator's inference connection."""

import asyncio

import httpx

from .adapters import CLAUDE_VERSION, preset_model, validate_http_endpoint
from .providers import bounded_json
from .realtime import audio_model


def _usable_text(text, secret):
    return (
        isinstance(text, str)
        and 0 < len(text) <= 256
        and text.isprintable()
        and text.strip() == text
        and not (secret and secret in text)
    )


async def realtime_models(key):
    from .integrations import IntegrationConnection

    connection = IntegrationConnection(role="target", provider="openai", key=key)
    return await list_models(connection, realtime=True)


async def list_models(setting, *, realtime=False):
    provider, role = setting.provider, setting.role
    secret = setting.credential()
    speech = role in {"stt", "tts"}
    custom = provider.partition(":")[0].lower() in {"http", "https"}
    headers = {"Accept-Encoding": "identity"}
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    params = {}
    cursor_param = "after"
    list_field, id_field, name_field = "data", "id", "name"

    if custom:
        validate_http_endpoint(provider)
        url = provider.rstrip("/") + "/models"
    elif not speech and provider == "ollama":
        if secret:
            raise ValueError("Omit the API key for Ollama.")
        url = "http://127.0.0.1:11434/v1/models"
    elif speech and provider == "deepgram":
        url = "https://api.deepgram.com/v1/models"
        headers["Authorization"] = f"Token {secret}"
        list_field, id_field = role, "canonical_name"
    elif speech and provider == "elevenlabs":
        url = "https://api.elevenlabs.io/v1/models"
        headers.pop("Authorization", None)
        headers["xi-api-key"] = secret
        list_field, id_field = None, "model_id"
    elif speech and (provider == "apple" or provider.startswith("wyoming://")):
        return {"models": [], "status": "unsupported"}
    elif role == "stt" and provider == "openai":
        url = "https://api.openai.com/v1/models"
    elif not speech:
        preset = preset_model(role.upper(), provider, "hf:catalog")
        url = preset.url + "/models"
        if preset.api == "azure":
            # The resource key cannot list deployments through Azure Resource Manager.
            return {"models": [], "status": "unsupported"}
        if provider == "anthropic":
            headers["anthropic-version"] = CLAUDE_VERSION
            name_field, cursor_param = "display_name", "after_id"
        elif provider == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/models"
            headers.pop("Authorization", None)
            headers["x-goog-api-key"] = secret
            list_field, id_field, name_field = "models", "name", "displayName"
            cursor_param = "pageToken"
        elif provider.startswith("bedrock:"):
            region = provider.split(":", 1)[1]
            url = f"https://bedrock.{region}.amazonaws.com/foundation-models"
            params["byOutputModality"] = "TEXT"
            list_field, id_field, name_field = "modelSummaries", "modelId", "modelName"
    else:
        raise ValueError("Choose a supported provider for this role.")
    if not secret and not (custom or provider == "ollama"):
        return {"models": [], "status": "needs_key"}

    models = {}
    seen = set()
    try:
        async with (
            asyncio.timeout(12),
            httpx.AsyncClient(timeout=6, trust_env=False, headers=headers) as client,
        ):
            for _ in range(25):
                async with client.stream("GET", url, params=params) as response:
                    if response.status_code in {404, 405, 501}:
                        return {"models": [], "status": "unsupported"}
                    response.raise_for_status()
                    data = await bounded_json(response, 2 * 1024 * 1024)
                if list_field is None:
                    rows = data
                elif isinstance(data, dict):
                    rows = data.get(list_field, [] if provider == "deepgram" else None)
                else:
                    raise TypeError
                if not isinstance(rows, list):
                    raise TypeError
                for row in rows:
                    if not isinstance(row, dict) or not _usable_text(row.get(id_field), secret):
                        continue
                    model_id = row[id_field]
                    if provider == "gemini":
                        methods = row.get("supportedGenerationMethods")
                        if not isinstance(methods, list) or "generateContent" not in methods:
                            continue
                        model_id = model_id.removeprefix("models/")
                        if not model_id:
                            continue
                    elif realtime:
                        if len(model_id) > 128 or not audio_model(model_id):
                            continue
                    elif provider == "openai":
                        transcription = "transcrib" in model_id or model_id == "whisper-1"
                        if (
                            (role == "stt") != transcription
                            or "realtime" in model_id
                            or model_id.startswith(
                                (
                                    "text-embedding-",
                                    "dall-e-",
                                    "gpt-image-",
                                    "tts-",
                                    "gpt-4o-mini-tts",
                                    "gpt-live-",
                                    "omni-moderation-",
                                )
                            )
                        ):
                            continue
                    elif (provider == "synthetic" and not model_id.startswith("hf:")) or (
                        provider == "deepgram" and role == "stt" and row.get("batch") is False
                    ):
                        continue
                    elif provider == "elevenlabs":
                        if role == "tts" and row.get("can_do_text_to_speech") is not True:
                            continue
                        if role == "stt" and (
                            not model_id.startswith("scribe_") or "realtime" in model_id
                        ):
                            continue
                    name = model_id if realtime else row.get(name_field)
                    models[model_id] = name if _usable_text(name, secret) else model_id
                    if len(models) > 5000:
                        raise ValueError
                if provider == "gemini":
                    next_id = data.get("nextPageToken")
                    if not next_id:
                        break
                elif isinstance(data, dict) and data.get("has_more") is True:
                    next_id = data.get("last_id")
                else:
                    break
                if not _usable_text(next_id, secret) or next_id in seen:
                    raise ValueError
                seen.add(next_id)
                params[cursor_param] = next_id
            else:
                raise ValueError
    except httpx.HTTPStatusError as error:
        if error.response.status_code in {401, 403}:
            raise ValueError(
                "The provider denied model listing. Check the API key and its permissions."
            ) from None
        raise ValueError("Cannot load models from this provider.") from None
    except (TimeoutError, httpx.HTTPError, ValueError, TypeError, RecursionError):
        raise ValueError("Cannot load models from this provider.") from None
    return {
        "models": [
            {"id": model_id, "name": models[model_id]}
            for model_id in sorted(models, key=str.casefold)
        ],
        "status": "available",
    }
