// HUNT ONLY (branch hunt/node-gate-timeout, never merged).
// Loaded with `node -r hunt_preload.js` when HUNT_MARKS (a file path) is set.
// Every line is written with fs.writeSync, so it is on disk even if the
// process is killed a moment later.
'use strict';
const fs = require('fs');
const path = process.env.HUNT_MARKS;
if (path) {
  const t0 = Date.now();
  const fd = fs.openSync(path, 'a');
  const write = (label) => {
    try {
      fs.writeSync(fd, (Date.now() - t0) + ' ' + new Date().toISOString() + ' ' + label + '\n');
    } catch (e) { /* never let the marker break the gate */ }
  };
  globalThis.__huntMark = write;
  write('preload_start pid=' + process.pid + ' node=' + process.version);

  const mb = () => Math.round(process.memoryUsage().rss / 1048576);

  setInterval(() => write('alive rss=' + mb() + 'MB'), 10000).unref();

  setTimeout(() => {
    write('t=100s active resources: ' + JSON.stringify(process.getActiveResourcesInfo()));
    const describe = (kind, list) => {
      for (const h of list) {
        let line = kind + ' ' + ((h && h.constructor && h.constructor.name) || typeof h);
        try {
          if (h && h._idleTimeout !== undefined) {
            line += ' _idleTimeout=' + h._idleTimeout + ' _repeat=' + h._repeat;
            line += ' _onTimeout=' + String(h._onTimeout).slice(0, 300).replace(/\s+/g, ' ');
          }
        } catch (e) { line += ' (describe failed: ' + e.message + ')'; }
        write('  ' + line);
      }
    };
    try { describe('handle', process._getActiveHandles()); } catch (e) { write('  _getActiveHandles failed: ' + e.message); }
    try { describe('request', process._getActiveRequests()); } catch (e) { write('  _getActiveRequests failed: ' + e.message); }
  }, 100000).unref();

  // A worker with its own event loop: it still runs when the main thread is
  // stuck in a synchronous loop, and asks the inspector where the main
  // thread is.
  try {
    const { Worker } = require('worker_threads');
    const code = `
      const { workerData } = require('worker_threads');
      const fs = require('fs');
      const inspector = require('inspector');
      const fd = fs.openSync(workerData.path, 'a');
      const t0 = workerData.t0;
      const w = (label) => {
        try { fs.writeSync(fd, (Date.now() - t0) + ' ' + new Date().toISOString() + ' worker: ' + label + '\\n'); } catch (e) {}
      };
      setTimeout(() => {
        w('t=105s asking the main thread where it is');
        let session;
        try {
          session = new inspector.Session();
          session.connectToMainThread();
        } catch (e) { w('connectToMainThread failed: ' + e.message); return; }
        let paused = false;
        session.on('Debugger.paused', (m) => {
          paused = true;
          w('main thread paused, reason=' + m.params.reason);
          for (const f of m.params.callFrames) {
            w('  frame ' + (f.functionName || '(anonymous)') + ' ' + f.url + ':' + (f.location.lineNumber + 1) + ':' + (f.location.columnNumber + 1));
          }
          session.post('Debugger.resume', () => w('resumed'));
        });
        session.post('Debugger.enable', (err) => {
          if (err) { w('Debugger.enable failed: ' + err.message); return; }
          session.post('Debugger.pause', (err2) => {
            if (err2) w('Debugger.pause failed: ' + err2.message);
          });
          setTimeout(() => {
            if (!paused) w('no pause within 3s: the main thread is not running JS (idle loop, or blocked in native code)');
          }, 3000);
        });
      }, 105000);
    `;
    const worker = new Worker(code, { eval: true, workerData: { path, t0 } });
    worker.on('error', (e) => write('worker error: ' + (e && e.message)));
    worker.unref();
  } catch (e) {
    write('worker not started: ' + e.message);
  }

  process.on('exit', (code) => write('exit code=' + code));
}
