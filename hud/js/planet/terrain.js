// terrain.js —— 程序化星球表面：地形/城市平台/道路/广场/远山
/* global THREE */

const CITY_R = 330;      // 城市平台半径
const WORLD_R = 1600;    // 地面尺寸

function noise2(x, z) {
  const s = Math.sin(x * 0.021) * Math.cos(z * 0.017)
          + Math.sin((x + z) * 0.011) * 0.6
          + Math.cos(x * 0.045 - z * 0.03) * 0.35;
  return s / 1.95;
}

export function heightAt(x, z) {
  const r = Math.hypot(x, z);
  if (r < CITY_R) return 0;
  const rim = Math.min(1, (r - CITY_R) / 260);
  const hills = (noise2(x, z) + 0.35) * 26 * rim;
  return Math.max(0, hills);
}

export function buildTerrain(scene) {
  const group = new THREE.Group();

  const seg = 120;
  const geo = new THREE.PlaneGeometry(WORLD_R, WORLD_R, seg, seg);
  geo.rotateX(-Math.PI / 2);
  const posAttr = geo.attributes.position;
  const colors = new Float32Array(posAttr.count * 3);
  const cInner = new THREE.Color(0x101c2e);
  const cOuter = new THREE.Color(0x0a2436);
  const cHill = new THREE.Color(0x123b4d);
  const tmp = new THREE.Color();

  for (let i = 0; i < posAttr.count; i++) {
    const x = posAttr.getX(i), z = posAttr.getZ(i);
    const y = heightAt(x, z);
    posAttr.setY(i, y);
    const r = Math.hypot(x, z);
    const t = Math.min(1, Math.max(0, (r - CITY_R) / 420));
    tmp.copy(cInner).lerp(cOuter, t);
    if (y > 2) tmp.lerp(cHill, Math.min(1, y / 26));
    colors[i * 3] = tmp.r; colors[i * 3 + 1] = tmp.g; colors[i * 3 + 2] = tmp.b;
  }
  geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  geo.computeVertexNormals();

  const ground = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({
    vertexColors: true, roughness: 0.92, metalness: 0.04, flatShading: false,
  }));
  ground.receiveShadow = true;
  group.add(ground);

  // 广场
  const plaza = new THREE.Mesh(
    new THREE.CircleGeometry(46, 64),
    new THREE.MeshStandardMaterial({ color: 0x0d1d33, roughness: 0.55, metalness: 0.35 })
  );
  plaza.rotation.x = -Math.PI / 2;
  plaza.position.y = 0.06;
  plaza.receiveShadow = true;
  group.add(plaza);

  // 环内界标线
  const plazaRing = new THREE.Mesh(
    new THREE.RingGeometry(45, 47.5, 96),
    new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.5, side: THREE.DoubleSide })
  );
  plazaRing.rotation.x = -Math.PI / 2;
  plazaRing.position.y = 0.08;
  group.add(plazaRing);

  // 环路
  const roadMat = new THREE.MeshStandardMaterial({ color: 0x0b1526, roughness: 0.7, metalness: 0.3 });
  for (const r of [92, 168, 246, 318]) {
    const ring = new THREE.Mesh(new THREE.RingGeometry(r - 4, r + 4, 128), roadMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.04;
    ring.receiveShadow = true;
    group.add(ring);
    const edge = new THREE.Mesh(
      new THREE.RingGeometry(r + 4, r + 4.8, 128),
      new THREE.MeshBasicMaterial({ color: 0x1e4b78, transparent: true, opacity: 0.55, side: THREE.DoubleSide })
    );
    edge.rotation.x = -Math.PI / 2;
    edge.position.y = 0.05;
    group.add(edge);
  }

  // 放射道路
  const roads = 8;
  for (let i = 0; i < roads; i++) {
    const a = (i / roads) * Math.PI * 2;
    const len = CITY_R - 46;
    const road = new THREE.Mesh(new THREE.PlaneGeometry(7, len), roadMat);
    road.rotation.x = -Math.PI / 2;
    road.rotation.z = -a;
    const mid = 46 + len / 2;
    road.position.set(Math.cos(a) * mid, 0.035, Math.sin(a) * mid);
    road.receiveShadow = true;
    group.add(road);
  }

  // 远山剪影
  const hillMat = new THREE.MeshStandardMaterial({ color: 0x0c2436, roughness: 1 });
  for (let i = 0; i < 18; i++) {
    const a = (i / 18) * Math.PI * 2 + 0.3;
    const r = 640 + (i % 4) * 70;
    const h = 90 + (i % 5) * 46;
    const cone = new THREE.Mesh(new THREE.ConeGeometry(90 + (i % 3) * 30, h, 6), hillMat);
    cone.position.set(Math.cos(a) * r, h / 2 - 10, Math.sin(a) * r);
    cone.rotation.y = a;
    group.add(cone);
  }

  scene.add(group);
  return { group, heightAt };
}
