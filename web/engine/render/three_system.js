export class ThreeRenderSystem {
  constructor(scene,camera,renderer){this.priority=90;this.scene=scene;this.camera=camera;this.renderer=renderer;this.meshes=new Map()}
  update(ecs,dt){
    for(const e of ecs.entities){
      const tr=ecs.get(e,'Transform'),m=ecs.get(e,'Mesh');
      if(!tr||!m)continue;
      let obj=this.meshes.get(e);
      if(!obj&&globalThis.THREE){
        const g=m.kind==='sphere'?new THREE.SphereGeometry(0.5,16,16):m.kind==='cylinder'?new THREE.CylinderGeometry(0.5,0.5,1,16):new THREE.BoxGeometry(1,1,1);
        obj=new THREE.Mesh(g,new THREE.MeshStandardMaterial({color:m.color||0x2563eb}));
        this.scene.add(obj);this.meshes.set(e,obj);
      }
      if(obj){obj.position.set(tr.position.x,tr.position.y,tr.position.z);obj.rotation.set(tr.rotation.x,tr.rotation.y,tr.rotation.z);obj.scale.set(tr.scale.x,tr.scale.y,tr.scale.z)}
    }
  }
}
