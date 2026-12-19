export class EventBus {
  constructor(){this.handlers=new Map()}
  on(e,fn){if(!this.handlers.has(e))this.handlers.set(e,new Set());this.handlers.get(e).add(fn);return()=>this.handlers.get(e)?.delete(fn)}
  emit(e,p){const s=this.handlers.get(e);if(s)for(const fn of s){try{fn(p)}catch(err){console.warn(err)}}}
}
