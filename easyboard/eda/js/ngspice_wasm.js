// Node 本地调用官方扩展附带的 Emscripten 模块。模型由 EasyBoard 从 stdin 提供。
const fs = require('node:fs');
const path = require('node:path');

async function solve(dir) {
  const createModule = require(path.join(dir, 'ngspice.js'));
  const mod = await createModule({
    wasmBinary: fs.readFileSync(path.join(dir, 'ngspice.wasm')),
    noInitialRun: true, print: console.error, printErr: console.error,
  });
  const engine = new mod.NgSpiceWasm();
  try {
    engine.loadNetlist(fs.readFileSync(0, 'utf8'), '');
    const code = engine.run();
    if (code !== 0) throw new Error('NgSpiceWasm.run() = ' + code);
    process.stdout.write(engine.getRawResultJson());
  } finally {
    engine.reset();
  }
}

solve(process.argv[2]).catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
