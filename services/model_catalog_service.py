from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Any

from contracts.models import (
    ModelCatalogCapabilities,
    ModelCatalogDefaults,
    ModelCatalogSource,
    ModelCatalogView,
)
from services.account_service import account_service
from services.config import config
from utils.helper import CODEX_IMAGE_MODEL, WEB_IMAGE_MODELS


FALLBACK_CHAT_MODELS = [
    "gpt-5.6",
    "auto",
]

FALLBACK_IMAGE_MODELS = list(WEB_IMAGE_MODELS)


def _normalize_list(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    values: list[str] = []
    seen: set[str] = set()
    for item in raw:
        value = str(item or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        values.append(value)
    return values


def _settings_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _configured_chat_models(settings: dict[str, Any]) -> list[str]:
    catalog = _settings_dict(settings.get("model_catalog"))
    explicit = _normalize_list(catalog.get("chat_models"))
    if explicit:
        return explicit

    combined: list[str] = []
    for key in ("base_chat_models", "specialized_chat_models", "image_capable_chat_models"):
        for model in _normalize_list(catalog.get(key)):
            if model not in combined:
                combined.append(model)
    return combined


def _configured_image_models(settings: dict[str, Any]) -> list[str]:
    image_generation = _settings_dict(settings.get("image_generation"))
    catalog = _settings_dict(settings.get("model_catalog"))
    for source in (
        catalog.get("image_models"),
        image_generation.get("model_options"),
        catalog.get("image_api_models"),
        image_generation.get("supported_models"),
    ):
        models = _normalize_list(source)
        if models:
            return models
    return []


def _image_models_from_accounts(accounts: list[dict[str, Any]]) -> list[str]:
    available_accounts = [
        account
        for account in accounts
        if isinstance(account, dict) and account_service._is_image_account_available(account)
    ]
    if not available_accounts:
        return []

    models = list(WEB_IMAGE_MODELS)
    codex_types = {
        normalized
        for account in available_accounts
        if account_service._normalize_source_type(account.get("source_type")) == "codex"
        and (normalized := account_service._normalize_account_type(account.get("type")))
    }

    if codex_types & {"Plus", "Team", "Pro"}:
        models.append(CODEX_IMAGE_MODEL)
    for plan_type in ("Plus", "Team", "Pro"):
        if plan_type in codex_types:
            models.append(f"{plan_type.lower()}-{CODEX_IMAGE_MODEL}")
    return models


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


class ModelNotAllowedError(ValueError):
    """Raised when a request names a model disabled by the model catalog."""

    def __init__(self, model: str, kind: str) -> None:
        self.model = model
        self.kind = kind
        super().__init__(f"model '{model}' is not available")


def _generated_at() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _revision(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


class ModelCatalogService:
    """Build the model facts shared by management and OpenAI-compatible APIs."""

    def _catalog_facts(self) -> dict[str, Any]:
        settings = config.get()
        configured_chat_models = _configured_chat_models(settings)
        configured_image_models = _configured_image_models(settings)

        chat_source = "config" if configured_chat_models else "fallback"
        chat_models = _unique(configured_chat_models or list(FALLBACK_CHAT_MODELS))

        if configured_image_models:
            image_source = "config"
            image_models = _unique(configured_image_models)
        else:
            account_models = _image_models_from_accounts(account_service.list_accounts())
            image_source = "accounts" if account_models else "fallback"
            image_models = _unique(account_models or list(FALLBACK_IMAGE_MODELS))

        catalog_settings = _settings_dict(settings.get("model_catalog"))
        explicit_chat = _normalize_list(catalog_settings.get("chat_models"))
        explicit_image = _normalize_list(catalog_settings.get("image_models"))
        if not explicit_image:
            image_generation = _settings_dict(settings.get("image_generation"))
            explicit_image = _normalize_list(image_generation.get("model_options"))

        available_chat_models = _unique([
            *explicit_chat,
            *chat_models,
            *FALLBACK_CHAT_MODELS,
        ])
        available_image_models = _unique([
            *explicit_image,
            *image_models,
            *FALLBACK_IMAGE_MODELS,
        ])

        return {
            "settings": settings,
            "chat_models": chat_models,
            "image_models": image_models,
            "chat_source": chat_source,
            "image_source": image_source,
            "available_chat_models": available_chat_models,
            "available_image_models": available_image_models,
        }

    def view(self) -> ModelCatalogView:
        facts = self._catalog_facts()
        chat_models = facts["chat_models"]
        image_models = facts["image_models"]
        chat_source = facts["chat_source"]
        image_source = facts["image_source"]
        available_chat_models = facts["available_chat_models"]
        available_image_models = facts["available_image_models"]

        all_models = _unique([*chat_models, *image_models])
        high_resolution_models = [
            model
            for model in image_models
            if model == CODEX_IMAGE_MODEL or model.endswith(f"-{CODEX_IMAGE_MODEL}")
        ]
        gif_models = [
            model
            for model in _normalize_list(facts["settings"].get("gif_models"))
            if model in image_models
        ]
        defaults = {
            "chat_model": "auto" if "auto" in chat_models else chat_models[0],
            "image_model": "gpt-image-2" if "gpt-image-2" in image_models else image_models[0],
        }
        capabilities = {
            "image_upscale": bool(facts["settings"].get("image_upscale_enabled")),
            "high_resolution_image_models": high_resolution_models,
            "gif_models": gif_models,
            "image_max_n": config.image_max_n,
        }
        source = {"chat": chat_source, "image": image_source}
        revision_payload = {
            "chat_models": chat_models,
            "image_models": image_models,
            "defaults": defaults,
            "capabilities": capabilities,
            "source": source,
        }

        return ModelCatalogView(
            generated_at=_generated_at(),
            revision=_revision(revision_payload),
            chat_models=tuple(chat_models),
            image_models=tuple(image_models),
            all_models=tuple(all_models),
            available_chat_models=tuple(available_chat_models),
            available_image_models=tuple(available_image_models),
            defaults=ModelCatalogDefaults(**defaults),
            capabilities=ModelCatalogCapabilities(
                image_upscale=capabilities["image_upscale"],
                high_resolution_image_models=tuple(high_resolution_models),
                gif_models=tuple(gif_models),
                image_max_n=capabilities["image_max_n"],
            ),
            source=ModelCatalogSource(**source),
        )

    def ensure_model_allowed(self, kind: str, model: str) -> None:
        """Raise ModelNotAllowedError when the model is disabled in the catalog.

        Enforcement only applies to the kind whose explicit ``model_catalog``
        list has been saved (non-empty). With no explicit selection the catalog
        follows auto-discovery and never blocks requests, so deploying this
        feature changes nothing until an admin actually fixes a selection.
        """
        model_id = str(model or "").strip()
        if not model_id:
            return
        facts = self._catalog_facts()
        catalog_settings = _settings_dict(facts["settings"].get("model_catalog"))
        explicit = _normalize_list(
            catalog_settings.get("chat_models" if kind == "chat" else "image_models")
        )
        if not explicit:
            return
        allowed = facts["chat_models"] if kind == "chat" else facts["image_models"]
        if model_id not in allowed:
            raise ModelNotAllowedError(model_id, kind)


model_catalog_service = ModelCatalogService()


def get_model_catalog() -> ModelCatalogView:
    return model_catalog_service.view()
