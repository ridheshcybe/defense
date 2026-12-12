"""In-memory repository with demo seed data.

v0.1 keeps everything in memory behind this class so it can be swapped for
Postgres/PostGIS later without touching the routes. Seed incidents are DEMO data
(clearly marked in their summary) — not detections.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
from datetime import datetime, timedelta, timezone

from api.schemas import AOI, AOICreate, Incident, ModelRef, Uncertainty, User

MOCK_MODEL = ModelRef(name="sentinelfusion-mock", version="0.1.0", mock=True)


def now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()


class Store:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.users: dict[str, User] = {}
        self._pw: dict[str, tuple[str, str]] = {}  # username -> (salt, hash)
        self.aois: dict[str, AOI] = {}
        self.incidents: dict[str, Incident] = {}
        self._n = 0

    def _id(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}_{self._n:04d}"

    # users -------------------------------------------------------------
    def add_user(self, user: User, password: str) -> None:
        salt = secrets.token_hex(8)
        self.users[user.id] = user
        self._pw[user.username] = (salt, hash_password(password, salt))

    def check_password(self, username: str, password: str) -> User | None:
        rec = self._pw.get(username)
        if rec is None:
            hash_password(password, "x" * 16)  # equalise timing for unknown users
            return None
        salt, h = rec
        if not secrets.compare_digest(h, hash_password(password, salt)):
            return None
        return next(u for u in self.users.values() if u.username == username)

    # AOIs --------------------------------------------------------------
    def create_aoi(self, body: AOICreate) -> AOI:
        with self._lock:
            aoi = AOI(id=self._id("aoi"), created_at=now(), **body.model_dump())
            self.aois[aoi.id] = aoi
            return aoi

    def list_aois(self, user: User) -> list[AOI]:
        aois = list(self.aois.values())
        if user.role == "responder":
            aois = [a for a in aois if a.id in user.aoi_ids]
        return aois

    # incidents ---------------------------------------------------------
    def add_incident(self, inc: Incident) -> Incident:
        with self._lock:
            self.incidents[inc.id] = inc
            return inc

    def new_incident_id(self) -> str:
        with self._lock:
            return self._id("inc")

    def list_incidents(
        self,
        user: User,
        aoi_id: str | None = None,
        status: str | None = None,
        min_severity: int | None = None,
    ) -> list[Incident]:
        out = list(self.incidents.values())
        if user.role == "responder":
            out = [i for i in out if i.aoi_id in user.aoi_ids]
        if aoi_id:
            out = [i for i in out if i.aoi_id == aoi_id]
        if status:
            out = [i for i in out if i.status == status]
        if min_severity is not None:
            out = [i for i in out if i.severity >= min_severity]
        return sorted(out, key=lambda i: i.detected_at, reverse=True)

    def update_incident_status(self, inc_id: str, status: str) -> Incident | None:
        with self._lock:
            inc = self.incidents.get(inc_id)
            if inc is None:
                return None
            inc = inc.model_copy(update={"status": status, "updated_at": now()})
            self.incidents[inc_id] = inc
            return inc


DEMO_PASSWORD = "sentinel-demo"  # demo-only seed credential, documented in README


def seeded_store() -> Store:
    s = Store()
    t0 = now()
    a1 = s.create_aoi(AOICreate(name="Lake Maggiore shoreline (demo)", bbox=(8.45, 45.80, 8.75, 46.10)))
    a2 = s.create_aoi(AOICreate(name="Ticino river corridor (demo)", bbox=(8.80, 45.15, 9.10, 45.45)))
    a3 = s.create_aoi(AOICreate(name="Pune industrial belt (demo)", bbox=(73.75, 18.55, 73.95, 18.70)))

    for uid, uname, name, role, aois in [
        ("u_analyst", "analyst", "Asha Analyst", "analyst", []),
        ("u_responder", "responder", "Ravi Responder", "responder", [a1.id, a2.id]),
        ("u_dm", "manager", "Dana Decision-maker", "decision_maker", []),
        ("u_admin", "admin", "Ada Admin", "admin", []),
    ]:
        s.add_user(User(id=uid, username=uname, name=name, role=role, aoi_ids=aois), DEMO_PASSWORD)

    demo = [
        (a1, "algal_bloom", 2, 0.81, (0.10, 0.08), {"HS": 0.5, "MS": 0.3, "RGB": 0.2}, (8.60, 45.95), 3),
        (a2, "flood", 3, 0.67, (0.22, 0.15), {"MS": 0.45, "RGB": 0.25, "TXT": 0.3}, (8.95, 45.30), 1),
        (a3, "industrial_plume", 1, 0.48, (0.35, 0.20), {"HS": 0.4, "VID": 0.4, "TXT": 0.2}, (73.86, 18.62), 0.5),
    ]
    for aoi, typ, sev, conf, (ep, al), ev, loc, hours_ago in demo:
        t = t0 - timedelta(hours=hours_ago)
        s.add_incident(
            Incident(
                id=s.new_incident_id(),
                aoi_id=aoi.id,
                incident_type=typ,
                severity=sev,
                status="open",
                confidence=conf,
                uncertainty=Uncertainty(epistemic=ep, aleatoric=al, total=min(1.0, ep + al)),
                evidence=ev,
                location=loc,
                detected_at=t,
                updated_at=t,
                summary=f"DEMO seed incident ({typ.replace('_', ' ')}), not a real detection.",
                model=MOCK_MODEL,
            )
        )
    return s
