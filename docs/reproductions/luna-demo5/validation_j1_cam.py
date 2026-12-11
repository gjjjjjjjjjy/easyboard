import json, sys
from pathlib import Path
from zipfile import ZipFile
from easyboard.skills.easyboard.scripts.return_path import read_artwork, components, copper_witness
from shapely.geometry import Point
zip_path = Path(__file__).parent / 'release' / 'Board1_gerber.zip'
# Board coordinates read from native J1 pads, converted from mil to mm.
mm = 0.0254
pads = {
    'J1.13': ('GTL', 1368.6 * mm, 2502.0 * mm),
    'J1.14': ('GTL', 965.4 * mm, 2502.0 * mm),
    'J1.15': ('GTL', 1368.6 * mm, 2659.5 * mm),
    'J1.16': ('GTL', 965.4 * mm, 2659.5 * mm),
}
with ZipFile(zip_path) as archive:
    images, barrels = read_artwork(archive)
    labels = list(pads)
    probes = [pads[k] for k in labels]
    roots = components(images, barrels, probes)
    witnesses = {k: copper_witness(images, barrels, pads['J1.16'], pads[k]) for k in labels if k != 'J1.16'}
    center = pads['J1.16'][1:]
    nearest_holes = sorted((round(barrel.centroid.distance(Point(*center)), 5), [round(barrel.centroid.x, 5), round(barrel.centroid.y, 5)]) for barrel in barrels)
    result = {
        'sourceGerberZip': str(zip_path),
        'nativeNet': 'GND for J1.13/J1.14/J1.15/J1.16',
        'J1_16_center_mm': list(center),
        'padComponentRoots': dict(zip(labels, roots)),
        'allFourShellPadsSameConductiveComponent': len(set(roots)) == 1,
        'witnessFromJ1_16': witnesses,
        'nearestPlatedHoleToJ1_16Center_mm': nearest_holes[0][0],
        'nearestPlatedHoleCenter_mm': nearest_holes[0][1],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result['allFourShellPadsSameConductiveComponent']:
        raise SystemExit('J1 shell/ground pads do not share one CAM copper component')
