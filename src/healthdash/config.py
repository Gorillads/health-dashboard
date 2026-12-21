"""Settings: secrets from .env (git-ignored), non-secret settings from config.toml."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Secrets(BaseSettings):
    """Secret values. SecretStr keeps them out of repr() and logs."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore",
        env_ignore_empty=True,  # "KEY=" in .env means not set
    )

    hevy_api_key: SecretStr | None = None
    google_oauth_client_file: Path | None = None
    macrosfirst_api_key: SecretStr | None = None


class Paths(BaseModel):
    data_dir: Path = Path("data")
    backup_dir: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "healthdash.sqlite"

    @property
    def backups(self) -> Path:
        """Where nightly backups go: backup_dir, or data/backups when not set."""
        return self.backup_dir or self.data_dir / "backups"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "healthdash.log"


class Schedule(BaseModel):
    """Runs while `hd serve` (or the autostarted server) is running."""
    sync_every_minutes: int = Field(60, ge=0)    # 0 = no automatic sync
    backup_hour: int = Field(3, ge=0, le=23)     # local hour; a missed backup runs at next start
    backup_keep: int = Field(30, ge=0)           # 0 = no automatic backups


class Targets(BaseModel):
    calories_kcal: float = 2800
    protein_g: float = 180
    weekly_weight_rate_pct: tuple[float, float] = (0.10, 0.25)
    # Band around the MacrosFirst plan's weekly rate, in % bodyweight per week.
    weight_rate_tolerance_pct: float = 0.15


class Profile(BaseModel):
    height_cm: float = 0
    birth_date: str = ""
    sex: str = ""
    activity_factor: float = 1.55


class Tdee(BaseModel):
    windows_days: list[int] = [14, 28, 56]
    primary_method: str = "trend_slope"
    kcal_per_kg: float = 7700


class Training(BaseModel):
    secondary_muscle_weight: float = 0.5
    e1rm_max_reps: int = 10
    volume_band: tuple[float, float] = (10, 20)
    # Muscles the volume rule checks (Hevy names). Others are shown but never flagged.
    tracked_muscles: list[str] = ["chest", "lats", "upper_back", "shoulders", "biceps",
                                  "triceps", "quadriceps", "hamstrings", "glutes"]
    # Lift name -> Hevy exercise titles that count as that lift.
    main_lifts: dict[str, list[str]] = {
        "Squat": ["Squat (Barbell)"],
        "Bench press": ["Bench Press (Barbell)"],
        "Deadlift": ["Deadlift (Barbell)"],
    }


class Goals(BaseModel):
    sessions_per_week: int = 4
    # Goal weight; None or 0 = use the MacrosFirst plan's target weight.
    weight_kg: float | None = None
    # Weekly weight change goal in % bodyweight (+ gain, - lose, 0 maintain).
    # None = use the MacrosFirst plan's rate.
    weight_rate_pct: float | None = None
    # Main lift name (as in [training.main_lifts]) -> e1RM goal in kg. 0 = no goal.
    strength_e1rm_kg: dict[str, float] = {}


class Config(BaseModel):
    timezone: str = "Europe/Copenhagen"
    paths: Paths = Field(default_factory=Paths)
    profile: Profile = Field(default_factory=Profile)
    tdee: Tdee = Field(default_factory=Tdee)
    targets: Targets = Field(default_factory=Targets)
    training: Training = Field(default_factory=Training)
    goals: Goals = Field(default_factory=Goals)
    schedule: Schedule = Field(default_factory=Schedule)


def load_config(path: Path = Path("config.toml")) -> Config:
    if not path.exists():
        return Config()
    with path.open("rb") as f:
        raw = tomllib.load(f)
    backup = raw.get("paths", {}).get("backup_dir")
    if backup == "":
        raw["paths"]["backup_dir"] = None
    return Config.model_validate(raw)


@lru_cache
def get_secrets() -> Secrets:
    return Secrets()
