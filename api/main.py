from __future__ import annotations

import os
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Request

import logging

from api import __version__, errors, middleware, realtime
from api.auth import current_user, issue_token, require_roles
from api.errors import ApiError
from api.inference import FallbackPredictor, MockPredictor, Predictor, run_prediction
from api.schemas import (
    AOI,
    AOICreate,
    Incident,
    IncidentPatch,
    LoginRequest,
    LoginResponse,
    ModelInfo,
    Prediction,
    PredictRequest,
    Uncertainty,
    User,
)
from api.middleware import RateLimiter, TTLCache
from api.store import Store, seeded_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

# Incidents are recorded from predictions at or above this confidence.
RECORD_MIN_CONFIDENCE = 0.5


def create_app(
    store: Store | None = None,
    predictor: Predictor | FallbackPredictor | None = None,
    limiter: RateLimiter | None = None,
) -> FastAPI:
    app = FastAPI(title="SentinelFusion API", version=__version__)
    app.state.store = store or seeded_store()
    app.state.predictor = predictor or MockPredictor()
    app.state.predict_cache = TTLCache(maxsize=512, ttl_s=300)
    errors.install(app)
    middleware.install(app, limiter)
    realtime.install(app)

    def _store(request: Request) -> Store:
        return request.app.state.store

    def _visible_aoi(aoi_id: str, user: User, store: Store) -> AOI:
        aoi = store.aois.get(aoi_id)
        if aoi is None or (user.role == "responder" and aoi_id not in user.aoi_ids):
            raise ApiError(404, "not_found", f"AOI {aoi_id} not found")
        return aoi

    def _visible_incident(inc_id: str, user: User, store: Store) -> Incident:
        inc = store.incidents.get(inc_id)
        if inc is None or (user.role == "responder" and inc.aoi_id not in user.aoi_ids):
            raise ApiError(404, "not_found", f"Incident {inc_id} not found")
        return inc

    # --- public -------------------------------------------------------
    @app.get("/api/health")
    def health(request: Request) -> dict:
        return {"status": "ok", "version": __version__, "model": request.app.state.predictor.info.model_dump()}

    @app.post("/api/auth/login", response_model=LoginResponse)
    def login(body: LoginRequest, store: Store = Depends(_store)) -> LoginResponse:
        user = store.check_password(body.username, body.password)
        if user is None:
            raise ApiError(401, "bad_credentials", "Wrong username or password")
        return LoginResponse(token=issue_token(user), user=user)

    @app.get("/api/me", response_model=User)
    def me(user: User = Depends(current_user)) -> User:
        return user

    # --- AOIs ---------------------------------------------------------
    @app.get("/api/aois", response_model=list[AOI])
    def list_aois(user: User = Depends(current_user), store: Store = Depends(_store)):
        return store.list_aois(user)

    @app.post("/api/aois", response_model=AOI, status_code=201)
    def create_aoi(
        body: AOICreate,
        _: User = Depends(require_roles("analyst", "admin")),
        store: Store = Depends(_store),
    ):
        return store.create_aoi(body)

    @app.get("/api/aois/{aoi_id}", response_model=AOI)
    def get_aoi(aoi_id: str, user: User = Depends(current_user), store: Store = Depends(_store)):
        return _visible_aoi(aoi_id, user, store)

    # --- incidents ----------------------------------------------------
    @app.get("/api/incidents", response_model=list[Incident])
    def list_incidents(
        aoi_id: str | None = None,
        status: str | None = None,
        min_severity: int | None = None,
        user: User = Depends(current_user),
        store: Store = Depends(_store),
    ):
        return store.list_incidents(user, aoi_id=aoi_id, status=status, min_severity=min_severity)

    @app.get("/api/incidents/{inc_id}", response_model=Incident)
    def get_incident(inc_id: str, user: User = Depends(current_user), store: Store = Depends(_store)):
        return _visible_incident(inc_id, user, store)

    @app.patch("/api/incidents/{inc_id}", response_model=Incident)
    async def patch_incident(
        inc_id: str,
        body: IncidentPatch,
        request: Request,
        user: User = Depends(require_roles("analyst", "responder", "admin")),
        store: Store = Depends(_store),
    ):
        _visible_incident(inc_id, user, store)
        inc = store.update_incident_status(inc_id, body.status)
        await _publish(request, "incident.updated", inc)
        return inc

    # --- inference ----------------------------------------------------
    @app.post("/api/inference/predict", response_model=Prediction)
    async def predict(
        body: PredictRequest,
        request: Request,
        user: User = Depends(require_roles("analyst", "admin")),
        store: Store = Depends(_store),
    ):
        aoi = _visible_aoi(body.aoi_id, user, store)
        cache: TTLCache = request.app.state.predict_cache
        key = cache.key(body.model_dump(mode="json"))
        cached = cache.get(key)
        if cached is not None:  # identical request: same answer, no duplicate incident
            return cached
        out = run_prediction(request.app.state.predictor, body)
        if out["incident_type"] != "none" and out["confidence"] >= RECORD_MIN_CONFIDENCE:
            inc = _record_incident(store, aoi, body, out)
            out["incident_id"] = inc.id
            await _publish(request, "incident.created", inc)
        if not out["fallback"]:
            cache.set(key, out)
        return out

    # --- live demo (only when SENTINEL_DEMO_SCENARIOS is set, see api/demo.py) ---------
    demo_file = os.environ.get("SENTINEL_DEMO_SCENARIOS")
    if demo_file:
        from api.demo import load_scenarios

        @app.get("/api/demo/scenarios")
        def demo_scenarios(_: User = Depends(current_user)):
            return load_scenarios(demo_file)

        @app.post("/api/demo/reset")
        def demo_reset(request: Request, _: User = Depends(require_roles("analyst", "admin"))):
            request.app.state.store = seeded_store()
            request.app.state.predict_cache = TTLCache(maxsize=512, ttl_s=300)
            return {"status": "reset"}

    @app.get("/api/models", response_model=list[ModelInfo])
    def models(request: Request, _: User = Depends(current_user)):
        pred = request.app.state.predictor
        info = pred.info
        entry = getattr(getattr(pred, "primary", pred), "entry", None)   # RealPredictor registry entry
        if entry is not None:
            return [
                ModelInfo(
                    name=entry["name"],
                    version=str(entry["version"]),
                    mock=False,
                    created_at=datetime.fromisoformat(entry["created_at"]),
                    metrics_file=entry["metrics_file"],
                    data="synthetic" if entry["synthetic"] else "real",
                )
            ]
        return [
            ModelInfo(
                name=info.name,
                version=info.version,
                mock=info.mock,
                created_at=datetime(2026, 12, 12, tzinfo=timezone.utc),
                data="none" if info.mock else "real",
            )
        ]

    return app


