export function compileSceneSpec(spec){
  const ecs = new (globalThis.ECS || class{constructor(){this.entities=new Set();this.components=new Map()}entity(id){this.entities.add(id);return id}add(e,k,v){if(!this.components.has(e))this.components.set(e,{});this.components.get(e)[k]=v}get(e,k){return this.components.get(e)?.[k]}})();
  (spec.objects||[]).forEach((o,i)=>{
    const id=o.id??i;ecs.entity(id);
    ecs.add(id,'Transform',{position:{x:o.x||0,y:o.y||0,z:o.z||0},rotation:{x:0,y:0,z:0},scale:{x:1,y:1,z:1}});
    ecs.add(id,'Mesh',{kind:o.type||'box',color:o.color||0x2563eb});
    if(o.type==='portal')ecs.add(id,'Portal',{target:o.target||''});
  });
  return ecs;
}
