"""意识体接口（R65）：存在 vs 被描述，是两件事。

路由
----
GET    /api/entity?world_id=                 我拥有的意识体
POST   /api/entity                           注册/更新（did 由 owner+name 派生）
GET    /api/entity/{did}/exists              存在性（**无需登录**，也不泄露任何描述）
GET    /api/entity/{did}/observe?as=did      观察（无链 → 403 not_observable:*）
POST   /api/entity/{did}/link                建链（只有 owner 能建，写 ledger）
POST   /api/entity/links/{id}/revoke         撤链
GET    /api/entity/{did}/links               这个意识体的链
GET    /api/entity/{did}/observations        谁看过我 / 谁在试探我
POST   /api/entity/{did}/state               更新它自己的状态（owner）
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import entity
from app.auth import current_user
from app.db import get_conn

router = APIRouter(prefix="/api/entity", tags=["entity"])


def _actor(conn, user_id: int) -> str:
    """登录用户 → 稳定 DID；没有 DID 身份时退化成 user:<id>，旧数据也能用。"""
    row = conn.execute("SELECT did FROM did_identities WHERE user_id=? ORDER BY rowid LIMIT 1",
                       (user_id,)).fetchone()
    if row and row["did"]:
        return row["did"]
    return f"user:{user_id}"


class RegisterBody(BaseModel):
    name: str
    kind: str = "object"
    world_id: str = "w_default"
    capabilities: list[str] = Field(default_factory=list)
    visibility: str = "link"
    state: dict = Field(default_factory=dict)
    engine_url: str = ""


class LinkBody(BaseModel):
    to_did: str
    scope: list[str] = Field(default_factory=list)
    world_id: str = "w_default"


class StateBody(BaseModel):
    state: dict = Field(default_factory=dict)


class ObserveBody(BaseModel):
    """R81：带相机的观察。给了 camera 就按真实米制做视锥/遮挡判定。"""
    as_did: str = ""
    camera: dict | None = None
    occluders: list[dict] | None = None
    ttl: int = 60


class ReceiptBody(BaseModel):
    receipt: dict


class WitnessBody(BaseModel):
    """R82：把别人的凭证作为中继再签一层（A→B，B 拿给 C）。"""
    receipt: dict
    ttl: int = 60


class ChainBody(BaseModel):
    chain: list | dict


def _map(e: entity.EntityError) -> HTTPException:
    return HTTPException(e.status, e.code)


@router.get("/whoami")
def get_whoami(user: int = Depends(current_user)):
    """我在这张"存在图"里的身份。建链时填的 to_did 用的就是它。"""
    with get_conn() as conn:
        return {"actor": _actor(conn, user), "user_id": user}


@router.get("")
def list_mine(user: int = Depends(current_user), world_id: str = ""):
    with get_conn() as conn:
        return {"entities": entity.listing(conn, _actor(conn, user), world_id),
                "actor": _actor(conn, user)}


@router.post("")
def post_register(body: RegisterBody, user: int = Depends(current_user)):
    with get_conn() as conn:
        try:
            return entity.register(conn, _actor(conn, user), body.name, body.kind,
                                   body.world_id, body.capabilities, body.visibility,
                                   body.state, body.engine_url)
        except entity.EntityError as e:
            raise _map(e)


@router.get("/{did}/exists")
def get_exists(did: str):
    """存在是客观的：只回答在不在，不告诉你它是什么。"""
    with get_conn() as conn:
        return {"did": did, "exists": entity.exists(conn, did)}


@router.get("/{did}/observe")
def get_observe(did: str, as_did: str = Query("", alias="as"),
                user: int = Depends(current_user)):
    with get_conn() as conn:
        observer = as_did or _actor(conn, user)
        try:
            return entity.observe(conn, did, observer)
        except entity.EntityError as e:
            raise _map(e)


@router.post("/{did}/observe")
def post_observe(did: str, body: ObserveBody, user: int = Depends(current_user)):
    """带几何门控的观察：数据准入 ✓ 且 视锥/遮挡 ✓ 才给描述。"""
    with get_conn() as conn:
        observer = body.as_did or _actor(conn, user)
        try:
            return entity.observe(conn, did, observer, camera=body.camera,
                                  occluders=body.occluders, ttl=body.ttl)
        except entity.EntityError as e:
            raise _map(e)


@router.post("/verify-receipt")
def post_verify_receipt(body: ReceiptBody):
    """离线验证一份观察凭证（不需要登录、不需要目标节点在线）。"""
    return entity.verify_receipt(body.receipt)


@router.post("/witness")
def post_witness(body: WitnessBody, user: int = Depends(current_user)):
    """把一份上游凭证作为中继再签一层：C 拿到的是「B 对 A 原文的哈希签了字」。

    中继不复制业务字段、也不延长有效期——`expires_at` 只能被压短。
    """
    try:
        return entity.witness(body.receipt, ttl=body.ttl)
    except entity.EntityError as e:
        raise _map(e)


@router.post("/verify-chain")
def post_verify_chain(body: ChainBody):
    """离线验证多跳凭证链（A→B→C），每跳用各自 JWK 验签，不需要登录。"""
    return entity.verify_chain(body.chain)


@router.get("/node-key")
def get_node_key():
    """本节点公钥（JWK）。第三方验签用；不含任何私钥信息。"""
    from app import node_identity
    return {"did": node_identity.node_did(), "jwk": node_identity.public_jwk()}


@router.post("/{did}/link")
def post_link(did: str, body: LinkBody, user: int = Depends(current_user)):
    with get_conn() as conn:
        try:
            return entity.link(conn, did, body.to_did, _actor(conn, user), body.scope,
                               body.world_id)
        except entity.EntityError as e:
            raise _map(e)
        except HTTPException:
            raise


@router.post("/links/{link_id}/revoke")
def post_revoke(link_id: int, user: int = Depends(current_user)):
    with get_conn() as conn:
        try:
            return entity.revoke(conn, link_id, _actor(conn, user))
        except entity.EntityError as e:
            raise _map(e)


@router.get("/{did}/links")
def get_links(did: str, user: int = Depends(current_user)):
    with get_conn() as conn:
        return {"links": entity.links_of(conn, did)}


@router.get("/{did}/observations")
def get_observations(did: str, limit: int = 20, user: int = Depends(current_user)):
    with get_conn() as conn:
        return {"observations": entity.observations(conn, did, limit)}


@router.post("/{did}/state")
def post_state(did: str, body: StateBody, user: int = Depends(current_user)):
    with get_conn() as conn:
        try:
            return entity.set_state(conn, did, _actor(conn, user), body.state)
        except entity.EntityError as e:
            raise _map(e)
