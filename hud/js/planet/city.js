// city.js —— 由图书馆数据生成建筑/地标（文件→建筑，mime→类型）
/* global THREE */
import { makeLabel, radialTexture } from './scene.js';

export function kindOf(mime = '', title = '') {
  const m = (mime || '').toLowerCase();
  const t = (title || '').toLowerCase();
  if (m.startsWith('image/') || m.startsWith('video/') || m.startsWith('audio/')) return 'gallery';
  if (/python|javascript|json|sql|yaml|csv|dataset|code/.test(m) || /\.(py|js|ts|sql|csv|json|ya?ml)$/.test(t)) return 'datacenter';
  if (/pdf|word|document|markdown|text|note/.test(m) || /\.(md|txt|pdf|docx?)$/.test(t)) return 'tower';
  return 'tower';
}

const KIND_META = {
  tower: { label: '图书馆塔', color: 0x1b2c46, emissive: 0x0e4a6b, radius: 9 },
  datacenter: { label: '数据中心', color: 0x16233a, emissive: 0x0f766e, radius: 14 },
  gallery: { label: '展馆', color: 0x201a38, emissive: 0x4c2a86, radius: 11 },
};

function facadeTexture(hex) {
  const c = document.createElement('canvas');
  c.width = 64; c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = '#0a1220';
  g.fillRect(0, 0, 64, 128);
  g.fillStyle = hex;
  for (let y = 6; y < 124; y += 10) {
    for (let x = 6; x < 60; x += 10) {
      if (Math.random() > 0.35) g.fillRect(x, y, 5, 4);
    }
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  return tex;
}

function addGlow(group, pos, rgb, size) {
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({
    map: radialTexture(rgb), transparent: true, opacity: 0.55,
    depthWrite: false, blending: THREE.AdditiveBlending, fog: false,
  }));
  sp.scale.set(size, size, 1);
  sp.position.copy(pos);
  group.add(sp);
  return sp;
}

