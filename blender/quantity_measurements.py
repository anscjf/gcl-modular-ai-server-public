"""Explicit quantity recipes on editable model geometry, never mesh-area / 2.

Surface recipes use the source sheet before Solidify. Stock recipes measure
the line between named end-section centroids. No nesting loss or fabrication
allowance is inferred; pricing is a separate user-supplied input.
"""
import json, math
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

PROFILE_FAMILIES={
 'RoofPanel':('roof_panel','m²'), 'PVPanel':('pv_panel','m²'),
 'ClerestoryScreen':('clerestory','m²'), 'RimBeam':('roof_rim','m'),
 'Purlin':('roof_purlin','m'), 'RoofSupport':('roof_support','m'),
 'ClerestoryMullion':('clerestory_frame','m'), 'VerticalFin':('vertical_fin','m²'),
 'FinMountRail':('fin_rail','m'), 'GutterBase':('gutter','m'),
}

def recipe(ob,family,unit,mode,groups=None):
 data={'family':family,'unit':unit,'mode':mode,'version':1}
 if groups is not None:data['groups']=groups
 ob['quantity_recipe']=json.dumps(data,separators=(',',':'))

def profile_recipe(ob,kind):
 if kind not in PROFILE_FAMILIES:return
 family,unit=PROFILE_FAMILIES[kind]
 if kind=='VerticalFin':recipe(ob,family,unit,'surface_groups',[[0,3],[1,2],[5,6],[4,7]])
 elif kind=='FinMountRail':recipe(ob,family,unit,'length',[[0,3,4,7],[1,2,5,6]])
 elif kind=='GutterBase':recipe(ob,family,unit,'length',[[0,1],[2,3]])
 elif unit=='m':recipe(ob,family,unit,'length',[[0,1,2,3],[4,5,6,7]])
 else:recipe(ob,family,unit,'source_surface')

def _legacy_recipe(ob):
 name=ob.get('source_name','');vertices=ob.data.vertices
 # The source perforated panels are already single-sided triangular annuli
 # (three quads per cell) without a Solidify modifier.
 if ob.get('open_area_nominal') and ob.get('envelope_meta') and 'porosity' in json.loads(ob['envelope_meta']):
  recipe(ob,'perforated_screen','m²','source_surface');return
 # An explicit Solidify source sheet has one physical surface before thickness.
 surface=any(m.type=='SOLIDIFY' for m in ob.modifiers)
 if surface:
  family='roof_panel' if name.startswith('Stepped_thin_canopy') else 'pv_panel' if name.startswith('OPTION_flat_PV') else 'curved_shade' if name.startswith(('Curved_upper_sunshade','Continuous_perimeter_end_shade')) else 'perforated_screen' if ob.get('open_area_nominal') else None
  if family:recipe(ob,family,'m²','source_surface');return
 linear={'Canopy_support':'roof_support','Canopy_underside_purlin':'roof_purlin','Dark_canopy_edge':'roof_rim','Valley_gutter':'gutter'}
 for prefix,family in linear.items():
  if name.startswith(prefix) and len(vertices)==8:
   axis=max(range(3),key=lambda a:max(v.co[a] for v in vertices)-min(v.co[a] for v in vertices))
   ordered=sorted(range(8),key=lambda i:vertices[i].co[axis]);recipe(ob,family,'m','length',[ordered[:4],ordered[4:]]);return
 # Render cell lines belong to the PV assembly; edge trims remain a separate
 # count item until a manufacturer specifies a fabrication length recipe.
 if name.startswith('PV_grid'):ob['quantity_included_in']='pv_panel';return
 if ob.get('studio_layer')=='skin' and name.startswith('V2_') and '_edge' in name:recipe(ob,'screen_trim','개','count');return

def _area(points):
 triangles=tessellate_polygon([points]);total=0.
 for triangle in triangles:
  a,b,c=[points[i] for i in triangle] if isinstance(triangle[0],int) else triangle
  total+=(b-a).cross(c-a).length/2
 return total

def measure(ob):
 result={'pricing_family':'','pricing_unit':'','pricing_quantity':None,'midsurface_area_m2':None,'stock_length_m':None,'quantity_measurement_basis':'','quantity_included_in':''}
 if not ob.get('quantity_recipe') and not ob.get('quantity_included_in'):_legacy_recipe(ob)
 if ob.get('quantity_included_in'):
  result['quantity_included_in']=ob['quantity_included_in'];result['quantity_measurement_basis']='included_in_named_assembly';return result
 if not ob.get('quantity_recipe'):return result
 data=json.loads(ob['quantity_recipe']);points=[ob.matrix_world@v.co for v in ob.data.vertices];mode=data['mode']
 def center(indices):return sum((points[i] for i in indices),Vector())/len(indices)
 if mode=='source_surface':quantity=sum(_area([points[i] for i in face.vertices]) for face in ob.data.polygons)
 elif mode=='surface_groups':quantity=_area([center(g) for g in data['groups']])
 elif mode=='length':quantity=(center(data['groups'][1])-center(data['groups'][0])).length
 elif mode=='count':quantity=1.
 else:raise ValueError('Unknown explicit quantity recipe')
 if not math.isfinite(quantity) or quantity<=0:raise ValueError('Invalid measured model quantity')
 result.update(pricing_family=data['family'],pricing_unit=data['unit'],pricing_quantity=round(quantity,8),quantity_measurement_basis=mode)
 if data['unit']=='m²':result['midsurface_area_m2']=round(quantity,8)
 if data['unit']=='m':result['stock_length_m']=round(quantity,8)
 for key,value in result.items():
  if value is not None:ob[key]=value
 return result
