from django.apps import AppConfig


class AiAssistantConfig(AppConfig):
    """The app's ids are bigint, as its 0001_initial made them; the project default
    (``DEFAULT_AUTO_FIELD`` = AutoField) would ask for a migration narrowing them to int (#940)."""

    name = "apps.integrations.ai_assistant"
    label = "ai_assistant"
    default_auto_field = "django.db.models.BigAutoField"
