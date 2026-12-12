from __future__ import annotations

from fastapi import Depends, FastAPI

from api import __version__, errors
from api.auth import current_user, issue_token
from api.errors import ApiError
from api.schemas import LoginRequest, LoginResponse, User
from api.store import MOCK_MODEL, Store, seeded_store


def create_app(store: Store | None = None) -> FastAPI:
    app = FastAPI(title="SentinelFusion API", version=__version__)
    app.state.store = store or seeded_store()
    errors.install(app)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__, "model": MOCK_MODEL.model_dump()}

    @app.post("/api/auth/login", response_model=LoginResponse)
    def login(body: LoginRequest) -> LoginResponse:
        user = app.state.store.check_password(body.username, body.password)
        if user is None:
            raise ApiError(401, "bad_credentials", "Wrong username or password")
        return LoginResponse(token=issue_token(user), user=user)

    @app.get("/api/me", response_model=User)
    def me(user: User = Depends(current_user)) -> User:
        return user

    return app


app = create_app()
