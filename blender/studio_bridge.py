"""Local file-queue bridge; accepts a fixed typed design payload, never remote code."""
import bpy,json,time,math,traceback,contextlib,io,runpy,threading,os,uuid,gc
from pathlib import Path
from mathutils import Vector,Matrix
from mathutils.bvhtree import BVHTree
ROOT=Path(__file__).resolve().parents[1];QUEUE=ROOT/'data'/'bridge';QUEUE.mkdir(parents=True,exist_ok=True)
OUT=ROOT/'data'/'revisions';OUT.mkdir(parents=True,exist_ok=True)
CAT=json.loads((ROOT/'web'/'models'/'catalog.json').read_text(encoding='utf8'))
quality_module=runpy.run_path(str(ROOT/'blender/quality_export.py'))
export_quality=quality_module['export_quality'];clean_detail_meshes=quality_module['clean_detail_meshes']
add_base_details=runpy.run_path(str(ROOT/'blender/connection_details.py'))['add_base_details']
rebuild_profiles=runpy.run_path(str(ROOT/'blender/profile_geometry.py'))['rebuild_profiles']
prepare_delivery_scene=runpy.run_path(str(ROOT/'blender/delivery_scene.py'))['prepare_delivery_scene']
envelope_module=runpy.run_path(str(ROOT/'blender/envelope_parameters.py'))
security=runpy.run_path(str(ROOT/'blender/job_security.py'))
worker_state={'managed':False,'active':None,'timed_out':False,'lock':threading.RLock(),'pid':os.getpid(),'worker_id':str(uuid.uuid4()),'version':bpy.app.version_string}
LOW_MEMORY=os.getenv('MODULAR_LOW_MEMORY','').strip()=='1'
memory_scene=runpy.run_path(str(ROOT/'blender/low_memory_scene.py'))

def write(path,data):
    security['atomic_json'](path,data)


