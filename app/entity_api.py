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
    # R88：新鲜度与时钟偏差。默认 0，行为与 R87 完全一致；
    # `max_age` 是非实时通道的年龄上限（超了判 stale），`skew` 容忍两端时钟不同步。
    max_age: float | None = None
    skew: float = 0


class WitnessBody(BaseModel):
    """R82：把别人的凭证作为中继再签一层（A→B，B 拿给 C）。"""
    receipt: dict
    ttl: int = 60


class ChainBody(BaseModel):
    chain: list | dict
    strict: bool = False        # R83：true 时用本机 node_trust 表当信任锚
    revoked: list[int] | None = None   # R83：已知撤回的 link_id（跨节点由撤回清单提供）


class LiveBody(BaseModel):
    """R83：一份凭证"密码学有效"之外，还要问"它那条链还活着吗"。"""
    receipt: dict
    revoked: list[int] | None = None    # 不给就查本机库（同节点场景）


class TrustBody(BaseModel):
    did: str
    jwk: dict
    label: str = ""


class SubBody(BaseModel):
    """R84：登记一个订阅者（对方自己的 did + 回调地址），撤链时把事件推过去。"""
    node_did: str
    callback: str
    since_seq: int = 0


class RevocationEventBody(BaseModel):
    """R84：收到对端推送的撤回事件。`strict` 时只认本机信任表里的公钥。

    R86：同一条线上格式可以是单条 `{"event": …}`，也可以是批量 `{"events": [...]}`。
    批量不是新协议，只是把"一次握手投多条"这个显然的优化做进来；单条格式逐字节不变，
    R84/R85 的节点不需要改。
    """
    event: dict | None = None
    events: list[dict] | None = None
    strict: bool = False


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
    """离线验证一份观察凭证（不需要登录、不需要目标节点在线）。

    R88：可选 `max_age` / `skew`。跨机搬运（中继、邮件、离线拷贝）时，
    「签发方的 60 s 承诺」和「我这边的年龄上限」是两件事，要能分开表达。
    """
    return entity.verify_receipt(body.receipt, max_age=body.max_age, skew=body.skew)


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
    """离线验证多跳凭证链（A→B→C），每跳用各自 JWK 验签，不需要登录。

    `strict=true` 时改用本机 `node_trust` 表当信任锚——凭证自带的公钥不再被采信。
    """
    trust = None
    if body.strict:
        with get_conn() as conn:
            trust = entity.trust_map(conn)
    return entity.verify_chain(body.chain, trust=trust, revoked=body.revoked)


@router.post("/verify-live")
def post_verify_live(body: LiveBody):
    """凭证 + 撤回状态一起判：链被撤了，未过期的凭证也必须失效。

    级联不需要遍历：一条链上的所有跳共享同一个 `link_id`（见 `_granted`），
    所以撤回一条链就等于撤回它派生出的全部凭证，包括被中继过多次的那些。
    """
    revoked = body.revoked
    link_status = None
    if revoked is None:
        with get_conn() as conn:
            core_link = body.receipt.get("link_id")
            if core_link:
                link_status = entity.is_live(conn, core_link, expect_did=body.receipt.get("did"))
                # R84：不只看本机库，还看"收到的对端撤回事件"——推送到达即作废
                dead = entity.revoked_ids(conn, body.receipt.get("did"))
                if core_link in dead or link_status["status"] == "revoked":
                    revoked = [core_link]
            else:
                # public 观察不依赖链，本来就没有 link_id；不能因为"查不到链"就把它判死
                link_status = {"live": True, "status": "no_link_public"}
    res = entity.verify_receipt(body.receipt, revoked=revoked)
    res["link"] = link_status
    return res


@router.get("/{did}/revocations")
def get_revocations(did: str, limit: int = 200, since_seq: int = 0):
    """公开的撤回清单（无需登录）：第三方据此把一个已撤链上的旧凭证判死。

    `since_seq` 给增量：推送失败时按账本序号补齐，不需要全量重拉。
    """
    with get_conn() as conn:
        return {"did": did, "since_seq": since_seq,
                "revocations": entity.revocations(conn, did, limit, since_seq)}


@router.post("/revocations/subscribe")
def post_subscribe(body: SubBody, user: int = Depends(current_user)):
    """别的节点订阅我的撤回事件（只存 did 与回调地址，不含任何密钥）。"""
    with get_conn() as conn:
        try:
            return entity.sub_add(conn, body.node_did, body.callback, body.since_seq)
        except entity.EntityError as e:
            raise _map(e)


@router.get("/revocations/subscriptions")
def get_subscriptions(user: int = Depends(current_user)):
    with get_conn() as conn:
        return {"subscriptions": entity.sub_list(conn)}


@router.delete("/revocations/subscriptions/{sub_id}")
def delete_subscription(sub_id: int, user: int = Depends(current_user)):
    with get_conn() as conn:
        return entity.sub_remove(conn, sub_id)


