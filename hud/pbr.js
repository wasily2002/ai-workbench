/* pbr.js — 真实材质层（R95）
 *
 * 目的：把「纯色 + 塑料感」的表面换成真实世界的贴图表面。
 * 为什么需要：真实世界的表面在人眼里的识别特征是
 *   ① 高频细节（颗粒、缝隙、污渍、划痕）——纯色永远给不出；
 *   ② 法线起伏（光斜射时出现明暗层次）——没有它，平面就是一块板；
 *   ③ 粗糙度不均（湿处亮、干处哑）——没有它，材质就像打了蜡的玩具；
 *   ④ 环境反射（天空/建筑映在玻璃和金属上）——没有它，金属只是灰色。
 * 本文件只负责 ①～③ 的贴图与 ④ 的环境，不碰场景逻辑。
 *
 * 素材来源：
 *   hud/tex/pbr/*.jpg  = ambientCG（CC0 公共领域），1K，含 color/normal/rough
 *   若某张贴图缺失，自动退化为同色纯材质，不会让页面变白板。
 */
(function () {
  const BASE = '/hud/tex/pbr/';
  const loader = new THREE.TextureLoader();
  const cache = new Map();
  const SRGB = (THREE.sRGBEncoding !== undefined) ? THREE.sRGBEncoding : null;

  // 老版 three 用 encoding，新版用 colorSpace。两代都写上，避免「贴图发灰」。
  function markSRGB(t) {
    if (!t) return t;
    if (SRGB !== null) t.encoding = SRGB;
    if ('colorSpace' in t && THREE.SRGBColorSpace) t.colorSpace = THREE.SRGBColorSpace;
    return t;
  }

  function anisotropy() {
    try {
      const r = window.__wbRenderer;
      const max = r && r.capabilities ? (r.capabilities.getMaxAnisotropy ? r.capabilities.getMaxAnisotropy() : r.capabilities.maxAnisotropy) : 1;
      return Math.min(8, max || 1);
    } catch (_) { return 1; }
  }

  // repeat = 1 / tileMeters：贴图对象上不设 repeat，由几何 UV（米制）决定平铺次数。
  // 这样一块 14 m 宽、2400 m 长的路面和一块 14×14 的路面用的是同一个纹理，
  // 石子的实际大小恒定 —— 这是「看起来像真的」最关键的一条。
  function tex(name, kind, tileMeters) {
    const key = name + ':' + kind;
    if (cache.has(key)) return cache.get(key);
    const t = loader.load(BASE + name + '_' + kind + '.jpg', function (tx) {
      // 加载完成的标记 + 唤醒所有等它的材质。
      // 没有这一步时，贴图还没到就先挂上去，采样结果是纯黑 —— 首帧整片地面/整栋楼是黑的。
      t.userData.ready = true;
      const cbs = t.userData.cbs || [];
      t.userData.cbs = [];
      for (const f of cbs) { try { f(t); } catch (_) {} }
    });
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.anisotropy = anisotropy();
    if (kind === 'color') markSRGB(t);
    if (tileMeters) t.repeat.set(1 / tileMeters, 1 / tileMeters);
    t.userData = { ready: false, cbs: [] };
    cache.set(key, t);
    return t;
  }

  // 米制 UV：把几何 UV（0..1）改写成「以米为单位」的平面坐标。
  // 只对共享几何的面片（路面、跑道、地砖）有效——它们尺寸一致，改写一次全场正确。
  function metersUV(geo, wMeters, hMeters, origin) {
    const uv = geo.attributes.uv;
    const o = origin || [0, 0];
    for (let i = 0; i < uv.count; i++) {
      uv.setXY(i, uv.getX(i) * wMeters + o[0], uv.getY(i) * hMeters + o[1]);
    }
    uv.needsUpdate = true;
    return geo;
  }

  // 共享几何但每实例尺寸不同的物体（楼体箱体）用世界坐标 UV：
  // 立面按「水平周长投影 + 高度」取样，窗户大小与楼层高度就跟真实尺度一致，
  // 不会一栋 90 m 的楼和 9 m 的楼用同一张被拉伸的窗户图。
  function worldUV(mat, opts) {
    const o = Object.assign({ horizontal: 0.18, vertical: 0.20, from: 0 }, opts || {});
    mat.userData.worldUV = o;
    const prev = mat.onBeforeCompile;
    mat.onBeforeCompile = function (sh) {
      if (prev) prev.call(this, sh);
      sh.vertexShader = 'varying vec2 vWbUV;\nvarying float vWbY;\n' + sh.vertexShader;
      sh.vertexShader = sh.vertexShader.replace(
        '#include <begin_vertex>',
        `#include <begin_vertex>
         {
           #ifdef USE_INSTANCING
             vec4 wbWp = modelMatrix * instanceMatrix * vec4(transformed, 1.0);
           #else
             vec4 wbWp = modelMatrix * vec4(transformed, 1.0);
           #endif
           // 立面朝向决定横向坐标：面向 ±Z 的墙面用 x，面向 ±X 的用 z。
           // 用物体空间法线判断（不经过视图矩阵），转角处不会互换，也不会出现被压扁的窗户。
           float wbH = abs(normal.x) > abs(normal.z) ? wbWp.z : wbWp.x;
           // R102：from 是"UV 的米制零点"。楼基与商铺带都坐在地形上（base 不等于 0），
           // 不做这段偏移时，3.8 m 高的首层立面就会从贴图 v=0.45 起采样 —— 只看到招牌底板
           // 那一条深褐，橱窗整段被挤出采样范围。from 传地面高度即可对齐。
           float wbY = wbWp.y - ${Number(o.from || 0).toFixed(3)};
           vWbUV = vec2(wbH * ${o.horizontal.toFixed(4)}, wbY * ${o.vertical.toFixed(4)});
           vWbY = wbWp.y;
         }`
      );
      sh.fragmentShader = 'varying vec2 vWbUV;\nvarying float vWbY;\n' + sh.fragmentShader;
      sh.fragmentShader = sh.fragmentShader.replace(
        '#include <map_fragment>',
        `#ifdef USE_MAP
           diffuseColor *= texture2D(map, vWbUV);
         #endif`
      );
      // 自发光贴图也要跟着世界 UV 走，否则窗户的灯会按 0..1 拉伸成整面暖色板。
      // 窗户在贴图里比墙面亮，天然就是一张"亮窗掩码"，不用另做一张。
      if (o.emissive) {
        sh.fragmentShader = sh.fragmentShader.replace(
          '#include <emissivemap_fragment>',
          `#ifdef USE_EMISSIVEMAP
             totalEmissiveRadiance *= texture2D(emissiveMap, vWbUV).rgb;
           #endif`
        );
      }
      if (o.from !== undefined && o.from !== null) {
        // R105：接触阴影（AO）。原来只有一条 0–8 m 的"近地脏"（乘 0.82），
        // 那是污渍，不是遮挡 —— 它太淡太高，屏幕上看不出来，物体仍然像"贴"在地面上。
        // 真实世界的墙根有一条 1–2 m 的暗角：天光被地面和相邻体量挡掉，
        // 亮度从墙根 0.5 左右快速恢复到 1.0。这条暗角是"物体站在地上"最直接的读数。
        const ao = (o.ao === undefined ? 1.6 : o.ao);
        const aoMin = (o.aoMin === undefined ? 0.52 : o.aoMin);
        sh.fragmentShader = sh.fragmentShader.replace(
          '#include <color_fragment>',
          `#include <color_fragment>
           {
             float wbH = max(vWbY - ${Number(o.from).toFixed(2)}, 0.0);
             // 接触阴影：0–${ao.toFixed(2)} m
             diffuseColor.rgb *= ${aoMin.toFixed(2)} + ${(1 - aoMin).toFixed(2)} * smoothstep(0.0, ${ao.toFixed(2)}, wbH);
             // 近地污渍：0–8 m，轻微
             diffuseColor.rgb *= 1.0 - 0.13 * (1.0 - smoothstep(0.0, 8.0, wbH));
           }`
        );
      }
    };
    mat.needsUpdate = true;
    return mat;
  }

  // ---------- 程序化建筑立面 ----------
  // 为什么不用照片：立面要一格格窗户 + 随机亮灯 + 玻璃反射，照片会在平铺时露出重复，
  // 而且照片里的窗户尺寸和我们的楼层高度对不上。这里按「一张图 = 6 开间 × 4 层」生成。
  // R122：变体表。同一条街上相邻两栋楼如果共用一张立面图，无论画得多细，
  // 一眼就能看出"格子对齐" —— 这是航拍与街景里最后一块大面积"同一张图"的来源。
  // 真实街区里楼层高度本来就不齐（3.0 / 3.6 / 3.9 m），窗垛宽窄也各不同。
  // 所以同一个 kind 出 3 套：高密（3.0 m 层高、窄垛、玻璃占比大）、标准（3.6）、
  // 老式（3.9、厚垛、石材感、亮灯略多）。12 张 1024² 贴图约 48 MB 显存，可接受。
  const FAC_VARS = [
    { rows: 9, inset: 9, pier: 4, sill: 6, litK: 0.80, tint: 'rgba(38,66,104,0.055)', floorM: 3.0 },
    { rows: 8, inset: 12, pier: 5, sill: 7, litK: 1.00, tint: 'rgba(0,0,0,0)', floorM: 3.6 },
    { rows: 7, inset: 13, pier: 6, sill: 8, litK: 1.30, tint: 'rgba(122,92,58,0.055)', floorM: 3.9 },
  ];
  window.PBR_FAC_VARS = FAC_VARS;

  function facade(kind, variant) {
    const v = Math.max(0, Math.min(FAC_VARS.length - 1, variant | 0));
    const key = 'facade:' + kind + ':' + v;
    if (cache.has(key)) return cache.get(key);
    const W = 1024, H = 1024;
    const c = document.createElement('canvas');
    c.width = W; c.height = H;
    const g = c.getContext('2d');
    const rnd = (function (s) { let x = s | 0; return function () { x = (x * 1103515245 + 12345) & 0x7fffffff; return x / 0x7fffffff; }; })(kind.length * 977 + 13 + v * 613);

    // R101：ROWS 4 → 8。一张图 6 开间 × 8 层 = 20 m × 28.8 m，100 m 高的楼只重复 3.5 次
    // （原来 4 层一张、重复 7 次，「同一张窗户阵列」是最容易被一眼认出 CG 的地方）。
    const COLS = 6;
    const VV = FAC_VARS[v];
    const ROWS = VV.rows;
    const cw = W / COLS, ch = H / ROWS;
    const style = {
      // R104：整片调亮。原来的 glassBot '#33414f' 是"夜里没开灯"的玻璃，
      // 而白天玻璃幕墙的本质是**反射天空**：它比墙更亮、更蓝，不是更黑。
      // 这一条错了，整条街看起来就是"集装箱堆"而不是"写字楼群"。
      // R104：上一版整体提亮是对的，但提亮之后窗格失去了对比 —— 变成"浅灰大板 + 白横带"，
      // 这比原来更假。真实玻璃幕墙的读数是「上段反射天空（亮）+ 下段室内（暗）+ 窗框是一道阴影线」，
      // 不是「整块灰」。所以：墙/顶亮，底部反而要压暗，窗框改用深色而不是浅色。
      // 另外 lit（亮灯窗）从 0.16 降到 0.05 —— 白天看到一整片暖黄色块是最刺眼的"游戏假"。
      // R105：试过用"整体回落 12%"去修飞行档的过曝 —— **回滚了**。
      // 回落对高空帮助有限（mip 平均后的白来自"没有低频对比"，不是"太亮"），
      // 却把近景街道压成阴天，窗格对比重新糊掉。
      // 判据：不要用一个全局亮度去修某个视角的局部问题 —— 高空发白要靠"远景贴图有低频对比"解决。
      glass: { wall: '#8b95a1', mullion: '#6a747f', glassTop: '#cfe0ef', glassBot: '#42505c', lit: 0.05 },
      stone: { wall: '#8e8779', mullion: '#6d675c', glassTop: '#b8c9d8', glassBot: '#434e59', lit: 0.04 },
      brick: { wall: '#8a5a4a', mullion: '#5e3a2e', glassTop: '#a3b5c3', glassBot: '#3c4652', lit: 0.04 },
      metal: { wall: '#9aa2ac', mullion: '#79838d', glassTop: '#c9dbeb', glassBot: '#4b5a68', lit: 0.05 },
    }[kind] || { wall: '#8d8579', mullion: '#6f6a61', glassTop: '#7d8ea0', glassBot: '#2c3239', lit: 0.22 };

    // 墙体底（带极细颗粒，远看是干净墙面，近看有材质）
    g.fillStyle = style.wall;
    g.fillRect(0, 0, W, H);
    if (VV.tint !== 'rgba(0,0,0,0)') {
      g.fillStyle = VV.tint;
      g.fillRect(0, 0, W, H);
    }
    const img = g.getImageData(0, 0, W, H);
    const p = img.data;
    for (let i = 0; i < p.length; i += 4) {
      const n = (rnd() - 0.5) * 16;
      p[i] += n; p[i + 1] += n; p[i + 2] += n;
    }
    g.putImageData(img, 0, 0);

    if (kind === 'brick') {
      // 砖缝：错缝排列，缝比砖暗
      for (let y = 0, row = 0; y < H; y += 14, row++) {
        g.fillStyle = 'rgba(0,0,0,0.16)';
        g.fillRect(0, y, W, 2);
        const off = (row % 2) * 16;
        for (let x = -off; x < W; x += 32) {
          g.fillRect(x, y, 2, 14);
        }
      }
    }

    // R101：不规则化。真实立面不会每格都一样 —— 10% 的窗做成跨两层的落地窗，
    // 6% 的窗加百叶（横向细条），并把"被落地窗占掉的下一层格子"记下来跳过。
    const skip = new Set();
    for (let r = 0; r < ROWS; r++) {
      for (let cIdx = 0; cIdx < COLS; cIdx++) {
        if (skip.has(r * COLS + cIdx)) continue;
        const x = cIdx * cw, y = r * ch;
        // 每层的窗台梁：真实立面横向线条比竖向粗，这是"像写字楼"的关键
        g.fillStyle = style.mullion;
        g.fillRect(x, y + ch - VV.sill, cw, VV.sill);   // 窗台梁，厚度随变体（老式更厚）
        g.fillRect(x + cw - VV.pier, y, VV.pier, ch);
        const inset = VV.inset;
        const tall = r < ROWS - 1 && rnd() < 0.10;
        if (tall) skip.add((r + 1) * COLS + cIdx);
        const gx = x + inset, gy = y + inset, gw = cw - inset * 2 - 8;
        const gh = tall ? (ch * 2 - inset * 2 - 12) : (ch - inset * 2 - 12);
        const louvre = !tall && rnd() < 0.06;
        // 玻璃：上亮下暗的渐变，模拟天光反射（不是纯色块）
        const grad = g.createLinearGradient(gx, gy, gx, gy + gh);
        grad.addColorStop(0, style.glassTop);
        grad.addColorStop(0.30, style.glassTop);
        grad.addColorStop(0.58, style.glassBot);
        grad.addColorStop(1, style.glassBot);
        g.fillStyle = grad;
        g.fillRect(gx, gy, gw, gh);
        // R109：玻璃反射。上亮下暗的统一渐变是一张「网格纸」——真实幕墙里
        // 每一格照到的角度都不同：高层的映天空与太阳，中低层的映街对面那栋楼。
        // 反射是整面墙唯一能提供「这是玻璃」线索的东西（metalness 被压到 0.15 以下，
        // 真实环境反射在本机 SwiftShader 下必黑），所以直接画进贴图。
        const refl = rnd();                       // 每格独立的反射强度
        if (kind !== 'brick') {
          // 天空亮块：一条从窗顶斜切下来的梯形，代表仰视天空的反射
          if (refl > 0.40) {
            const yy = gy + gh * (0.12 + refl * 0.20);
            g.fillStyle = `rgba(228,240,252,${0.10 + refl * 0.15})`;
            g.beginPath();
            g.moveTo(gx, gy);
            g.lineTo(gx + gw, gy + gh * 0.13);
            g.lineTo(gx + gw, yy + gh * 0.30);
            g.lineTo(gx, yy);
            g.closePath();
            g.fill();
          }
          // 对面楼：窗下半部一条压暗横带，高度随反射角变化
          if (refl < 0.64) {
            const bh = gh * (0.26 + refl * 0.28);
            g.fillStyle = `rgba(26,32,40,${0.18 + (1 - refl) * 0.14})`;
            g.fillRect(gx, gy + gh - bh, gw, bh);
          }
        }
        // 窗洞：幕墙玻璃是凹进结构里 100–150 mm 的，上沿会投下一条硬阴影。
        // 平面贴图没有厚度，只能靠这条暗线读出"凹进去"。
        g.fillStyle = 'rgba(0,0,0,0.34)';
        g.fillRect(gx, gy, gw, 4);
        g.fillStyle = 'rgba(0,0,0,0.12)';
        g.fillRect(gx, gy, 3, gh);
        // 窗中横档 + 竖中梃
        g.fillStyle = 'rgba(20,24,30,0.55)';
        g.fillRect(gx, gy + gh * 0.46, gw, 3);
        g.fillRect(gx + gw * 0.5 - 1.5, gy, 3, gh);
        // 亮灯：暖/冷两种色温，不代表「所有窗都亮」——真实夜里 1/3 左右
        if (rnd() < style.lit * VV.litK) {
          const warm = rnd() < 0.72;
          g.fillStyle = warm ? `rgba(255,208,140,${0.50 + rnd() * 0.35})` : `rgba(196,224,255,${0.42 + rnd() * 0.3})`;
          g.fillRect(gx + 2, gy + 2, gw - 4, gh * 0.44);
          // 室内深浅：亮窗里再压一条，避免整块纯色
          g.fillStyle = 'rgba(0,0,0,0.12)';
          g.fillRect(gx + 2, gy + gh * 0.40, gw - 4, 3);
        }
        if (louvre) {
          // 百叶：横向细条压在玻璃上，边缘留 3 px 玻璃
          g.fillStyle = 'rgba(214,218,222,0.62)';
          for (let yy = gy + 4; yy < gy + gh - 3; yy += 7) g.fillRect(gx + 3, yy, gw - 6, 3);
        }
        // 窗框阴影 + 窗台上沿的深色滴水线（真实立面每层都有一条）
        g.strokeStyle = 'rgba(0,0,0,0.30)';
        g.lineWidth = 2;
        g.strokeRect(gx - 1, gy - 1, gw + 2, gh + 2);
        g.fillStyle = 'rgba(0,0,0,0.16)';
        g.fillRect(x + 4, y, cw - 8, 3);

        // R110：时间痕迹。这是「照片感」与「CG 感」的分界：干净均匀的墙只可能
        // 存在于渲染图里，真实楼体每一跨都挂着外机、每一个窗台口都往下淌水。
        // 三样东西按窗格给概率，全部画进贴图（不增加任何面数）。
        if (rnd() < 0.13) {
          // 空调外机：窗下墙面挂一个外凸盒子。底边一条暗、内部几条横栅，
          // 平面贴图里这样读起来才有厚度。
          const aw = gw * 0.70, ah = Math.min(gh * 0.34, 46);
          const ax0 = gx + gw * 0.15, ay0 = gy + gh + 3;
          if (ay0 + ah < y + ch - 2) {
            g.fillStyle = 'rgba(188,190,188,0.88)';
            g.fillRect(ax0, ay0, aw, ah);
            g.fillStyle = 'rgba(255,255,255,0.30)';
            g.fillRect(ax0, ay0, aw, 2);
            g.fillStyle = 'rgba(0,0,0,0.26)';
            g.fillRect(ax0, ay0 + ah - 3, aw, 3);
            g.fillStyle = 'rgba(0,0,0,0.13)';
            for (let sy = 4; sy < ah - 4; sy += 5) g.fillRect(ax0 + 3, ay0 + sy, aw - 6, 1);
            // 支架：两根细竖线拖到窗台下沿，否则外机像贴在墙上的白纸
            g.fillStyle = 'rgba(0,0,0,0.20)';
            g.fillRect(ax0 + 4, ay0 + ah, 2, 8);
            g.fillRect(ax0 + aw - 6, ay0 + ah, 2, 8);
          }
        }
        if (rnd() < 0.38) {
          // 窗台口往下的雨渍：水从窗台冒出来，越往下越淡、越窄
          const sx = gx + 4 + rnd() * (gw - 8);
          const sh = gh * (0.45 + rnd() * 1.7);
          const sg = g.createLinearGradient(0, gy + gh, 0, gy + gh + sh);
          sg.addColorStop(0, `rgba(58,54,46,${(0.09 + rnd() * 0.09).toFixed(3)})`);
          sg.addColorStop(0.55, `rgba(58,54,46,${(0.03 + rnd() * 0.04).toFixed(3)})`);
          sg.addColorStop(1, 'rgba(58,54,46,0)');
          g.fillStyle = sg;
          g.fillRect(sx, gy + gh, 1 + rnd() * 2.5, sh);
        }
        if (rnd() < 0.22) {
          // 窗框积灰：玻璃贴着窗框的一圈比中间脏，下沿尤其明显
          g.fillStyle = 'rgba(70,64,54,0.10)';
          g.fillRect(gx, gy + gh - Math.max(3, gh * 0.10), gw, Math.max(3, gh * 0.10));
        }
      }
    }
    // R106：低频带。这是 R97/R105 一直没解决的那件事的正面解法。
    // 一张 20 m × 28.8 m 的立面贴图，在 220 m 高空只占约 140 px；每扇窗 2–3 px，
    // mip 平均把窗格全部抹掉，屏幕上剩下的是"这张图的平均色"——于是 2000 栋楼是一个白块。
    // 要救的不是分辨率（提高到 4096 也一样），而是**图内部自己要有低频对比**：
    // 让一张图里就有 4 条楼层亮带 + 2 条开间列带，mip 平均后仍留下可分辨的明暗。
    // 现实依据：真实写字楼有成片的"这半层在装修 / 这几跨是机房"，本来就不是均匀的。
    for (let band = 0; band < 4; band++) {
      const d = (rnd() - 0.5) * 0.20;                 // ±10%，超过 ±14% 会洗掉窗格
      g.fillStyle = d < 0 ? `rgba(0,0,0,${(-d).toFixed(3)})` : `rgba(255,255,255,${d.toFixed(3)})`;
      g.fillRect(0, band * (H / 4), W, H / 4);
    }
    for (let cb = 0; cb < 2; cb++) {
      const d = (rnd() - 0.5) * 0.12;                 // 列向 ±6%
      g.fillStyle = d < 0 ? `rgba(0,0,0,${(-d).toFixed(3)})` : `rgba(255,255,255,${d.toFixed(3)})`;
      g.fillRect(cb * (W / 2), 0, W / 2, H);
    }
    // 竖向雨痕（真实楼体几十年下来的水渍，集中在下半部）
    for (let i = 0; i < 90; i++) {
      const x = rnd() * W;
      const h = 60 + rnd() * 520;
      const y0 = rnd() * (H - h);
      const grad = g.createLinearGradient(x, y0, x, y0 + h);
      grad.addColorStop(0, 'rgba(0,0,0,0)');
      grad.addColorStop(0.5, `rgba(0,0,0,${0.03 + rnd() * 0.05})`);
      grad.addColorStop(1, 'rgba(0,0,0,0)');
      g.fillStyle = grad;
      g.fillRect(x, y0, 1 + rnd() * 3, h);
    }
    const t = new THREE.CanvasTexture(c);
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.anisotropy = anisotropy();
    markSRGB(t);
    cache.set(key, t);
    return t;
  }

  // 真实材质工厂：name=ambientCG 资产名，tileMeters=这张贴图在真实世界里覆盖多少米
  function surface(name, opts) {
    const o = Object.assign({ tileMeters: 4, rough: 1, metal: 0, normalScale: 1, color: 0xffffff }, opts || {});
    // 先只给纯色，贴图到位后再挂上去（见 tex 的回调）。
    // 直接挂一张还没加载完的贴图 = 采样黑，整条街在首帧会是一片黑。
    const mat = new THREE.MeshStandardMaterial(Object.assign(
      { color: o.color, roughness: o.rough, metalness: o.metal }, o.extra || {}));
    const cm = tex(name, 'color', o.tileMeters);
    const nm = tex(name, 'normal', o.tileMeters);
    const rm = tex(name, 'rough', o.tileMeters);
    const apply = () => {
      let changed = false;
      if (cm.userData.ready && mat.map !== cm) { mat.map = cm; changed = true; }
      if (nm.userData.ready && mat.normalMap !== nm) { mat.normalMap = nm; changed = true; }
      if (rm.userData.ready && mat.roughnessMap !== rm) { mat.roughnessMap = rm; changed = true; }
      if (changed) {
        mat.normalScale = new THREE.Vector2(o.normalScale, o.normalScale);
        // 贴图自带颜色，纯色兜底要退回白，否则会二次染色（沥青被压成纯黑）。
        // 顶点色材质（地形）不受影响：顶点色是乘在 map 上的。
        mat.color.set(o.keepColor ? o.color : 0xffffff);
        mat.needsUpdate = true;
      }
    };
    for (const t of [cm, nm, rm]) {
      if (t.userData.ready) apply();
      else t.userData.cbs.push(apply);
    }
    mat.userData.pbrName = name;
    mat.userData.applyPBR = apply;
    return mat;
  }

  // ---------- 环境光照（PMREM） ----------
  // 没有环境反射时，金属和高光材质在渲染器眼里只有"一个点的漫反射"，
  // 于是整片场景像塑料。这里用一个天空渐变 + 地面 + 一片暖色高光组成微型环境，
  // 预滤波成辐照度贴图，给所有 MeshStandardMaterial 当 environment。
  let ENV = null;
  function env(renderer, kind) {
    if (ENV) return ENV;
    try {
      const pmrem = new THREE.PMREMGenerator(renderer);
      pmrem.compileEquirectangularShader();
      const s = new THREE.Scene();
      // 天空穹：上冷下暖，与场景雾色一致
      const skyGeo = new THREE.SphereGeometry(50, 32, 24);
      const skyMat = new THREE.ShaderMaterial({
        side: THREE.BackSide,
        uniforms: {
          top: { value: new THREE.Color(kind === 'mars' ? 0x4a2318 : 0x24364b) },
          mid: { value: new THREE.Color(kind === 'mars' ? 0x8a5a3c : 0x6f8095) },
          bot: { value: new THREE.Color(kind === 'mars' ? 0x2a1810 : 0x191c21) },
        },
        vertexShader: 'varying vec3 vP; void main(){ vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
        fragmentShader: `varying vec3 vP; uniform vec3 top, mid, bot;
          void main(){
            float h = clamp(normalize(vP).y * 0.5 + 0.5, 0.0, 1.0);
            vec3 c = h > 0.5 ? mix(mid, top, (h - 0.5) * 2.0) : mix(bot, mid, h * 2.0);
            gl_FragColor = vec4(c, 1.0);
          }`,
      });
      s.add(new THREE.Mesh(skyGeo, skyMat));
      // 太阳片：给玻璃一个明确的高光来源，尺寸按角直径放大，避免噪点
      const sun = new THREE.Mesh(new THREE.SphereGeometry(4, 16, 12),
        new THREE.MeshBasicMaterial({ color: new THREE.Color(0xfff2d8).multiplyScalar(9) }));
      sun.position.set(-22, 18, -30);
      s.add(sun);
      const target = pmrem.fromScene(s, 0.04);
      ENV = target.texture;
      pmrem.dispose();
      skyGeo.dispose();
    } catch (err) {
      console.warn('pbr env failed', err);
      ENV = null;
    }
    return ENV;
  }

  // 画布纹理统一按 sRGB 解释。不开这一步时，渲染器切到 sRGB 输出后
  // 所有程序化贴图会被当成线性值再转一次，整片场景发白 —— 这是"玩具感"最常见的来源。
  try {
    const _CT = THREE.CanvasTexture;
    const Wrapped = function (canvas, mapping, wrapS, wrapT, magFilter, minFilter, format, type, anisotropy) {
      const t = new _CT(canvas, mapping, wrapS, wrapT, magFilter, minFilter, format, type, anisotropy);
      markSRGB(t);
      return t;
    };
    Wrapped.prototype = _CT.prototype;
    THREE.CanvasTexture = Wrapped;
  } catch (_) {}

  window.PBRKit = { tex, metersUV, worldUV, facade, surface, env, markSRGB, cache };
})();
