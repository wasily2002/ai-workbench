export class PhysicsSystem {
  constructor(){this.priority=70;this.enabled=false;this.world=null}
  async init(){try{const R=await import('https://cdn.skypack.dev/@dimforge/rapier3d-compat');await R.init();this.world=new R.World({x:0,y:-9.81,z:0});this.enabled=true}catch(e){console.warn('Rapier not available')}}
  update(ecs,dt){if(!this.enabled||!this.world)return;this.world.timestep=dt;this.world.step()}
}