def process(job):
    job=security['validate_job'](job)
    target=OUT/job['id']
    if target.exists():raise ValueError('Existing revision cannot be overwritten')
    if bpy.app.background:
        for prior in list(bpy.data.scenes):
            if prior.name.startswith('STUDIO_'):
                retired_meshes={ob.data for ob in prior.objects if ob.type=='MESH'}
                for ob in list(prior.objects):bpy.data.objects.remove(ob,do_unlink=True)
                bpy.data.scenes.remove(prior)
                for mesh in retired_meshes:
                    if mesh.users==0:bpy.data.meshes.remove(mesh)
    ident=job['id'];p=job['parameters'];key=p['layout'];d=CAT['layouts'][key]
    projection=float(p['projection_m']);drop=float(p['drop_m']);az=float(p['azimuth_deg'])
    if key not in ('two','eight') or not(.65<=projection<=1.4 and .05<=drop<=.4 and 90<=az<=270):raise ValueError('Invalid design limits')
    old=bpy.context.window.scene
    if LOW_MEMORY:memory_scene['load_layout'](ROOT/'resources/blender/master.blend',key)
    original=bpy.data.scenes['A_TWO_MODULES' if key=='two' else 'B_EIGHT_MODULES']
    # Library-style files can hold stale matrix_world / dimensions caches.
    bpy.context.window.scene=original;bpy.context.view_layer.update()
    scene=bpy.data.scenes.new('STUDIO_'+ident[:8]);bpy.context.window.scene=scene
    group=bpy.data.collections.new(scene.name+'_MODEL');scene.collection.children.link(group)
    original=bpy.data.scenes['A_TWO_MODULES' if key=='two' else 'B_EIGHT_MODULES'];scene.world=original.world
    rotation=Matrix.Rotation(math.radians(180-az),4,'Z');copies=[];shade_count=0
    for part in d['parts']:
        source=bpy.data.objects.get(part['name'])
        if source is None:raise ValueError('Missing source part: '+part['name'])
        cp=source.copy();cp.name='STUDIO_'+ident[:8]+'_'+part['name'];group.objects.link(cp)
        cp['source_name']=part['name'];cp['studio_layer']=part['layer'];cp['studio_kind']=part['kind']
        if part['kind']=='eave':
            cp.data=source.data.copy();sign=-1 if source.get('face')=='S' else 1;floor=source.get('floor',1)-1
            for j,v in enumerate(cp.data.vertices):
                t=-1+2*(j//13)/24;q=(j%13)/12
                v.co.y=sign*(d['depth']/2+.48+(projection-.48-.12*t*t)*q)
                v.co.z=3.4+floor*3.3-drop*q+.025*(1-t*t)*math.sin(q*math.pi)
            cp.data.update();shade_count+=1
        cp.matrix_world=rotation@source.matrix_world;cp.hide_render=False;cp.hide_set(False);copies.append(cp)
    bpy.context.view_layer.update()
    copies,profile_result=rebuild_profiles(scene,copies,p,d,rotation)
    envelope_meta=envelope_module['extract_metadata'](copies,rotation)
    envelope_result=envelope_module['apply_envelope'](copies,p,envelope_meta)
    copies.extend(add_base_details(scene,copies,rotation,ident))
    clean_detail_meshes(scene,copies)
    if LOW_MEMORY:memory_scene['retain_generated_scene'](scene)
    bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get();verts=[];faces=[]
    for ob in copies:
        if ob['studio_layer'] not in ('frame','skin','roof'):continue
        ev=ob.evaluated_get(dg);mesh=ev.to_mesh();off=len(verts)
        verts.extend([tuple(ob.matrix_world@v.co) for v in mesh.vertices]);faces.extend([tuple(off+i for i in f.vertices) for f in mesh.polygons]);ev.to_mesh_clear()
    bvh=BVHTree.FromPolygons(verts,faces);floors=[]
    for level in range(d['floors']):
        points=[rotation@Vector((x-.865+(i+.5)*1.73/12,-d['depth']/2-.025,1.2+(j+.5)*1.75/12+level*3.3)) for x in [-5,-3,-1,1,3,5] for i in range(12) for j in range(12)]
        row={'floor':level+1,'points_per_hour':len(points)}
        normal=rotation.to_3x3()@Vector((0,-1,0))
        for season,dec in [('summer',23.44),('winter',-23.44)]:
            samples=[];weighted=total=0
            for hour in [9+i*.5 for i in range(13)]:
                lat,de,ha=map(math.radians,(p.get('latitude',36.4),dec,(hour-12)*15))
                sun=Vector((-math.cos(de)*math.sin(ha),math.cos(lat)*math.sin(de)-math.sin(lat)*math.cos(de)*math.cos(ha),math.sin(lat)*math.sin(de)+math.cos(lat)*math.cos(de)*math.cos(ha))).normalized()
                incidence=max(0,normal.dot(sun))
                blocked=sum(bvh.ray_cast(pt,sun,80)[0] is not None for pt in points)/len(points) if incidence>0 and sun.z>0 else None
                if blocked is not None:weighted+=blocked*incidence;total+=incidence
                samples.append({'solar_hour':hour,'blocked_pct':None if blocked is None else round(blocked*100,1)})
            row[season]={'blocked_pct':round(weighted/total*100,1) if total else None,'samples':samples}
        floors.append(row)
    target=OUT/ident;target.mkdir(exist_ok=True)
    triangle_source_faces=len(faces)
    if LOW_MEMORY:
        del bvh,verts,faces,dg
        gc.collect()
    camera_data=bpy.data.cameras.new('STUDIO_CAMERA_'+ident[:8]);camera=bpy.data.objects.new(camera_data.name,camera_data);scene.collection.objects.link(camera)
    camera.location=(-20,-25,14 if key=='two' else 19);aim=Vector((0,0,2.6 if key=='two' else 4.5));camera.rotation_euler=(aim-camera.location).to_track_quat('-Z','Y').to_euler();camera_data.lens=48;scene.camera=camera
    scene['design_parameters']=json.dumps(p);scene['mesh_ray_check']=json.dumps(floors);scene['envelope_adjustments']=json.dumps(envelope_result);scene['profile_geometry']=json.dumps(profile_result)
    quality=export_quality(scene,copies,target,p,d)
    bpy.ops.object.select_all(action='DESELECT')
    for ob in copies:ob.select_set(True)
    with contextlib.redirect_stdout(io.StringIO()):
        bpy.ops.export_scene.gltf(filepath=str(target/'model.glb'),export_format='GLB',use_selection=True,use_active_scene=True,export_apply=True,export_extras=True,export_cameras=False,export_lights=False)
    helper=bpy.data.texts.new('GYEOP_Envelope_'+ident[:8]+'.py');helper.write((ROOT/'blender/envelope_parameters.py').read_text(encoding='utf8'));scene['envelope_editor_text']=helper.name
    editor=bpy.data.texts.new('GYEOP_Design_Editor_'+ident[:8]+'.py');editor.write((ROOT/'blender/design_editor.py').read_text(encoding='utf8'))
    delivery_setup=prepare_delivery_scene(scene,p)
    # Save a real main file with the generated scene active. A library-only .blend
    # opens on an empty startup scene and is unsuitable for customer delivery.
    with contextlib.redirect_stdout(io.StringIO()):
        bpy.ops.wm.save_as_mainfile(filepath=str(target/'design.blend'),copy=True,compress=True)
    result={'status':'succeeded','id':ident,'parameters':p,'scene':scene.name,'objects':len(copies),'envelope_adjustments':envelope_result,'profile_geometry':profile_result,'edited_eaves':shade_count,'triangle_source_faces':triangle_source_faces,'solar_by_floor':floors,'model_quality':{k:v for k,v in quality.items() if k!='schedule'},'quality_url':f'/api/studio/revisions/{ident}/model-quality.json','components_url':f'/api/studio/revisions/{ident}/components.csv','quantities_url':f'/api/studio/revisions/{ident}/quantities.csv','plan_url':f'/api/studio/revisions/{ident}/plan.svg','elevation_url':f'/api/studio/revisions/{ident}/elevation.svg','plan_dxf_url':f'/api/studio/revisions/{ident}/plan.dxf','elevation_dxf_url':f'/api/studio/revisions/{ident}/elevation.dxf','method':f'Blender evaluated mesh BVH ray casting, 12×12 points per window, 13 solar hours, solstices, latitude {p.get("latitude",36.4)}°','limitations':'직달일사 기하 검토. 연간 에너지·열교·구조 내력 검증 아님. 창 유리·실내는 차폐 장애물에서 제외.','glb_url':f'/api/studio/revisions/{ident}/model.glb','blend_url':f'/api/studio/revisions/{ident}/design.blend'}
    result['delivery_render_setup']=delivery_setup
    write(target/'result.json',result)
    bpy.context.window.scene=scene if LOW_MEMORY or job.get('open_in_blender',True) else old
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':area.spaces.active.region_3d.view_distance=25
    return result

def tick():
    try:
        if not worker_state['managed']:write(QUEUE/'heartbeat.json',{'at':time.time(),'blender':bpy.app.version_string,'managed':False})
        pending=sorted(QUEUE.glob('*.request.json'))
        if not pending:return 1.0
        path=pending[0];ident=None;running=None
        try:
            with security['exclusive_lock'](QUEUE/'.enqueue.lock',timeout=.05):
                if not path.exists():return 1.0
                ident=str(uuid.UUID(path.name.removesuffix('.request.json')))
                if path.name!=ident+'.request.json' or path.stat().st_size>65536:raise ValueError('Invalid request file')
                job=security['validate_job'](json.loads(path.read_text(encoding='utf8')))
                if job['id']!=ident:raise ValueError('Request ID mismatch')
                if (QUEUE/(ident+'.result.json')).exists():raise ValueError('Duplicate completed job')
                running=QUEUE/(ident+'.request.running')
                if running.exists():raise ValueError('Duplicate running job')
                write(running,{**job,'_managed_worker':worker_state['managed'],'_worker_id':worker_state['worker_id'],'_worker_pid':worker_state['pid'],'_started_at':time.time()})
                path.unlink()
                with worker_state['lock']:worker_state['active']={'id':ident,'started':time.monotonic()}
        except TimeoutError:return 1.0
        except Exception:
            print('MODEL_REQUEST_REJECTED',traceback.format_exc(limit=2))
            quarantine=QUEUE/'rejected';quarantine.mkdir(exist_ok=True)
            if path.exists():path.replace(quarantine/(str(uuid.uuid4())+'.json'))
            if ident and not (QUEUE/(ident+'.result.json')).exists():write(QUEUE/(ident+'.result.json'),{'id':ident,'status':'failed','error_code':'invalid_job_request','error':'모델 작업 요청 형식 오류.'})
            return 1.0
        try:
            result=process(job)
        except Exception:
            print('MODEL_JOB_FAILED',ident,traceback.format_exc(limit=6))
            result={'id':ident,'status':'failed','error_code':'model_generation_failed','error':'모델 생성 처리 오류. 입력 조건 또는 서버 작업 로그 확인 필요.'}
        with worker_state['lock']:
            if not worker_state['timed_out']:
                write(QUEUE/(ident+'.result.json'),result)
                running.unlink(missing_ok=True)
                worker_state['active']=None
    except Exception:print(traceback.format_exc(limit=2))
    return 1.0

previous=bpy.app.driver_namespace.get('studio_bridge_tick')
if previous and bpy.app.timers.is_registered(previous):bpy.app.timers.unregister(previous)
bpy.app.driver_namespace['studio_bridge_tick']=tick
bpy.app.timers.register(tick,first_interval=1.0,persistent=True)
print('STUDIO_BRIDGE_READY',str(QUEUE))
