// TrailMate hero: a low-poly Himalayan range at dawn, drawn with Three.js.
// Warm sunrise light on one side of every ridge, cool violet shadow on the other, glowing contour lines,
// twinkling stars, drifting snow and bloom. The saffron trail grows with each agent step and the
// summit beacon lights up when a booking is saved. Public API: window.trail.step(n) / summit() / reset().
import * as THREE from "three";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

function init() {
  const canvas = document.getElementById("terrain");
  if (!canvas) return;
  const host = canvas.parentElement;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
  } catch {
    canvas.remove(); // no WebGL: the CSS gradient behind stays as the backdrop
    return;
  }
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;

  const scene = new THREE.Scene();
  scene.fog = new THREE.FogExp2(0x141444, 0.022);
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 220);

  // ---------- sky: night overhead, ember glow on the horizon where the sun is rising ----------
  const sunDir = new THREE.Vector3(0.75, 0.05, -0.65).normalize();
  const sky = new THREE.Mesh(
    new THREE.SphereGeometry(120, 40, 20),
    new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false,
      uniforms: { sunDir: { value: sunDir } },
      vertexShader: `varying vec3 vDir;
        void main(){ vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
      fragmentShader: `varying vec3 vDir; uniform vec3 sunDir;
        void main(){
          vec3 d = normalize(vDir); float h = d.y;
          vec3 top = vec3(0.020, 0.024, 0.085), mid = vec3(0.10, 0.075, 0.30), hor = vec3(1.0, 0.42, 0.26);
          vec3 col = mix(mid, top, smoothstep(0.02, 0.55, h));
          float s = max(dot(d, sunDir), 0.0);
          col = mix(col, hor, (1.0 - smoothstep(-0.04, 0.24, h)) * (0.25 + 0.75 * pow(s, 4.0)));
          col += vec3(1.0, 0.75, 0.45) * pow(s, 90.0) * 1.6;
          gl_FragColor = vec4(col, 1.0);
        }`,
    })
  );
  sky.renderOrder = -1;
  scene.add(sky);

  // ---------- terrain ----------
  const hash = (x, y) => { const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453; return s - Math.floor(s); };
  const noise = (x, y) => {
    const xi = Math.floor(x), yi = Math.floor(y), xf = x - xi, yf = y - yi;
    const u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf);
    const a = hash(xi, yi), b = hash(xi + 1, yi), c = hash(xi, yi + 1), d = hash(xi + 1, yi + 1);
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
  };
  const ridged = (x, y) => {
    let t = 0, amp = 0.5, f = 1, w = 0;
    for (let i = 0; i < 5; i++) { const n = 1 - Math.abs(noise(x * f, y * f) * 2 - 1); t += amp * n * n; w += amp; amp *= 0.5; f *= 2.1; }
    return t / w;
  };
  const PEAK = { x: 1.5, z: -10 };
  const height = (x, z) => {
    let far = Math.min(1, Math.max(0, (8 - z) / 24)); far = far * far * (3 - 2 * far);
    let h = ridged(x * 0.11 + 3.1, z * 0.11 + 1.7) * (1.1 + 5.2 * far);
    const dx = x - PEAK.x, dz = z - PEAK.z;
    h += 5.2 * Math.exp(-(dx * dx + dz * dz) / 22);
    h -= 1.3 * Math.exp(-(x * x) / 40) * (1 - far); // a valley floor where the trail starts
    return h - 1.2;
  };

  let geo = new THREE.PlaneGeometry(76, 48, 150, 96);
  geo.rotateX(-Math.PI / 2);
  geo.translate(0, 0, -13);
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) pos.setY(i, height(pos.getX(i), pos.getZ(i)));
  geo = geo.toNonIndexed();
  geo.computeVertexNormals();

  // colour each face by height and slope: deep indigo valleys, violet rock, snow on high flat faces
  const p = geo.attributes.position, nrm = geo.attributes.normal;
  const cols = new Float32Array(p.count * 3);
  const deep = new THREE.Color("#141a46"), rock = new THREE.Color("#3a347c"), snow = new THREE.Color("#c9cff4"), tmp = new THREE.Color();
  for (let i = 0; i < p.count; i += 3) {
    const h = (p.getY(i) + p.getY(i + 1) + p.getY(i + 2)) / 3;
    const flat = (nrm.getY(i) + nrm.getY(i + 1) + nrm.getY(i + 2)) / 3;
    tmp.copy(deep).lerp(rock, Math.min(1, Math.max(0, (h + 0.5) / 4)));
    const s = Math.min(1, Math.max(0, (h - 3.2) / 1.6)) * Math.min(1, Math.max(0, (flat - 0.45) / 0.3));
    tmp.lerp(snow, s);
    const j = hash(i * 0.37, h) * 0.08 - 0.04; // tiny variation so faces read as facets
    const m = 1 + j * 3;
    for (let k = 0; k < 3; k++) { cols[(i + k) * 3] = tmp.r * m; cols[(i + k) * 3 + 1] = tmp.g * m; cols[(i + k) * 3 + 2] = tmp.b * m; }
  }
  geo.setAttribute("color", new THREE.BufferAttribute(cols, 3));
  scene.add(new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 0.88, metalness: 0.05 })));

  // glowing topographic contour lines laid over the same surface
  const contours = new THREE.Mesh(geo, new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    uniforms: { low: { value: new THREE.Color("#3fbfae") }, high: { value: new THREE.Color("#ffb547") } },
    vertexShader: `varying float vH; varying float vDepth;
      void main(){ vec4 wp = modelMatrix * vec4(position, 1.0); vH = wp.y; vec4 mv = viewMatrix * wp; vDepth = -mv.z; gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `varying float vH; varying float vDepth; uniform vec3 low; uniform vec3 high;
      void main(){
        float k = vH * 2.2;
        float line = 1.0 - min(abs(fract(k - 0.5) - 0.5) / fwidth(k), 1.0);
        float a = line * 0.42 * (1.0 - smoothstep(12.0, 44.0, vDepth));
        gl_FragColor = vec4(mix(low, high, smoothstep(0.5, 6.0, vH)) * a, a);
      }`,
  }));
  scene.add(contours);

  // ---------- light: warm sunrise from the right, cool violet sky fill ----------
  const sun = new THREE.DirectionalLight(0xffa065, 3.6); sun.position.set(14, 5, -2); scene.add(sun);
  scene.add(new THREE.HemisphereLight(0x6f6cff, 0x0a0d2a, 1.5));
  const fill = new THREE.DirectionalLight(0x7aa2ff, 0.45); fill.position.set(-10, 8, 12); scene.add(fill);

  // ---------- stars that twinkle ----------
  const N = 1400, sp = new Float32Array(N * 3), ph = new Float32Array(N);
  for (let i = 0; i < N; i++) {
    const th = Math.random() * Math.PI * 2, el = 0.12 + Math.random() * 1.3, r = 100;
    sp[i * 3] = r * Math.cos(el) * Math.cos(th); sp[i * 3 + 1] = r * Math.sin(el); sp[i * 3 + 2] = r * Math.cos(el) * Math.sin(th);
    ph[i] = Math.random();
  }
  const sg = new THREE.BufferGeometry();
  sg.setAttribute("position", new THREE.BufferAttribute(sp, 3));
  sg.setAttribute("phase", new THREE.BufferAttribute(ph, 1));
  const starMat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    uniforms: { time: { value: 0 }, pr: { value: renderer.getPixelRatio() } },
    vertexShader: `attribute float phase; uniform float time; uniform float pr; varying float vA;
      void main(){ gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        vA = (0.45 + 0.55 * sin(time * (0.8 + phase) + phase * 6.283)) * smoothstep(10.0, 40.0, position.y);
        gl_PointSize = (1.0 + phase * phase * 2.6) * pr; }`,
    fragmentShader: `varying float vA;
      void main(){ float d = length(gl_PointCoord - 0.5); gl_FragColor = vec4(vec3(0.9, 0.93, 1.0) * vA * smoothstep(0.5, 0.0, d), 1.0); }`,
  });
  scene.add(new THREE.Points(sg, starMat));

  // ---------- drifting snow close to the camera, for depth ----------
  const dot = document.createElement("canvas"); dot.width = dot.height = 32;
  const g = dot.getContext("2d"), grd = g.createRadialGradient(16, 16, 0, 16, 16, 16);
  grd.addColorStop(0, "rgba(255,255,255,1)"); grd.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grd; g.fillRect(0, 0, 32, 32);
  const M = 420, fp = new Float32Array(M * 3);
  for (let i = 0; i < M; i++) { fp[i * 3] = (Math.random() - 0.5) * 30; fp[i * 3 + 1] = Math.random() * 10; fp[i * 3 + 2] = -12 + Math.random() * 26; }
  const flakeGeo = new THREE.BufferGeometry(); flakeGeo.setAttribute("position", new THREE.BufferAttribute(fp, 3));
  const flakes = new THREE.Points(flakeGeo, new THREE.PointsMaterial({
    size: 0.09, map: new THREE.CanvasTexture(dot), transparent: true, opacity: 0.55, depthWrite: false, blending: THREE.AdditiveBlending, color: 0xdfe6ff,
  }));
  scene.add(flakes);

  // ---------- the trail: ghost route + bright saffron path that grows ----------
  const ctrl = [[-7, 8], [-4.6, 5], [-2.2, 3.2], [-2.8, 0], [-0.4, -2.6], [-1, -5.4], [0.6, -7.8], [PEAK.x, PEAK.z]]
    .map(([x, z]) => new THREE.Vector3(x, height(x, z), z));
  const rough = new THREE.CatmullRomCurve3(ctrl).getSpacedPoints(260)
    .map(v => new THREE.Vector3(v.x, height(v.x, v.z) + 0.1, v.z));
  const path = new THREE.CatmullRomCurve3(rough);
  const SEG = 420, RAD = 8, PER = RAD * 6;

  const ghost = new THREE.Mesh(new THREE.TubeGeometry(path, SEG, 0.035, RAD), new THREE.MeshBasicMaterial({ color: 0x9fb4ff, transparent: true, opacity: 0.22, depthWrite: false }));
  const core = new THREE.Mesh(new THREE.TubeGeometry(path, SEG, 0.055, RAD), new THREE.MeshBasicMaterial({ color: new THREE.Color(2.4, 1.35, 0.45) }));
  const halo = new THREE.Mesh(new THREE.TubeGeometry(path, SEG, 0.17, RAD), new THREE.MeshBasicMaterial({ color: 0xff7a3d, transparent: true, opacity: 0.32, blending: THREE.AdditiveBlending, depthWrite: false }));
  scene.add(ghost, core, halo);

  const STOPS = [0, 0.27, 0.52, 0.76, 1];
  const wpGeo = new THREE.SphereGeometry(0.13, 20, 14);
  const waypoints = STOPS.map(t => {
    const m = new THREE.Mesh(wpGeo, new THREE.MeshBasicMaterial({ color: 0x5560a8 }));
    m.position.copy(path.getPointAt(t)).y += 0.08;
    scene.add(m); return m;
  });

  // summit beacon: a pillar of light, a pulsing ring and a warm point light
  const top = path.getPointAt(1);
  const pillar = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 7, 12, 1, true),
    new THREE.MeshBasicMaterial({ color: new THREE.Color(2.2, 1.2, 0.4), transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false }));
  pillar.position.set(top.x, top.y + 3.5, top.z);
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.25, 0.32, 48),
    new THREE.MeshBasicMaterial({ color: 0xffb547, transparent: true, opacity: 0, side: THREE.DoubleSide, blending: THREE.AdditiveBlending, depthWrite: false }));
  ring.rotation.x = -Math.PI / 2; ring.position.set(top.x, top.y + 0.12, top.z);
  const beacon = new THREE.PointLight(0xffa050, 0, 9, 1.6); beacon.position.set(top.x, top.y + 0.8, top.z);
  scene.add(pillar, ring, beacon);

  // ---------- post: bloom makes the trail, stars and sun glow ----------
  const composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(scene, camera));
  const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.6, 0.55, 0.82);
  composer.addPass(bloom);
  composer.addPass(new OutputPass());

  // ---------- state + public API ----------
  let progress = 0, target = 0, summited = false, summitAt = 0;
  const setProgress = v => {
    const n = Math.round(v * SEG) * PER;
    core.geometry.setDrawRange(0, n); halo.geometry.setDrawRange(0, n);
    STOPS.forEach((t, i) => {
      const on = v >= t - 0.001 && v > 0;
      waypoints[i].material.color.set(on ? 0xffc46b : 0x5560a8);
      if (on) waypoints[i].material.color.multiplyScalar(1.8);
    });
  };
  setProgress(0);
  window.trail = {
    step(n = 1) { target = Math.min(summited ? 1 : 0.9, target + 0.19 * Math.max(1, n)); kick(); },
    summit() { target = 1; if (!summited) { summited = true; summitAt = clock.getElapsedTime(); } kick(); },
    reset() { target = progress = 0; summited = false; setProgress(0); pillar.material.opacity = ring.material.opacity = beacon.intensity = 0; kick(); },
  };

  // ---------- camera: a slow fly-in, then gentle parallax with the pointer ----------
  const camFrom = new THREE.Vector3(-7, 11, 32), camTo = new THREE.Vector3(0, 5.2, 17.5);
  const lookFrom = new THREE.Vector3(0, 2, -10), lookTo = new THREE.Vector3(0.4, 3.1, -6);
  const look = new THREE.Vector3(), mouse = { x: 0, y: 0, sx: 0, sy: 0 };
  addEventListener("pointermove", e => { mouse.x = e.clientX / innerWidth - 0.5; mouse.y = e.clientY / innerHeight - 0.5; }, { passive: true });
  const ease = t => 1 - Math.pow(1 - t, 3);

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false); composer.setSize(w, h); bloom.setSize(w, h);
    camera.aspect = w / h; camera.fov = camera.aspect < 0.9 ? 62 : camera.aspect < 1.3 ? 50 : 42;
    camera.updateProjectionMatrix();
    if (!running) frame();
  }

  const clock = new THREE.Clock();
  let running = false, visible = true;
  function frame() {
    const t = clock.getElapsedTime();
    const intro = reduce ? 1 : ease(Math.min(1, t / 3.2));
    mouse.sx += (mouse.x - mouse.sx) * 0.04; mouse.sy += (mouse.y - mouse.sy) * 0.04;
    camera.position.lerpVectors(camFrom, camTo, intro);
    camera.position.x += mouse.sx * 1.6 + (reduce ? 0 : Math.sin(t * 0.12) * 0.35);
    camera.position.y += -mouse.sy * 0.8;
    look.lerpVectors(lookFrom, lookTo, intro);
    camera.lookAt(look);

    if (Math.abs(target - progress) > 0.0005) { progress += reduce ? target - progress : (target - progress) * 0.035; setProgress(progress); }
    starMat.uniforms.time.value = t;
    if (!reduce) {
      for (let i = 0; i < M; i++) {
        let y = fp[i * 3 + 1] - 0.006 - (i % 7) * 0.0006;
        fp[i * 3] += Math.sin(t * 0.6 + i) * 0.003;
        if (y < -1) y = 10;
        fp[i * 3 + 1] = y;
      }
      flakeGeo.attributes.position.needsUpdate = true;
    }
    if (summited) {
      const s = t - summitAt;
      pillar.material.opacity = Math.min(0.85, s * 0.8);
      beacon.intensity = Math.min(14, s * 12) * (0.85 + 0.15 * Math.sin(t * 3));
      const r = reduce ? 0.6 : (s * 0.7) % 1;
      ring.scale.setScalar(1 + r * 7); ring.material.opacity = (1 - r) * 0.9;
    }
    composer.render();
  }
  function loop() { if (!running) return; frame(); requestAnimationFrame(loop); }
  function kick() { if (reduce) frame(); else if (visible && !running && !document.hidden) { running = true; loop(); } }

  new ResizeObserver(resize).observe(canvas);
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (!visible) running = false; else kick(); }).observe(host);
  document.addEventListener("visibilitychange", () => { if (document.hidden) running = false; else kick(); });
  resize();
  kick();
}

init();