def _record_incident(store: Store, aoi: AOI, req: PredictRequest, out: dict) -> Incident:
    now = datetime.now(timezone.utc)
    min_lon, min_lat, max_lon, max_lat = aoi.bbox
    inc = Incident(
        id=store.new_incident_id(),
        aoi_id=aoi.id,
        incident_type=out["incident_type"],
        severity=out["severity"],
        status="open",
        confidence=out["confidence"],
        uncertainty=Uncertainty(**out["uncertainty"]),
        evidence=out["evidence"],
        location=((min_lon + max_lon) / 2, (min_lat + max_lat) / 2),
        detected_at=now,
        updated_at=now,
        summary=(
            f"{out['incident_type'].replace('_', ' ')} predicted from {len(req.observations)} observation(s)"
            + (" by the MOCK model (not a real detection)." if out["model"]["mock"] else ".")
        ),
        model=out["model"],
    )
    return store.add_incident(inc)


async def _publish(request: Request, event_type: str, inc: Incident) -> None:
    hub = getattr(request.app.state, "hub", None)
    if hub is not None:
        await hub.publish({"type": event_type, "data": inc.model_dump(mode="json")})


def _served_app() -> FastAPI:
    # Only the served app loads the registry model; create_app() defaults to the mock so
    # tests and embedders never pick up a model by accident.
    from api.real_predictor import default_predictor
    return create_app(predictor=default_predictor())


app = _served_app()
