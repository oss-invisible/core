"""The CPU of this runner and the hashes of canvas drawings, one seed, on the engine INVPW_BINARY_PATH names."""
import json
import os
import platform
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from invisible_playwright import InvisiblePlaywright

DRAW = r"""async () => {
  const hex = async b => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', b))).slice(0, 8)
    .map(x => x.toString(16).padStart(2, '0')).join('');
  const scenes = {
    text(g) { g.font = '18px Arial'; g.fillStyle = '#069'; g.fillText('Cwm fjordbank glyphs vext quiz 0123', 2.3, 40.7);
      g.font = 'italic 23px Georgia'; g.strokeText('mmmmmlli WA', 10.5, 90.25); },
    gradients(g) { let l = g.createLinearGradient(0, 0, 300, 200); l.addColorStop(0, '#f00'); l.addColorStop(.37, '#0f8');
      l.addColorStop(1, '#00f'); g.fillStyle = l; g.fillRect(0, 0, 300, 100);
      let r = g.createRadialGradient(150, 150, 3, 140, 160, 90); r.addColorStop(0, '#fff'); r.addColorStop(1, '#630');
      g.fillStyle = r; g.fillRect(0, 100, 300, 100);
      if (g.createConicGradient) { let c = g.createConicGradient(.7, 80, 80); c.addColorStop(0, '#000');
        c.addColorStop(1, '#fc0'); g.globalAlpha = .6; g.fillStyle = c; g.fillRect(0, 0, 160, 160); } },
    paths(g) { for (let i = 1; i < 30; i++) { g.beginPath(); g.arc(150.3, 100.7, i * 3.3, .1 * i, .1 * i + 4);
      g.bezierCurveTo(10, 190 - i, 290 - i, 7, i * 9.7, i * 6.1); g.lineWidth = i / 7; g.strokeStyle = 'hsl(' + i * 12 + ',70%,45%)';
      g.stroke(); } },
    blur(g) { g.shadowBlur = 11.5; g.shadowColor = '#408'; g.fillStyle = '#fa3'; g.fillRect(40.5, 30.5, 90, 70);
      g.filter = 'blur(3.3px)'; g.beginPath(); g.ellipse(200, 120, 60, 33, .5, 0, 7); g.fill(); },
    scaled(g) { const s = document.createElement('canvas'); s.width = s.height = 37; const q = s.getContext('2d');
      for (let i = 0; i < 37; i++) { q.fillStyle = 'rgb(' + i * 7 + ',' + i * 3 + ',' + (255 - i * 5) + ')'; q.fillRect(i, (i * 11) % 37, 3, 9); }
      g.imageSmoothingQuality = 'high'; g.drawImage(s, 3.5, 3.5, 173.3, 141.9); g.translate(200, 90); g.rotate(.43);
      g.drawImage(s, -40, -40, 81.7, 83.1); },
    composite(g) { ['source-over', 'multiply', 'screen', 'overlay', 'difference', 'soft-light', 'hue', 'xor'].forEach((m, i) => {
      g.globalCompositeOperation = m; g.fillStyle = 'rgba(' + (40 + i * 25) + ',120,' + (220 - i * 20) + ',.63)';
      g.beginPath(); g.arc(40 + i * 31.3, 100.4, 47.7, 0, 7); g.fill(); }); },
  };
  const out = {};
  for (const [name, draw] of Object.entries(scenes))
    for (const soft of [false, true]) {
      const c = document.createElement('canvas'); c.width = 300; c.height = 200;
      const g = c.getContext('2d', {willReadFrequently: soft}); draw(g);
      out[name + (soft ? '/wrf' : '')] = [await hex(g.getImageData(0, 0, 300, 200).data),
        await hex(new TextEncoder().encode(c.toDataURL()))];
    }
  return out;
}"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = b"<!doctype html><title>c</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def cpu():
    if os.name == "nt":
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return "%s | %s" % (winreg.QueryValueEx(key, "ProcessorNameString")[0].strip(), platform.processor())
    info = open("/proc/cpuinfo").read().split("\n\n")[0]
    fields = dict((k.strip(), v.strip()) for k, v in (line.split(":", 1) for line in info.splitlines() if ":" in line))
    simd = sorted(f for f in fields["flags"].split() if f.startswith(("avx", "fma", "f16c")))
    return "%s | %s | %s" % (fields["model name"], fields["vendor_id"], " ".join(simd))


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
print("CPU", cpu())
with InvisiblePlaywright(seed=42, headless=True, binary_path=os.environ["INVPW_BINARY_PATH"]) as browser:
    page = browser.new_context().new_page()
    page.goto("http://127.0.0.1:%d/" % server.server_address[1])
    print("HASHES", json.dumps(page.evaluate(DRAW), sort_keys=True))
server.shutdown()
