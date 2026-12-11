import json,sys
from pathlib import Path
from zipfile import ZipFile
from shapely.geometry import Point
from shapely.ops import unary_union
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from easyboard.skills.easyboard.scripts.return_path import read_artwork,components,copper_witness,primitive,island_spacing
zp=Path(__file__).parent / 'release' / 'Board1_gerber.zip'
c5=('GTL',1322.8*.0254,1602.4*.0254);c6=('GTL',1196.9*.0254,1547.2*.0254);u18=('GTL',1230.3*.0254,1466.5*.0254);main=('GTL',1125.7*.0254,1602.7*.0254)
with ZipFile(zp) as z:
 images,barrels=read_artwork(z);name=next(n for n in z.namelist() if n.endswith('.GTL'));film=GerberFile.from_string(z.read(name).decode('ascii'))
 pad=[o for o in film.objects if type(o).__name__=='Flash' and abs(o.x-u18[1])<.002 and abs(o.y-u18[2])<.002]
 if len(pad)!=1:raise RuntimeError(f'pad flash count {len(pad)}')
 obj=pad[0];shape=unary_union([primitive(p) for p in obj.to_primitives(unit=MM)])
 report={'camZip':str(zp),'U1_8_pad':{'x':obj.x,'y':obj.y,'aperture':repr(obj.aperture),'boundsMm':list(shape.bounds)},'C5_2_to_U1_8':copper_witness(images,barrels,c5,u18),'C6_2_to_U1_8':copper_witness(images,barrels,c6,u18),'beforePadCut':components(images,barrels,[c5,c6,u18,main])}
 cut=dict(images);cut['GTL']=cut['GTL'].difference(shape)
 report['afterExactU1_8PadCut']={'components':components(cut,barrels,[c5,c6,main]),'C5_to_main':copper_witness(cut,barrels,c5,main),'C6_to_main':copper_witness(cut,barrels,c6,main)}
 report['spacing_after_exact_pad_cut']={'GTL_xtal_local_to_main':island_spacing(cut,barrels,c5,main,'GTL',[27.5,35.0,34.5,42.5]),'G1_inner_local_to_main':island_spacing(cut,barrels,('G1',32.0,40.0),('G1',27.8,40.0),'G1',[27.5,35.0,34.5,42.5])}
 print(json.dumps(report,ensure_ascii=False))
