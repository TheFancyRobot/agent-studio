"""Local operator settings. No scenario-controlled URLs or plugin loading."""

import os
import re
from typing import Literal

from pydantic import Field, SecretStr

from .adapters import Model, preset_model, speech_profiles, validate_http_endpoint
from .schema import Schema

Role = Literal["target", "caller", "judge", "tts", "stt"]
ROLES = ("target", "caller", "judge", "tts", "stt")


def managed_roles():
    return {
        role
        for role in ROLES
        if any(name.startswith(f"STUDIO_{role.upper()}_") for name in os.environ)
        or (role == "target" and "chat" in os.getenv("STUDIO_PLUGINS", "").split(","))
    }


class IntegrationRef(Schema):
    role: Role
    revision: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")


class IntegrationConnection(IntegrationRef):
    provider: str = Field(min_length=1, max_length=2048)
    key: SecretStr = SecretStr("")
    use_saved_key: bool = Field(default=False, exclude=True)

    def credential(self):
        secret = self.key.get_secret_value()
        if secret and not re.fullmatch(r"[!-~]{1,4096}", secret):
            raise ValueError("Check the API key.")
        return secret


class Integration(IntegrationConnection):
    model: str = Field(default="", max_length=256)
    voice: str = Field(default="", max_length=128)

    def build(self):
        role, url = self.role.upper(), self.provider
        secret = self.credential()
        if any(not text.isprintable() or text != text.strip() for text in (self.model, self.voice)):
            raise ValueError("Check the model and voice fields.")
        if role != "TTS" and self.voice:
            raise ValueError("Only caller speech uses a voice.")
        custom = url.partition(":")[0].lower() in {"http", "https"}
        if role in ("TTS", "STT"):
            if url in ("apple",) or url.startswith("wyoming://"):
                if secret or (role == "TTS" and self.model):
                    raise ValueError("Omit the API key and synthesis model for this device.")
            elif not custom and url not in ("deepgram", "elevenlabs", "openai"):
                raise ValueError("Choose a supported speech provider.")
            prefix = f"STUDIO_{role}_"
            values = {"URL": url, "MODEL": self.model, "VOICE": self.voice, "KEY": secret}
            return speech_profiles(role, {prefix + k: v for k, v in values.items() if v})["default"]
        if not self.model:
            raise ValueError("Enter a model ID.")
        if custom:
            validate_http_endpoint(url)
        elif url == "ollama":
            if secret:
                raise ValueError("Omit the API key for Ollama.")
            url = "http://127.0.0.1:11434/v1"
        else:
            if not secret:
                raise ValueError("Enter the API key for this provider.")
            return preset_model(role, url, self.model).model_copy(update={"key": self.key})
        return Model(role=role, model=self.model, url=url, key=self.key)
