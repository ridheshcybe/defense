"""Pydantic models. Must match docs/API_CONTRACT.md."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Role = Literal["analyst", "responder", "decision_maker", "admin"]
Modality = Literal["HS", "MS", "RGB", "VID", "TXT"]
IncidentType = Literal[
    "none", "wildfire", "flood", "oil_spill", "algal_bloom", "industrial_plume", "landslide"
]
IncidentStatus = Literal["open", "acknowledged", "resolved", "dismissed"]

INCIDENT_TYPES: tuple[str, ...] = IncidentType.__args__  # type: ignore[attr-defined]
MODALITIES: tuple[str, ...] = Modality.__args__  # type: ignore[attr-defined]

BBox = tuple[float, float, float, float]


class User(BaseModel):
    id: str
    username: str
    name: str
    role: Role
    aoi_ids: list[str] = []


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    token: str
    user: User


class AOICreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    bbox: BBox

    @field_validator("bbox")
    @classmethod
    def _valid_bbox(cls, b: BBox) -> BBox:
        min_lon, min_lat, max_lon, max_lat = b
        if not (-180 <= min_lon < max_lon <= 180 and -90 <= min_lat < max_lat <= 90):
            raise ValueError("bbox must be [min_lon, min_lat, max_lon, max_lat] within WGS84")
        return b


class AOI(AOICreate):
    id: str
    created_at: datetime


class Uncertainty(BaseModel):
    epistemic: float = Field(ge=0, le=1)
    aleatoric: float = Field(ge=0, le=1)
    total: float = Field(ge=0, le=1)


class ModelRef(BaseModel):
    name: str
    version: str
    mock: bool


class Incident(BaseModel):
    id: str
    aoi_id: str
    incident_type: IncidentType
    severity: int = Field(ge=0, le=4)
    status: IncidentStatus
    confidence: float = Field(ge=0, le=1)
    uncertainty: Uncertainty
    evidence: dict[Modality, float]
    location: tuple[float, float]
    detected_at: datetime
    updated_at: datetime
    summary: str
    model: ModelRef


class IncidentPatch(BaseModel):
    status: IncidentStatus


class Observation(BaseModel):
    modality: Modality
    captured_at: datetime
    uri: str | None = None
    features: list[float] | None = None
    text: str | None = None


class PredictRequest(BaseModel):
    aoi_id: str
    observations: list[Observation] = Field(min_length=1, max_length=64)


class Prediction(BaseModel):
    aoi_id: str
    incident_type: IncidentType
    probabilities: dict[IncidentType, float]
    severity: int = Field(ge=0, le=4)
    confidence: float = Field(ge=0, le=1)
    uncertainty: Uncertainty
    evidence: dict[Modality, float]
    model: ModelRef
    fallback: bool = False
    latency_ms: float
    incident_id: str | None = None


class ModelInfo(BaseModel):
    name: str
    version: str
    mock: bool
    created_at: datetime
    metrics_file: str | None = None
    data: Literal["real", "synthetic", "none"]


class IncidentEvent(BaseModel):
    type: Literal["incident.created", "incident.updated"]
    data: Incident