@router.post("/revocations/ingest")
def post_revocation_event(body: RevocationEventBody):
    """接收对端推送的撤回事件并落本地（无需登录，但要过签名）。

    为什么要落本地：撤回的语义是"从这一刻起作废"，不是"下次你去查的时候作废"。
    R85：首次落本地后继续转发给本节点的订阅者——A 撤回能在 B 处拐个弯到 C，
    而 C 从未联系过 A；转发的是**原始签名信封**，谁撤回的不会被中继改写。
    """
    from app import revpush
    events = body.events if body.events else ([body.event] if body.event else [])
    if not events:
        raise HTTPException(422, "event_required")
    if len(events) > 128:
        raise HTTPException(413, "batch_too_large")
    trust = None
    if body.strict:
        with get_conn() as conn:
            trust = entity.trust_map(conn)
    outs = []
    with get_conn() as conn:
        for ev in events:
            try:
                out = entity.ingest_revocation(conn, ev, trust=trust)
            except entity.EntityError as e:
                # 批量里坏一条不该把整批扔掉：记下原因，其余照常落库与转发
                outs.append({"ok": False, "reason": e.code})
                continue
            out["forwarded"] = revpush.gossip(conn, ev) if out.get("new") else 0
            outs.append(out)
        if len(outs) == 1:
            one = outs[0]
            if one.get("ok") is False:
                # 单条投递保持 R84 的语义：坏签名就是 422，别伪装成"已收到"
                raise HTTPException(422, one.get("reason") or "bad_event")
            return one
        return {"ok": all(o.get("ok") is not False for o in outs),
                "count": len(outs),
                "new": sum(1 for o in outs if o.get("new")),
                "forwarded": sum(int(o.get("forwarded") or 0) for o in outs),
                "items": outs}


@router.get("/foreign-revocations")
def get_foreign_revocations(from_did: str = "", limit: int = 200,
                            user: int = Depends(current_user)):
    """我收到的、别人家的撤回事件（本地缓存）。"""
    with get_conn() as conn:
        return {"revocations": entity.foreign_revocations(conn, from_did or None, limit)}


@router.get("/revocations/queue")
def get_revocation_queue(user: int = Depends(current_user)):
    """投递队列现状：pending / done / failed / dead 各多少，方便运维看链路是否堵着。"""
    from app import revpush
    with get_conn() as conn:
        return {"queue": revpush.pending_count(conn),
                "dead": revpush.dead_count(conn),
                "stats": revpush.stats(),
                "jobs": [dict(r) for r in conn.execute(
                    "SELECT id, ref, callback, attempts, revive_count, status, next_at,"
                    " last_error FROM push_jobs ORDER BY id DESC LIMIT 20").fetchall()]}


@router.post("/revocations/drain")
def post_revocation_drain(limit: int = 20, user: int = Depends(current_user)):
    """手动把投递队列走一遍（排障用；正常由后台线程每秒扫一次）。"""
    from app import revpush
    with get_conn() as conn:
        return revpush.drain(conn, limit)


@router.post("/revocations/revive")
def post_revocation_revive(older_than: float | None = None,
                           max_revives: int | None = None,
                           ref: str = "",
                           user: int = Depends(current_user)):
    """死信重投：把冷却够了的 failed 复位成 pending（R86），带上限与定向（R87）。

    发送方不假设"对面永远不回来"——对端维护几分钟、链路抖一段，事件不该就此永久停在
    failed。但"永远回来不了"也要有个尽头：`max_revives` 用尽判 `dead`，不再自动复活。
    `ref`（`from_did:link_id`）只放出这一条，排障时不用把整张表的死信都吵醒。
    后台线程每 60 s 自己会做一次；这个端点用于排障时立刻触发。
    """
    from app import revpush
    with get_conn() as conn:
        revived = revpush.revive_failed(conn, older_than, max_revives, ref or None)
        return {"revived": revived, "dead": revpush.dead_count(conn),
                "ref": ref or None}


@router.get("/trust")
def get_trust(user: int = Depends(current_user)):
    with get_conn() as conn:
        return {"trust": entity.trust_list(conn)}


@router.post("/trust")
def post_trust(body: TrustBody, user: int = Depends(current_user)):
    """记一个对端节点的公钥（只存公钥；谁加的、什么时候都可查）。"""
    with get_conn() as conn:
        actor = _actor(conn, user)
        try:
            return entity.trust_add(conn, body.did, body.jwk, body.label, actor)
        except entity.EntityError as e:
            raise _map(e)


@router.delete("/trust/{did}")
def delete_trust(did: str, user: int = Depends(current_user)):
    with get_conn() as conn:
        return entity.trust_remove(conn, did)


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
    """撤链 + **入队广播**（R85）：撤链不等订阅者应答，投递交给后台队列。"""
    with get_conn() as conn:
        try:
            out = entity.revoke(conn, link_id, _actor(conn, user))
        except entity.EntityError as e:
            raise _map(e)
        out.update(entity.push_revocation(conn, int(link_id)))
        return out


@router.get("/links/{link_id}/revocation-envelope")
def get_revocation_envelope(link_id: int):
    """取一条撤链事件的**原始签名信封**（公开，无需登录）。

    为什么需要单独的端点：`/{did}/revocations` 是清单（带 ledger 坐标，方便核对），
    而"把这条撤回搬到另一个节点上"需要的是信封本身。R88 的中继场景里，收件方拿到的
    就是这一个对象；把它做成 GET 也让离线补拉（邮件/U 盘/中继）有统一的真值来源。
    """
    with get_conn() as conn:
        try:
            return entity.revocation_payload(conn, int(link_id))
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
