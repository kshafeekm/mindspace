// A slow field of drifting dust behind the start page, like Mindspace's workspace.
const c = document.getElementById("field"), g = c.getContext("2d");
let W, H, dots;
function size() {
  const d = devicePixelRatio || 1;
  W = c.width = innerWidth * d; H = c.height = innerHeight * d;
  dots = Array.from({ length: Math.round(innerWidth * innerHeight / 2600) }, () =>
    ({ x: Math.random() * W, y: Math.random() * H, z: Math.random(), p: Math.random() * 6.28 }));
}
function frame(t) {
  g.clearRect(0, 0, W, H);
  for (const s of dots) {
    s.x -= (0.05 + s.z * 0.25); s.y -= (0.03 + s.z * 0.15);
    if (s.x < 0) s.x += W; if (s.y < 0) s.y += H;
    const a = (0.12 + 0.5 * s.z * s.z) * (0.55 + 0.45 * Math.sin(t / 900 + s.p));
    g.fillStyle = `rgba(${150 + 60 * s.z | 0}, ${150 + 40 * s.z | 0}, 255, ${a})`;
    const r = (0.6 + 1.6 * s.z * s.z) * (devicePixelRatio || 1);
    g.beginPath(); g.arc(s.x, s.y, r, 0, 6.283); g.fill();
  }
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) requestAnimationFrame(frame);
}
addEventListener("resize", size);
size(); requestAnimationFrame(frame);
