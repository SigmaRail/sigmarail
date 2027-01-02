import hashid_field
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, Group
from django.contrib.auth.models import BaseUserManager
from django.db import models

from common.acl.helpers import CommonGroups
from common.models import ImageWithThumbnailMixin
from common.storages import UniqueFilePathGenerator, get_public_storage
from apps.multitenancy.models import TenantMembership


class UserManager(BaseUserManager):
    def create_user(self, email, password=None):
        if not email:
            raise ValueError("Users must have an email address")

        normalized_email = self.normalize_email(email)
        user = self.model(
            email=normalized_email,
        )
        user.set_password(password)
        user_group = Group.objects.get(name=CommonGroups.User)
        user.save(using=self._db)

        user.groups.add(user_group)

        UserProfile.objects.create(user=user)

        TenantMembership.objects.associate_invitations_with_user(normalized_email, user)

        return user

    def create_superuser(self, email, password):
        user = self.create_user(
            email,
            password=password,
        )
        user.is_superuser = True
        user.save(using=self._db)

        return user

    def filter_admins(self):
        return self.filter(groups__name=CommonGroups.Admin)


class User(AbstractBaseUser, PermissionsMixin):
    id = hashid_field.HashidAutoField(primary_key=True)
    created = models.DateTimeField(editable=False, auto_now_add=True)
    email = models.EmailField(
        db_collation="case_insensitive",
        verbose_name="email address",
        max_length=255,
        unique=True,
    )
    is_confirmed = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_superuser = models.BooleanField(default=False)

    otp_enabled = models.BooleanField(default=False)
    otp_verified = models.BooleanField(default=False)
    otp_base32 = models.CharField(max_length=255, blank=True, default="")
    otp_auth_url = models.CharField(max_length=255, blank=True, default="")

    objects = UserManager()

    USERNAME_FIELD = "email"

    def __str__(self) -> str:
        return self.email

    @property
    def is_staff(self):
        return self.is_superuser

    def has_group(self, name):
        return self.groups.filter(name=name).exists()


class UserAvatar(ImageWithThumbnailMixin, models.Model):
    # The storage callable, not its result: an instance's class follows STORAGE_BACKEND, so the
    # migration state depended on the environment that ran makemigrations (#940's CI check).
    original = models.ImageField(storage=get_public_storage, upload_to=UniqueFilePathGenerator("avatars"), null=True)
    thumbnail = models.ImageField(
        storage=get_public_storage, upload_to=UniqueFilePathGenerator("avatars/thumbnails"), null=True
    )

    THUMBNAIL_SIZE = (128, 128)
    ERROR_FIELD_NAME = "avatar"

    def __str__(self) -> str:
        return str(self.id)


class LanguageChoices(models.TextChoices):
    ENGLISH = "en", "English"
    POLISH = "pl", "Polish"
    GERMAN = "de", "German"
    FRENCH = "fr", "French"
    SPANISH = "es", "Spanish"


class AppearanceChoices(models.TextChoices):
    LIGHT = "light", "Light"
    DARK = "dark", "Dark"
    SYSTEM = "system", "System"


class ThemePresetChoices(models.TextChoices):
    OCEAN = "ocean", "Ocean"
    FOREST = "forest", "Forest"
    PLUM = "plum", "Plum"
    COPPER = "copper", "Copper"
    NEUTRAL = "neutral", "Neutral"


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    first_name = models.CharField(max_length=40, blank=True, default="")
    last_name = models.CharField(max_length=40, blank=True, default="")
    language = models.CharField(
        max_length=5,
        choices=LanguageChoices.choices,
        default=LanguageChoices.ENGLISH,
        help_text="User's preferred language for emails and notifications",
    )
    appearance = models.CharField(
        max_length=10,
        choices=AppearanceChoices.choices,
        default=AppearanceChoices.SYSTEM,
        help_text="User's preferred color appearance across devices",
    )
    theme_preset = models.CharField(
        max_length=10,
        choices=ThemePresetChoices.choices,
        default=ThemePresetChoices.OCEAN,
        help_text="User's preferred colour theme across devices",
    )
    chart_preferences = models.JSONField(
        default=dict,
        blank=True,
        help_text="User's SigmaRail chart display preferences",
    )
    watchlist_preferences = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text="User's saved SigmaRail watchlists",
    )
    table_preferences = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text="User's saved SigmaRail table display preferences",
    )
    benchmark_preferences = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text="User's saved custom benchmark symbols for backtest comparisons",
    )
    avatar = models.OneToOneField(
        UserAvatar, on_delete=models.SET_NULL, null=True, blank=True, related_name="user_profile"
    )

    def __str__(self) -> str:
        full_name = f"{self.first_name} {self.last_name}".strip()
        return full_name if full_name else self.user.email