export function buildCity(scene, files, world) {
  const group = new THREE.Group();
  const buildings = [];

  // 中央地标：图书馆核心
  const coreMat = new THREE.MeshStandardMaterial({
    color: 0x0f2438, emissive: 0x0a4f74, emissiveIntensity: 0.9, roughness: 0.35, metalness: 0.5,
  });
  const core = new THREE.Mesh(new THREE.CylinderGeometry(3.4, 6, 44, 6), coreMat);
  core.position.set(0, 22, 0);
  core.castShadow = true;
  group.add(core);
  const coreTop = new THREE.Mesh(new THREE.OctahedronGeometry(6, 0),
    new THREE.MeshStandardMaterial({ color: 0x7dd3fc, emissive: 0x0891b2, emissiveIntensity: 1.4 }));
  coreTop.position.set(0, 49, 0);
  group.add(coreTop);
  addGlow(group, new THREE.Vector3(0, 47, 0), '125,211,252', 72);

  const coreLight = new THREE.PointLight(0x38bdf8, 1.4, 150, 2);
  coreLight.position.set(0, 26, 0);
  group.add(coreLight);

  const coreLabel = makeLabel('图书馆核心 · ' + (world?.name || '我的星球'), '#a5f3fc');
  coreLabel.position.set(0, 58, 0);
  group.add(coreLabel);
  buildings.push({
    id: 'core', kind: 'core', title: '图书馆核心', subtitle: '世界概览与总入口',
    position: new THREE.Vector3(0, 0, 0), radius: 10, height: 50, mesh: core, label: coreLabel,
    file: null, glow: coreTop,
  });

  // 文件 → 建筑
  files.forEach((f, i) => {
    const kind = kindOf(f.mime, f.title);
    const meta = KIND_META[kind] || KIND_META.tower;
    const ring = 78 + (i % 3) * 54;
    let ang = i * 2.399963 + 0.4;
    // 让出出生点正前方（+z 走廊），避免建筑挡住初始镜头
    const corridor = ((ang % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
    if (Math.abs(corridor - Math.PI / 2) < 0.5) ang += 1.1;
    const jitter = ((i % 5) - 2) * 5;
    const x = Math.cos(ang) * (ring + jitter);
    const z = Math.sin(ang) * (ring + jitter);
    const y = 0;

    let mesh;
    if (kind === 'datacenter') {
      mesh = new THREE.Mesh(new THREE.BoxGeometry(28, 14, 20),
        new THREE.MeshStandardMaterial({
          color: meta.color, emissive: meta.emissive, emissiveIntensity: 0.42,
          roughness: 0.4, metalness: 0.55,
        }));
      mesh.position.set(x, 7, z);
      mesh.castShadow = true; mesh.receiveShadow = true;
      const band = new THREE.Mesh(new THREE.BoxGeometry(28.6, 1.2, 20.6),
        new THREE.MeshBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.75 }));
      band.position.set(x, 9.4, z);
      group.add(band);
    } else if (kind === 'gallery') {
      mesh = new THREE.Mesh(new THREE.CylinderGeometry(9, 11, 20, 8),
        new THREE.MeshStandardMaterial({
          color: meta.color, emissive: meta.emissive, emissiveIntensity: 0.6,
          roughness: 0.32, metalness: 0.5,
        }));
      mesh.position.set(x, 10, z);
      mesh.castShadow = true;
      const halo = new THREE.Mesh(new THREE.TorusGeometry(12.5, 0.5, 8, 48),
        new THREE.MeshBasicMaterial({ color: 0xc4b5fd, transparent: true, opacity: 0.8 }));
      halo.rotation.x = Math.PI / 2;
      halo.position.set(x, 19, z);
      group.add(halo);
      addGlow(group, new THREE.Vector3(x, 12, z), '196,181,253', 46);
    } else {
      const h = 34 + (i % 5) * 9;
      const tex = facadeTexture('rgba(56,189,248,0.85)');
      tex.repeat.set(2, Math.max(2, Math.round(h / 14)));
      mesh = new THREE.Mesh(new THREE.BoxGeometry(13, h, 13),
        new THREE.MeshStandardMaterial({
          color: meta.color, emissive: 0x38bdf8, emissiveIntensity: 0.5,
          emissiveMap: tex, roughness: 0.45, metalness: 0.4,
        }));
      mesh.position.set(x, h / 2, z);
      mesh.castShadow = true; mesh.receiveShadow = true;
      const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.9, 8, 8),
        new THREE.MeshBasicMaterial({ color: 0x7dd3fc }));
      beacon.position.set(x, h + 1.6, z);
      group.add(beacon);
      addGlow(group, new THREE.Vector3(x, h, z), '56,189,248', 34);
    }

    group.add(mesh);

    // 光柱 + 地面光池：夜里也能在城市中定位建筑
    const beamColor = kind === 'datacenter' ? 0xfbbf24 : (kind === 'gallery' ? 0xc4b5fd : 0x38bdf8);
    const beam = new THREE.Mesh(
      new THREE.CylinderGeometry(0.9, 2.4, 46, 10, 1, true),
      new THREE.MeshBasicMaterial({ color: beamColor, transparent: true, opacity: 0.16,
        blending: THREE.AdditiveBlending, side: THREE.DoubleSide, depthWrite: false })
    );
    beam.position.set(x, 23, z);
    group.add(beam);

    const pool = new THREE.Mesh(new THREE.RingGeometry(meta.radius, meta.radius + 2.4, 40),
      new THREE.MeshBasicMaterial({ color: beamColor, transparent: true, opacity: 0.42, side: THREE.DoubleSide }));
    pool.rotation.x = -Math.PI / 2;
    pool.position.set(x, 0.1, z);
    group.add(pool);

    const label = makeLabel(f.title || '未命名文件', kind === 'datacenter' ? '#fde68a' : '#dbeafe', 22);
    label.position.set(x, (mesh.geometry.parameters.height || 30) + 10, z);
    group.add(label);

    buildings.push({
      id: 'f:' + (f.id ?? i), kind, title: f.title || '未命名文件',
      subtitle: meta.label, position: new THREE.Vector3(x, y, z),
      radius: meta.radius, height: (mesh.geometry.parameters.height || 24), mesh, label, file: f,
    });
  });

  // 城市边缘霓虹柱
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2;
    const r = 322;
    const pillar = new THREE.Mesh(new THREE.BoxGeometry(1.6, 26, 1.6),
      new THREE.MeshBasicMaterial({ color: 0x0ea5e9, transparent: true, opacity: 0.55 }));
    pillar.position.set(Math.cos(a) * r, 13, Math.sin(a) * r);
    group.add(pillar);
    addGlow(group, new THREE.Vector3(Math.cos(a) * r, 26, Math.sin(a) * r), '56,189,248', 26);
  }

  for (const y of [10, 24, 38]) {
    const band = new THREE.Mesh(new THREE.TorusGeometry(6.2, 0.28, 8, 40),
      new THREE.MeshBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.75 }));
    band.rotation.x = Math.PI / 2;
    band.position.y = y;
    group.add(band);
  }

  scene.add(group);
  return { group, buildings, core, coreLabel };
}

export function districtOf(kind) {
  return KIND_META[kind]?.label || '公共区';
}
