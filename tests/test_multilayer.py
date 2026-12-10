"""多层板：八层的层分配与校验；六层、八层内层铜薄，电流大的网络只走外层。不需要 EDA 客户端。"""
import copy
import json
import unittest
from pathlib import Path

from easyboard import fab
from easyboard.design.netclass import ipc2221_width
from easyboard.design.power import width_capacity_ma
from easyboard.design.route_plan import load_footprints, plan_offline, plan_routing, render_routing_md
from easyboard.design.spec import DesignSpec, SpecError
from easyboard.design.stackup import routing_stack

ROOT = Path(__file__).resolve().parents[1]


def example(name: str, layers: int) -> tuple[dict, dict, str]:
    data = json.loads((ROOT / f"examples/{name}/spec.json").read_text(encoding="utf-8"))
    data["board"]["layers"] = layers
    fps, direction = load_footprints(ROOT / f"tests/fixtures/{name}.footprints.json")
    return data, fps, direction


class EightLayerTest(unittest.TestCase):
    def test_every_signal_layer_sits_next_to_a_ground_plane(self):
        s = routing_stack(8)
        self.assertEqual(s["copper"], [1, 15, 16, 17, 18, 19, 20, 2])
        self.assertEqual(s["groundPlanes"], [15, 17, 18, 20])
        self.assertEqual(s["signal"], [1, 16, 19, 2])
        self.assertEqual((s["outerSignal"], s["innerSignal"]), ([1, 2], [16, 19]))
        self.assertIsNone(s["fabReference"])
        order = s["copper"]
        for layer in s["signal"]:
            i = order.index(layer)
            self.assertTrue({order[j] for j in (i - 1, i + 1) if 0 <= j < len(order)} & set(s["groundPlanes"]), layer)

    def test_inner_copper_follows_fab_data(self):
        self.assertIsNone(routing_stack(2)["innerCopperOz"])
        for layers in (4, 6, 8):
            self.assertAlmostEqual(routing_stack(layers)["innerCopperOz"], 0.0152 / 0.035, places=3)
        self.assertEqual(routing_stack(4)["innerSignal"], [])
        self.assertEqual(routing_stack(6)["innerSignal"], [16, 17])

    def test_spec_accepts_eight_layers_but_no_unpublished_stackup_or_pairs(self):
        data, _, _ = example("stm32-min", 8)
        self.assertEqual(DesignSpec.from_dict(data).copper_layers, 8)
        with self.assertRaisesRegex(SpecError, "没有收录"):
            DesignSpec.from_dict({**data, "board": {**data["board"], "stackup": "JLC06161H-3313"}})
        pairs = copy.deepcopy(data)
        pairs["pcb"] = {"routing": {"differentialPairs": [{"name": "USB", "positive": "3V3", "negative": "GND"}]}}
        with self.assertRaisesRegex(SpecError, "八层"):
            DesignSpec.from_dict(pairs)

    def test_eight_layer_plan_and_fab_profile(self):
        data, fps, direction = example("stm32-min", 8)
        plan = plan_offline(DesignSpec.from_dict(data), fps, direction)
        self.assertEqual([q["layer"] for q in plan["pours"]["pours"] if q["role"] == "内层整板参考地"], [15, 17, 18, 20])
        self.assertEqual([l["id"] for l in plan["routing"]["engine"]["config"]["layers"]], [1, 16, 19, 2])
        p = fab.profile(8)
        self.assertEqual((p["layers"], p["stackups"], p["drc"]), (8, {}, fab.profile(6)["drc"]))
        self.assertTrue(any("没有收录" in line or "未公开" in line for line in fab.summary(8)))


class InnerLayerWidthTest(unittest.TestCase):
    def test_inner_capacity_uses_inner_coefficient_and_thin_copper(self):
        for cur in (300, 1000, 2000):
            inner = ipc2221_width(cur, copper_oz=0.434, external=False) * 1.5
            self.assertAlmostEqual(width_capacity_ma(inner, copper_oz=0.434, external=False), cur, delta=cur * 0.01)
            self.assertGreater(inner, ipc2221_width(cur) * 1.5 * 4)
        for width in (8, 15, 20, 40):
            self.assertLess(width_capacity_ma(width, copper_oz=0.434, external=False), width_capacity_ma(width), width)

    def test_power_nets_stay_outside_when_inner_copper_cannot_carry_them(self):
        # stm32-ldo：5V 500 mA（20 mil）、3V3 300 mA（15 mil）放在内层都超出承载；信号线照常用内层
        for layers, inner in ((6, [16, 17]), (8, [16, 19])):
            with self.subTest(layers=layers):
                data, fps, direction = example("stm32-ldo", layers)
                spec = DesignSpec.from_dict(data)
                plan = plan_offline(spec, fps, direction)
                classes = {c["name"]: c["layers"] for c in plan["routing"]["engine"]["config"]["classes"]}
                self.assertEqual(classes, {"W20-outer": [1, 2], "W15-outer": [1, 2], "W8": [1, *inner, 2]})
                rp = plan_routing(spec, plan["pads"], tuple(plan["placement"]["boardMil"]), "chamfer45", 8.0)
                self.assertEqual(sorted(n for n, p in rp["netProps"].items() if p.get("outerOnly")), ["3V3", "5V"])
                self.assertIn("只走外层", render_routing_md(rp))

    def test_small_currents_and_four_layer_boards_keep_all_signal_layers(self):
        data, fps, direction = example("stm32-min", 6)   # 3V3 100 mA，15 mil 在内层也能承载
        config = plan_offline(DesignSpec.from_dict(data), fps, direction)["routing"]["engine"]["config"]
        self.assertTrue(all(c["layers"] == [1, 16, 17, 2] for c in config["classes"]))
        data, fps, direction = example("stm32-ldo", 4)   # 四层内层都是整板地
        config = plan_offline(DesignSpec.from_dict(data), fps, direction)["routing"]["engine"]["config"]
        self.assertTrue(all(c["layers"] == [1, 2] and "outerOnly" not in c for c in config["classes"]))

    def test_top_only_signals_keep_their_layer_with_same_width_peers(self):
        from easyboard.design.netclass import width_classes
        from easyboard.design.routing import engine_params

        props = {"A": {"kind": "signal", "widthMil": 8, "topOnly": True},
                 "B": {"kind": "signal", "widthMil": 8}}
        classes = width_classes(props, set())
        for layers in (2, 4, 6):
            stack = routing_stack(layers)
            config = engine_params("chamfer45", [], classes, stack)["config"]
            by_net = {n: c.get("layers", stack["signal"]) for c in config["classes"] for n in c["nets"]}
            self.assertEqual(by_net, {"A": [1], "B": stack["signal"]})
        with self.assertRaisesRegex(ValueError, "顶层"):
            engine_params("free45", [], classes)
        self.assertEqual(engine_params("free45", ["A"], classes)["ignoreNets"], ["A"])

    def test_regular_engine_cannot_restrict_layers(self):
        data, fps, direction = example("stm32-ldo", 6)
        with self.assertRaisesRegex(ValueError, "chamfer45 或 orthogonal"):
            plan_offline(DesignSpec.from_dict(data), fps, direction, "free45")
        data, fps, direction = example("stm32-ldo", 2)
        self.assertEqual(plan_offline(DesignSpec.from_dict(data), fps, direction, "free45")["routing"]["engine"]["kind"], "regular")


if __name__ == "__main__":
    unittest.main()
