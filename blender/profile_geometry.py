"""Alternative canopy / fin geometry over the unchanged module and external frame.
All new members are coordination assumptions, not structural or fabrication approval.
"""
import bpy,math,json,runpy
from pathlib import Path
profile_recipe=runpy.run_path(str(Path(__file__).with_name('quantity_measurements.py')))['profile_recipe']
from mathutils import Vector,Matrix
BASE_SLOPE=9.62


def rebuild_profiles(scene,objects,parameters,layout,rotation):
 profile=parameters.get('roof_profile','stepped');pattern=parameters.get('facade_pattern','triangular')
 if profile=='stepped' and pattern=='triangular':return objects,{'roof_profile':profile,'facade_pattern':pattern,'added':0,'removed':0}
 inverse=rotation.inverted();depth=layout['depth'];floors=layout['floors'];base_z=4.47+(floors-1)*3.3
 group=bpy.data.collections.new(scene.name+'_PROFILE_GEOMETRY');scene.collection.children.link(group);created=[];removed=[];counter={}
 mats={}
 def mat(name,color,metal=.2,rough=.42):
  m=bpy.data.materials.new('PROFILE_'+name);m.diffuse_color=(*color,1);m.use_nodes=True
  bs=next(n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED');bs.inputs['Base Color'].default_value=(*color,1);bs.inputs['Metallic'].default_value=metal;bs.inputs['Roughness'].default_value=rough;mats[name]=m;return m
 mat('Ivory',(.79,.78,.73));mat('Steel',(.09,.12,.13),.65,.32);mat('PV',(.025,.055,.075),.45,.25);mat('Glass',(.14,.29,.34),.3,.19)
 def mesh(name,verts,faces,layer,material,meta=None):
  counter[name]=counter.get(name,0)+1;source=f'PROFILE_{profile.upper()}_{name}_{counter[name]:03d}'
  data=bpy.data.meshes.new(source);data.from_pydata(verts,[],faces);data.update();ob=bpy.data.objects.new(scene.name+'_'+source,data);group.objects.link(ob);ob.matrix_world=rotation;ob.data.materials.append(mats[material]);ob['source_name']=source;ob['studio_layer']=layer;ob['studio_kind']='part';ob['assumed_specification']='Coordination geometry only; member sections, wind, drainage and fasteners unverified.';ob['profile_generated']=True
  profile_recipe(ob,name)
  if meta:ob['envelope_profile_meta']=json.dumps(meta)
  created.append(ob);return ob
 def roof_meta(origin,sign,verts,support=False,plane=False):
  meta={'roof':{'left_x':origin,'right_x':origin,'direction':sign,'support':support,'bottom_z':min(v[2] for v in verts),'top_z':max(v[2] for v in verts),'baseline_slope_deg':BASE_SLOPE}}
  if plane:meta['roof']['surface_z_left']=sum(v[2]-(v[0]-origin)*sign*math.tan(math.radians(BASE_SLOPE)) for v in verts)/len(verts)
  return meta
 def plate(name,verts,material,origin,sign,thickness=.06,support=False):
  metadata=roof_meta(origin,sign,verts,support,not support)
  if support and max(v[0] for v in verts)-min(v[0] for v in verts)<1e-8:metadata['roof']['support_plane_x']=verts[0][0]
  ob=mesh(name,verts,[(0,1,2,3)],'roof',material,metadata);mod=ob.modifiers.new('Assumed plate thickness','SOLIDIFY');mod.thickness=thickness;mod.offset=-1;return ob
 def beam(name,a,b,width,height,origin,sign,material='Steel',support=False):
  a=Vector(a);b=Vector(b);direction=(b-a).normalized();side=direction.cross(Vector((0,0,1)))
  if side.length<.01:side=Vector((1,0,0))
  side.normalize();up=side.cross(direction).normalized();verts=[tuple(c+side*s*width/2+up*t*height/2) for c in (a,b) for s,t in [(-1,-1),(1,-1),(1,1),(-1,1)]]
  return mesh(name,verts,[(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)],'roof',material,roof_meta(origin,sign,verts,support))
 if profile!='stepped':
  supports=[]
  for ob in objects:
   if ob.get('source_name','').startswith('Canopy_support'):
    pts=[inverse@ob.matrix_world@v.co for v in ob.data.vertices];supports.append((sum(v.x for v in pts)/len(pts),sum(v.y for v in pts)/len(pts),min(v.z for v in pts)))
   if ob.get('studio_layer')=='roof':removed.append(ob)
  ymin,ymax=-depth/2-1.12,depth/2+1.12
  segments=[(-6.55,6.55,-6.55,1)] if profile=='mono' else [(-6.55,-.12,0,-1),(.12,6.55,0,1)] if profile=='butterfly' else [(-6.55,-2.18,-6.55,1),(-2.18,2.18,-2.18,1),(2.18,6.55,2.18,1)]
  def z(x,origin,sign):return base_z+(x-origin)*sign*math.tan(math.radians(BASE_SLOPE))
  def segment(x):return min(segments,key=lambda r:0 if r[0]<=x<=r[1] else min(abs(x-r[0]),abs(x-r[1])))
  for left,right,origin,sign in segments:
   # Segmented roof construction, full surface independent from underlying core roof.
   verts=[(left,ymin,z(left,origin,sign)),(right,ymin,z(right,origin,sign)),(right,ymax,z(right,origin,sign)),(left,ymax,z(left,origin,sign))]
   plate('RoofPanel',verts,'Ivory',origin,sign,.08)
   for i in range(4):beam('RimBeam',verts[i],verts[(i+1)%4],.075,.09,origin,sign)
   for y in sorted({round(point[1],5) for point in supports}):beam('Purlin',(left,y,z(left,origin,sign)-.14),(right,y,z(right,origin,sign)-.14),.10,.16,origin,sign)
   # Distinct panel bank layout on each roof plane; 1 m by 1.8 m assumed modules.
   columns=max(1,int((right-left-.8)/1.15));rows=max(2,int((ymax-ymin-1.2)/2.0))
   for col in range(columns):
    x0=left+.4+col*((right-left-.8)/columns);x1=x0+min(1.0,(right-left-.8)/columns-.1)
    for row in range(rows):
     y0=ymin+.6+row*((ymax-ymin-1.2)/rows);y1=y0+min(1.8,(ymax-ymin-1.2)/rows-.12)
     plate('PVPanel',[(x0,y0,z(x0,origin,sign)+.09),(x1,y0,z(x1,origin,sign)+.09),(x1,y1,z(x1,origin,sign)+.09),(x0,y1,z(x0,origin,sign)+.09)],'PV',origin,sign,.025)
   if profile=='sawtooth':
    # Clerestory screen in the ventilated canopy layer; no claim of occupied-room skylight.
    x=right-.04;low=base_z+.075;high=z(x,origin,sign)-.10
    for j in range(max(2,int((ymax-ymin)/1.2))):
     step=(ymax-ymin)/max(2,int((ymax-ymin)/1.2));y0=ymin+j*step+.03;y1=y0+step-.06
     plate('ClerestoryScreen',[(x,y0,low),(x,y1,low),(x,y1,high),(x,y0,high)],'Glass',origin,sign,.012,True)
     beam('ClerestoryMullion',(x,y0,low),(x,y0,high),.04,.05,origin,sign,support=True)
  for x,y,bottom in supports:
   left,right,origin,sign=segment(x);beam('RoofSupport',(x,y,bottom),(x,y,z(x,origin,sign)-.16),.08,.08,origin,sign,support=True)
  # Low-edge gutters. Drain outlet is reserved, not a hydraulic sizing result.
  drain_x=[0] if profile=='butterfly' else [r[0] for r in segments]
  for x in drain_x:
   sides=[beam('GutterSide',(x+offset,ymin,base_z-.04),(x+offset,ymax,base_z-.04),.025,.14,0,0,'Steel') for offset in [-.13,.13]]
   gutter=plate('GutterBase',[(x-.13,ymin,base_z-.1),(x+.13,ymin,base_z-.1),(x+.13,ymax,base_z-.1),(x-.13,ymax,base_z-.1)],'Steel',0,0,.012)
   for side in sides:side['quantity_included_in']=gutter['source_name']
 if pattern=='vertical_fins':
  for ob in objects:
   name=ob.get('source_name','')
   if ob.get('studio_layer')=='skin' and name.startswith(('V2_S_scoop','V2_N_scoop')):removed.append(ob)
  pitch=.5;base_width=pitch*(1-.436);thickness=.025
  for level in range(floors):
   for face in [-1,1]:
    for rail_z in [.65+level*3.3,3.25+level*3.3]:
     cy=face*(depth/2+.76);verts=[(x,cy+y,rail_z+z) for z in [-.03,.03] for x,y in [(-6.06,-.035),(6.06,-.035),(6.06,.035),(-6.06,.035)]]
     mesh('FinMountRail',verts,[(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)],'skin','Steel')
    for i in range(24):
     center=Vector((-5.75+i*pitch,face*(depth/2+.76),0));direction=Vector((1,face*.7,0));normal=Vector((-face*.7,1,0)).normalized();verts=[];signs=[]
     for zc in [.65+level*3.3,3.25+level*3.3]:
      for t,n in [(-1,-1),(1,-1),(1,1),(-1,1)]:
       v=center+direction*(t*base_width/2)+normal*(n*thickness/2);v.z=zc;verts.append(tuple(v));signs.append(t)
     meta={'fin':{'center':list(center),'direction':list(direction),'pitch':pitch,'baseline_pct':43.6,'signs':signs,'open_ratio_basis':'nominal frontal pitch, fin thickness excluded'}}
     ob=mesh('VerticalFin',verts,[(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)],'skin','Ivory',meta);ob['nominal_opening_pct']=43.6
 removed=list(set(removed));remaining=[o for o in objects if o not in removed]
 for ob in removed:bpy.data.objects.remove(ob,do_unlink=True)
 bpy.context.view_layer.update()
 return remaining+created,{'roof_profile':profile,'facade_pattern':pattern,'added':len(created),'removed':len(removed),'assumptions':['Primary module frame and external ribs unchanged.','Roof supports use original support bottom locations; section capacity unverified.','Canopy roof, not replacement of the insulated weather roof.','Gutters 260 mm nominal; drain routing and rainfall sizing unresolved.','Clerestory screens serve the canopy layer; no room daylight performance claim.','Fin opening percentage is nominal pitch clearance; aerodynamic/thermal performance unverified.']}
