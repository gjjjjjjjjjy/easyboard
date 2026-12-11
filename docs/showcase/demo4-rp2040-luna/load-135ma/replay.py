from pathlib import Path
import json
from easyboard.design.spec import DesignSpec
from easyboard.sim import simulate
base = Path(__file__).resolve().parent
result = simulate(DesignSpec.load(base / "input/spec.json"),
                  json.loads((base / "input/parts.json").read_text()),
                  base / "results",
                  symbols=json.loads((base / "input/symbols.json").read_text()))
(base / "results/sim.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
print(f"ok={result['ok']} checks={sum(x['ok'] for x in result['checks'])}/{len(result['checks'])}")
