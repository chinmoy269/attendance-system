// Loopback only. Queue connections here rather than creating a database
// connection or a Python thread for each student waiting to check in.
'use strict';
const http = require('node:http');
const {spawn} = require('node:child_process');
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const readline = require('node:readline');
const root = path.resolve(__dirname, '..', '..');
const python = process.env.CAMPUS_PYTHON || path.join(root, '.venv', 'Scripts', 'python.exe');
const port = Number(process.argv[2] || 8010);
const size = Number(process.env.CAMPUS_WORKERS || Math.min(5, Math.max(1, os.availableParallelism() - 2)));
if (!(Number.isInteger(size) && size >= 1 && size <= 8)) throw Error('Choose 1 to 8 workers');
const workers = [];
// Only public assets. Never cache HTML, sessions, attendance results or QR codes.
const assets = new Map();
const mime = {'.css':'text/css', '.js':'text/javascript', '.svg':'image/svg+xml'};
const files = path.join(root, 'frontend', 'static');
for (const name of fs.readdirSync(files)) {
  const type = mime[path.extname(name)];
  if (type) assets.set('/static/' + name, {type, body:fs.readFileSync(path.join(files, name))});
}
let stopping = false;
function shutdown(code) {
  stopping = true;
  for (const w of workers) w.child.stdin.end();
  process.exitCode = code;
  server.close();
  server.closeAllConnections();
}
function startWorker() {
  const child = spawn(python, ['-m', 'config.worker', 'local', '0'], {
    cwd: root, env: {...process.env, PYTHONPATH:[path.join(root, 'backend'), process.env.PYTHONPATH].filter(Boolean).join(path.delimiter)}, stdio: ['pipe', 'pipe', 'inherit'], windowsHide: true,
  });
  const worker = {child, agent: new http.Agent({keepAlive:true, maxSockets:8}),
    interactive: new http.Agent({keepAlive:true, maxSockets:2}), active:0};
  workers.push(worker);
  readline.createInterface({input:child.stdout}).once('line', line => {
    worker.port = Number(line);
    if (!Number.isInteger(worker.port) || !worker.port) return shutdown(1);
    if (workers.every(w => w.port) && !server.listening) {
      server.listen(port, '127.0.0.1', 8192, () => console.log('Ready on http://127.0.0.1:' + port));
    }
  });
  child.once('exit', () => {
    worker.agent.destroy();
    worker.interactive.destroy();
    workers.splice(workers.indexOf(worker), 1);
    if (!stopping) {
      if (!worker.port) shutdown(1);
      else startWorker();
    }
  });
}
let outstanding = 0;
const server = http.createServer((req, res) => {
  const url = req.url.split('?', 1)[0];
  const asset = assets.get(url);
  if (asset && (req.method === 'GET' || req.method === 'HEAD')) {
    res.writeHead(200, {'Content-Type':asset.type, 'Content-Length':asset.body.length,
      'Cache-Control':'public, max-age=60', 'X-Content-Type-Options':'nosniff'});
    return res.end(asset.body);
  }
  const w = workers.filter(item => item.port).sort((a,b) => a.active-b.active)[0];
  if (!w || outstanding >= 8192) {
    req.resume();
    res.writeHead(503, {'Retry-After':'3'}).end('Busy. Please retry.');
    return;
  }
  outstanding++;
  w.active++;
  const headers = {...req.headers, connection:'keep-alive'};
  delete headers['proxy-connection'];
  delete headers['keep-alive'];
  // Keep staff controls and live updates responsive during a scan burst.
  const interactive = /^\/attendance\/\d+\/(status|pause|close)\/$/.test(url);
  const upstream = http.request({host:'127.0.0.1', port:w.port, method:req.method,
    path:req.url, headers, agent:interactive ? w.interactive : w.agent}, response => {
    const forwarded = {...response.headers};
    delete forwarded.connection;
    delete forwarded['keep-alive'];
    res.writeHead(response.statusCode, forwarded);
    response.on('error', () => res.destroy());
    response.pipe(res);
  });
  upstream.on('error', () => {
    if (!res.headersSent) res.writeHead(502);
    res.end();
  });
  res.on('close', () => {
    outstanding--;
    w.active--;
    if (!res.writableFinished) upstream.destroy();
  });
  req.pipe(upstream);
});
server.keepAliveTimeout = 15000;
process.on('SIGINT', () => shutdown(0));
process.on('SIGTERM', () => shutdown(0));
if (process.env.CAMPUS_TEST_PIPE === '1') {
  process.stdin.on('end', () => shutdown(0));
  process.stdin.resume();
}
for (let i=0; i<size; i++) startWorker();
