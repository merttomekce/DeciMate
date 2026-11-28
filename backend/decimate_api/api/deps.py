from __future__ import annotations

import secrets
import time
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Owner, Research
from ..llm.sessions import BrowserSession
from ..services.context import Ctx
from ..services.errors import NotFound
from ..services.runs import AppServices, hash_token

SID_COOKIE = "decimate_sid"  # opaque id of the in-memory session that holds LLM credentials
OWNER_COOKIE = "decimate_owner"  # opaque, long-lived id that lets a returning visitor find saved research


def services(request: Request) -> AppServices:
    return request.app.state.services


def get_db(svc: AppServices = Depends(services)) -> Iterator[Session]:
    db = svc.factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_ctx(db: Session = Depends(get_db), svc: AppServices = Depends(services)) -> Ctx:
    return Ctx(db, svc.settings, svc.clock)


@dataclass
class Identity:
    owner_id: str
    session: BrowserSession


def _cookie(response: Response, svc: AppServices, name: str, value: str, max_age: int | None) -> None:
    response.set_cookie(name, value, httponly=True, secure=svc.settings.cookie_secure, samesite=svc.settings.cookie_samesite, max_age=max_age, path="/")


def identity(request: Request, response: Response, db: Session = Depends(get_db), svc: AppServices = Depends(services)) -> Identity:
    token = request.cookies.get(OWNER_COOKIE)
    owner = db.scalar(select(Owner).where(Owner.token_hash == hash_token(token))) if token else None
    if owner is None:
        token = secrets.token_urlsafe(32)
        owner = Owner(token_hash=hash_token(token))
        db.add(owner)
        db.flush()
        _cookie(response, svc, OWNER_COOKIE, token, svc.settings.owner_cookie_days * 86400)
    sess = svc.sessions.get(request.cookies.get(SID_COOKIE))
    if sess is None or sess.owner_id != owner.id:
        sess = svc.sessions.create(owner.id)
        _cookie(response, svc, SID_COOKIE, sess.sid, None)  # browser-session cookie; the server enforces expiry
    return Identity(owner.id, sess)


def research_of(session_id: str, ident: Identity = Depends(identity), ctx: Ctx = Depends(get_ctx)) -> Research:
    r = ctx.research(session_id, ident.owner_id)
    if r is None:
        raise NotFound("Research session")
    return r
