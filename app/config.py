"""Application settings.

All values are read from the environment (or ``.env``) through Pydantic
Settings.  No key or tunable is hard-coded in application logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True)
class RiskWeights:
    """Normalised weights for the five risk inputs (must sum to 1.0)."""

    rain: float = 0.42
    cumulative: float = 0.30
    history: float = 0.12
    elevation: float = 0.10
    drainage: float = 0.06

    def as_dict(self) -> dict[str, float]:
        return {
            "rain": self.rain,
            "cumulative": self.cumulative,
            "history": self.history,
            "elevation": self.elevation,
            "drainage": self.drainage,
        }

    def normalised(self) -> "RiskWeights":
        total = sum(self.as_dict().values())
        if total <= 0:
            return RiskWeights()
        return RiskWeights(**{key: value / total for key, value in self.as_dict().items()})


@dataclass(frozen=True)
class RiskThresholds:
    """Risk band boundaries on the 0-100 scale."""

    moderate: float = 30.0
    high: float = 60.0
    severe: float = 80.0


class Settings(BaseSettings):
    """Every runtime setting for the service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Provider credentials -------------------------------------------------
    owm_api_key: str = ""
    tomtom_api_key: str = ""
    ors_api_key: str = ""

    # --- Provider endpoints ---------------------------------------------------
    owm_base_url: str = "https://api.openweathermap.org"
    tomtom_base_url: str = "https://api.tomtom.com"
    osrm_base_url: str = "https://router.project-osrm.org"
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"

    # --- Behaviour ------------------------------------------------------------
    refresh_interval_sec: int = Field(default=900, ge=60)
    http_timeout_sec: float = Field(default=10.0, gt=0)
    max_concurrent_requests: int = Field(default=8, ge=1, le=64)
    weather_retries: int = Field(default=2, ge=0, le=5)
    cache_max_age_sec: int = Field(default=3600, ge=60)
    alert_eval_interval_sec: int = Field(default=300, ge=30)
    demo_mode: bool = True

    database_url: str = "sqlite:///./aquapulse.db"
    redis_url: str = ""
    upload_dir: str = "uploads"
    rate_limit_per_minute: int = Field(default=120, ge=10)

    # --- Flood risk model -----------------------------------------------------
    weight_rain: float = 0.42
    weight_cumulative: float = 0.30
    weight_history: float = 0.12
    weight_elevation: float = 0.10
    weight_drainage: float = 0.06
    rain_capacity_mm_hr: float = Field(default=40.0, gt=0)
    cumulative_capacity_mm: float = Field(default=150.0, gt=0)
    alert_threshold: float = Field(default=80.0, gt=0, le=100)
    alert_cooldown_sec: int = Field(default=1800, ge=0)
    hotspot_buffer_m: float = Field(default=150.0, gt=0)

    # --- Bengaluru domain defaults -------------------------------------------
    app_name: str = "AquaPulse-BLR"
    city_name: str = "Bengaluru"
    city_lat: float = 12.9716
    city_lon: float = 77.5946
    city_bbox: tuple[float, float, float, float] = (77.45, 12.80, 77.80, 13.14)

    @field_validator("owm_api_key", "tomtom_api_key", "ors_api_key", "redis_url", mode="before")
    @classmethod
    def _strip_secrets(cls, value: object) -> str:
        return str(value or "").strip()

    @model_validator(mode="after")
    def _validate_weights(self) -> "Settings":
        if self.weight_rain + self.weight_cumulative + self.weight_history + self.weight_elevation + self.weight_drainage <= 0:
            raise ValueError("At least one risk weight must be positive")
        if self.owm_base_url.startswith("http://"):
            # Provider calls must be encrypted.
            object.__setattr__(self, "owm_base_url", self.owm_base_url.replace("http://", "https://", 1))
        return self

    # --- Derived values -------------------------------------------------------
    @property
    def owm_configured(self) -> bool:
        return bool(self.owm_api_key) and "your_" not in self.owm_api_key.lower()

    @property
    def tomtom_configured(self) -> bool:
        return bool(self.tomtom_api_key) and "your_" not in self.tomtom_api_key.lower()

    @property
    def weights(self) -> RiskWeights:
        return RiskWeights(
            rain=self.weight_rain,
            cumulative=self.weight_cumulative,
            history=self.weight_history,
            elevation=self.weight_elevation,
            drainage=self.weight_drainage,
        ).normalised()

    @property
    def thresholds(self) -> RiskThresholds:
        return RiskThresholds(moderate=30.0, high=60.0, severe=self.alert_threshold)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""

    return Settings()
