"""Bounded editable roof slope / triangular porosity geometry, no performance claims."""
import bpy,json,math
from mathutils import Matrix,Vector
DEFAULT_SLOPE=9.62
DEFAULT_POROSITY=43.6


def extract_metadata(objects, rotation=None):
    inverse=(rotation or Matrix.Identity(4)).inverted()
    roofs=[]
    for ob in objects:
        if ob.get('source_name',ob.name).startswith('Stepped_thin_canopy'):
            pts=[inverse@ob.matrix_world@v.co for v in ob.data.vertices]
            roofs.append({'left':min(v.x for v in pts),'right':max(v.x for v in pts)})
    output={}
    for ob in objects:
        if ob.type!='MESH':continue
        name=ob.get('source_name',ob.name);layer=ob.get('studio_layer','')
        if ob.get('envelope_profile_meta'):
            output[name]=json.loads(ob['envelope_profile_meta']);continue
        matrix=inverse@ob.matrix_world;pts=[matrix@v.co for v in ob.data.vertices]
        meta={}
        if layer=='roof' and roofs:
            x=sum(v.x for v in pts)/len(pts);bay=min(roofs,key=lambda r:abs((r['left']+r['right'])/2-x))
            meta['roof']={'left_x':bay['left'],'right_x':bay['right'],'support':name.startswith('Canopy_support'),'bottom_z':min(v.z for v in pts),'top_z':max(v.z for v in pts),'baseline_slope_deg':DEFAULT_SLOPE}
        if 'roof' in meta and len(pts)==4 and any(m.type=='SOLIDIFY' for m in ob.modifiers):
            meta['roof']['surface_z_left']=sum(v.z-(v.x-meta['roof']['left_x'])*math.tan(math.radians(DEFAULT_SLOPE)) for v in pts)/len(pts)
        # Each original triangular annulus is three quads with duplicated corners.
        if ob.get('open_area_nominal') and len(pts)%12==0 and len(pts)>12:
            cells=[];valid=True
            for j in range(0,len(pts),12):
                v=pts[j:j+12]
                if max((v[0]-v[9]).length,(v[1]-v[4]).length,(v[5]-v[8]).length,(v[2]-v[7]).length,(v[3]-v[10]).length,(v[6]-v[11]).length)>1e-5:
                    valid=False;break
                cells.append([[round(c,7) for c in v[i]] for i in (0,1,5)])
            if valid:meta['porosity']={'triangles':cells,'baseline_pct':DEFAULT_POROSITY,'baseline_ratio':.66}
        if meta:output[name]=meta
    return output


def apply_envelope(objects, parameters, metadata=None):
    slope=float(parameters.get('roof_slope_deg',DEFAULT_SLOPE));porosity=float(parameters.get('porosity_pct',DEFAULT_POROSITY))
    if not(6<=slope<=16 and 25<=porosity<=65):raise ValueError('Envelope parameters outside supported range')
    rotation=Matrix.Rotation(math.radians(180-float(parameters['azimuth_deg'])),4,'Z');inverse=rotation.inverted()
    if metadata is None:metadata={o.get('source_name',o.name):json.loads(o['envelope_meta']) for o in objects if o.get('envelope_meta')}
    counts={'roof_objects':0,'perforated_panels':0,'triangular_openings':0,'fin_panels':0}
    for ob in objects:
        name=ob.get('source_name',ob.name);meta=metadata.get(name)
        if not meta:continue
        attr=ob.data.attributes.get('gyeop_base_position')
        if attr is None:
            ob.data=ob.data.copy();attr=ob.data.attributes.new('gyeop_base_position','FLOAT_VECTOR','POINT')
            for vertex,item in zip(ob.data.vertices,attr.data):item.vector=vertex.co
        base=[item.vector.copy() for item in attr.data]
        matrix=inverse@ob.matrix_world;back=matrix.inverted()
        for vertex,co in zip(ob.data.vertices,base):vertex.co=co
        if 'roof' in meta:
            roof=meta['roof'];delta=math.tan(math.radians(slope))-math.tan(math.radians(DEFAULT_SLOPE))
            for vertex,co in zip(ob.data.vertices,base):
                pt=matrix@co;weight=1
                if roof['support']:weight=max(0,min(1,(pt.z-roof['bottom_z'])/max(1e-6,roof['top_z']-roof['bottom_z'])))
                pt.z+=(pt.x-roof['left_x'])*roof.get('direction',1)*delta*weight;vertex.co=back@pt
            counts['roof_objects']+=1
        if 'porosity' in meta:
            ratio=.66 if abs(porosity-DEFAULT_POROSITY)<1e-9 else math.sqrt(porosity/100)
            for index,triangle in enumerate(meta['porosity']['triangles']):
                outer=[Vector(v) for v in triangle];center=sum(outer,Vector())/3
                for offset,outer_index in ((2,1),(3,0),(6,2),(7,1),(10,0),(11,2)):
                    ob.data.vertices[index*12+offset].co=back@(center+(outer[outer_index]-center)*ratio)
            counts['perforated_panels']+=1;counts['triangular_openings']+=len(meta['porosity']['triangles'])
            ob['open_area_nominal']=f'{porosity:.2f}% triangular opening; geometry-only assumption'
        if 'fin' in meta:
            fin=meta['fin'];width_delta=fin['pitch']*((fin['baseline_pct']-porosity)/100);direction=Vector(fin['direction'])
            for index,co in enumerate(base):ob.data.vertices[index].co=back@(matrix@co+direction*(fin['signs'][index]*width_delta/2))
            counts['fin_panels']+=1;ob['nominal_opening_pct']=porosity
        ob['envelope_meta']=json.dumps(meta,separators=(',',':'));ob['envelope_edit_status']='geometry_only_not_thermal_or_structural_validation';ob.data.update()
    bpy.context.view_layer.update()
    return {**counts,'roof_slope_deg':slope,'porosity_pct':porosity,'hourly_model_effect':'not_modelled','cavity_mm':'unsupported','limits':'Roof supports anchored at lower ends. Triangular outer cell boundaries preserved. Fabrication, drainage, wind and thermal effects require separate validation.'}
