// The hero's 3D mountain: a topographic terrain drawn with contour lines, and a saffron trail
// that climbs one waypoint each time the agent finishes a step (search, quote, booking).
import * as THREE from "three";

const canvas = document.getElementById("terrain");
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;

function hash(x, y) {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return s - Math.floor(s);
}
function noise(x, y) {
  const xi = Math.floor(x), yi = Math.floor(y), xf = x - xi, yf = y - yi;
  const u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf);
  const a = hash(xi, yi), b = hash(xi + 1, yi), c = hash(xi, yi + 1), d = hash(xi + 1, yi + 1);
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}
const PEAK = { x: 18, z: -22 };
function height(x, z) {
  let h = 0, amp = 9, f = 0.035;
  for (let o = 0; o < 5; o++) { h += noise(x * f + 11, z * f + 7) * amp; amp *= 0.5; f *= 2.05; }
  const d2 = (x - PEAK.x) ** 2 + (z - PEAK.z) ** 2;
  return h + 34 * Math.exp(-d2 / 900) + 10 * Math.exp(-((x + 30) ** 2 + (z + 40) ** 2) / 700) - 6;
}

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
} catch (e) {
  canvas.classList.add("no-webgl");   // CSS gradient stays as the backdrop
}

if (renderer) {
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(0x0e1a2b, 70, 190);
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 400);
  const base = new THREE.Vector3(-8, 30, 78);
  camera.position.copy(base);

  // terrain with contour lines drawn in the shader (every 2.4 height units)
  const geo = new THREE.PlaneGeometry(220, 200, 180, 160);
  geo.rotateX(-Math.PI / 2);
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) pos.setY(i, height(pos.getX(i), pos.getZ(i)));
  geo.computeVertexNormals();
  const uniforms = { uReveal: { value: still ? 1 : 0 }, uTime: { value: 0 } };
  const mat = new THREE.ShaderMaterial({
    uniforms, transparent: true, fog: false,
    vertexShader: `varying float vH; varying float vDist;
      void main(){ vH = position.y; vec4 mv = modelViewMatrix * vec4(position,1.0); vDist = -mv.z;
      gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `varying float vH; varying float vDist; uniform float uReveal;
      void main(){
        float h = vH / 2.4; float f = abs(fract(h - 0.5) - 0.5) / fwidth(h);
        float line = 1.0 - min(f, 1.0);
        float major = mod(floor(h + 0.5), 5.0) < 0.5 ? 1.0 : 0.0;
        vec3 low = vec3(0.09, 0.16, 0.24), high = vec3(0.17, 0.28, 0.39);
        vec3 col = mix(low, high, clamp(vH / 40.0, 0.0, 1.0));
        vec3 lineCol = mix(vec3(0.24, 0.38, 0.52), vec3(0.92, 0.94, 0.95), clamp((vH - 14.0) / 26.0, 0.0, 1.0));
        float shown = smoothstep(uReveal * 46.0 - 6.0, uReveal * 46.0 - 9.0, vH);
        col = mix(col, lineCol, line * (0.55 + 0.45 * major) * shown);
        float fade = 1.0 - smoothstep(80.0, 185.0, vDist);
        gl_FragColor = vec4(col, fade);
      }`,
  });
  mat.extensions = { derivatives: true };
  scene.add(new THREE.Mesh(geo, mat));

  // the trail: base camp (front left) to summit
  const route = [[-40, 40], [-26, 26], [-12, 20], [-4, 6], [6, -4], [10, -14], [18, -22]];
  const curve = new THREE.CatmullRomCurve3(route.map(([x, z]) => new THREE.Vector3(x, height(x, z) + 0.8, z)));
  const tubularSegments = 240, radial = 8;
  const tube = new THREE.TubeGeometry(curve, tubularSegments, 0.45, radial, false);
  const trail = new THREE.Mesh(tube, new THREE.MeshBasicMaterial({ color: 0xf3a33b }));
  scene.add(trail);
  const perSegment = radial * 6;
  const setTrail = p => tube.setDrawRange(0, Math.max(1, Math.floor(tubularSegments * p)) * perSegment);

  const marks = [0, 0.34, 0.67, 1].map(t => {
    const m = new THREE.Mesh(new THREE.SphereGeometry(1.3, 20, 16), new THREE.MeshBasicMaterial({ color: 0x2c4763 }));
    m.position.copy(curve.getPointAt(t)).add(new THREE.Vector3(0, 1, 0));
    m.userData.t = t; scene.add(m); return m;
  });
  const flag = new THREE.Mesh(new THREE.ConeGeometry(1.4, 4, 3), new THREE.MeshBasicMaterial({ color: 0xe0583f }));
  flag.position.copy(curve.getPointAt(1)).add(new THREE.Vector3(0, 4, 0));
  flag.visible = false; scene.add(flag);

  let progress = 0.03, target = 0.03;
  const paint = () => {
    setTrail(progress);
    marks.forEach(m => {
      const on = progress >= m.userData.t - 0.01;
      m.material.color.set(on ? 0xf3a33b : 0x2c4763);
      m.scale.setScalar(on ? 1.25 : 1);
    });
    flag.visible = progress >= 0.99;
  };
  paint();

  // called by app.js: each finished agent step climbs to the next waypoint
  window.trail = {
    step(n = 1) { target = Math.min(1, Math.max(target, 0.03) + 0.32 * n); if (still) { progress = target; paint(); render(); } },
    summit() { target = 1; if (still) { progress = 1; paint(); render(); } },
    reset() { target = progress = 0.03; paint(); render(); },
  };

  const mouse = { x: 0, y: 0 };
  addEventListener("pointermove", e => { mouse.x = e.clientX / innerWidth - 0.5; mouse.y = e.clientY / innerHeight - 0.5; });

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
    camera.lookAt(6, 6, -14);
  }
  function render() { renderer.render(scene, camera); }
  addEventListener("resize", () => { resize(); render(); });
  resize();

  let visible = true;
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; }).observe(canvas);
  const start = performance.now();
  function loop(now) {
    requestAnimationFrame(loop);
    if (!visible) return;
    const t = (now - start) / 1000;
    uniforms.uReveal.value = Math.min(1, t / 1.8);                    // load: contours rise from the valley
    camera.position.x += (base.x + mouse.x * 10 - camera.position.x) * 0.04;
    camera.position.y += (base.y - mouse.y * 5 - camera.position.y) * 0.04;
    camera.lookAt(6, 6, -14);
    if (Math.abs(target - progress) > 0.001) { progress += (target - progress) * 0.05; paint(); }
    flag.rotation.y = t;
    render();
  }
  if (still) render(); else requestAnimationFrame(loop);
}
