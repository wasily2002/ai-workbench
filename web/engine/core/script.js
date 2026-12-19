export class ScriptSystem {
  constructor(){this.priority=60}
  update(ecs,dt){for(const e of ecs.entities){const s=ecs.get(e,'Script');if(!s||!s.fn)continue;try{s.fn(ecs,e,dt)}catch(err){console.warn('script error',err)}}}
}
