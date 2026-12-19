export class ECS {
  constructor(){this.entities=new Set();this.components=new Map();this.systems=[]}
  entity(id){this.entities.add(id);return id}
  add(e,n,d){if(!this.components.has(e))this.components.set(e,{});this.components.get(e)[n]=d;return this}
  get(e,n){const c=this.components.get(e);return c?c[n]:undefined}
  remove(e,n){const c=this.components.get(e);if(c)delete c[n]}
  addSystem(s){this.systems.push(s);this.systems.sort((a,b)=>(a.priority||50)-(b.priority||50))}
  update(dt){for(const s of this.systems){try{s.update?.(this,dt)}catch(e){console.warn('sys err',e)}}}
}
