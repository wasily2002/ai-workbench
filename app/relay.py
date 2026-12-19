from fastapi import APIRouter
from app.dht import dht_announce, dht_lookup, dht_nearest

router = APIRouter()

@router.get("/api/relay/worlds")
def list_relay(): return dht_nearest(100)

@router.get("/api/relay/lookup/{world_id}")
def lookup(world_id): return dht_lookup(world_id)

@router.post("/api/relay/announce")
def announce(body: dict):
    return dht_announce(body["world_id"], body.get("manifest_hash",""),
                        body.get("endpoint",""), int(body.get("ttl", 3600)))
