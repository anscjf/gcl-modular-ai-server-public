"""Read-only, fixed-style Cycles export of the requested generated revision."""
import bpy,json,sys,time,math,hashlib,threading,os,runpy
from pathlib import Path
from mathutils import Vector,Matrix
ROOT=Path(__file__).resolve().parents[1]
camera_helpers=runpy.run_path(str(ROOT/'app/render_camera.py'))
FINISH_CONTRACT=ROOT/'web/assets/materials/finish-contract.json'
_finish_original_meshes={}


def load_finish_contract():
    contract=json.loads(FINISH_CONTRACT.read_text(encoding='utf8'))
    def unit(x):return not isinstance(x,bool) and isinstance(x,(float,int)) and math.isfinite(x) and 0<=x<=1
    if contract.get('version')!=1 or contract.get('color_space')!='linear-srgb' or contract.get('scope',{}).get('layer')!='skin':raise ValueError('Unsupported finish contract')
    excludes=contract['scope'].get('exclude_source_name_contains')
    if not isinstance(excludes,list) or any(not isinstance(x,str) or not x for x in excludes):raise ValueError('Invalid finish target rule')
    for name in ('ivory','silver','graphite'):
        finish=contract.get('finishes',{}).get(name,{})
        rgb=finish.get('base_color_linear')
        if not isinstance(rgb,list) or len(rgb)!=3 or not all(unit(x) for x in rgb) or not unit(finish.get('roughness')) or not unit(finish.get('metalness')):raise ValueError('Invalid finish material')
    return contract


def finish_target(ob,contract):
    return ob.get('studio_layer')==contract['scope']['layer'] and not any(token in ob.get('source_name','') for token in contract['scope']['exclude_source_name_contains'])


def apply_skin_finish(parts,finish,contract):
    if finish!='original' and finish not in contract['finishes']:raise ValueError('Unsupported skin finish')
    selected=contract['finishes'].get(finish)
    skin=material('RENDER_ONLY_'+finish,selected['base_color_linear'],selected['metalness'],selected['roughness']) if selected else None
    changed=0
    for ob in parts:
        if not finish_target(ob,contract):continue
        pointer=ob.as_pointer()
        if pointer not in _finish_original_meshes:_finish_original_meshes[pointer]=ob.data
        original=_finish_original_meshes[pointer]
        if finish=='original':ob.data=original;continue
        ob.data=original.copy();ob.data.materials.clear();ob.data.materials.append(skin)
        for face in ob.data.polygons:face.material_index=0
        changed+=1
    return changed


def write(path,value):
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False),encoding='utf8')
    for i in range(20):
        try:temporary.replace(path);return
        except PermissionError:
            if i==19:raise
            time.sleep(.05)


def material(name,color,metal=0,rough=.45):
    m=bpy.data.materials.new(name);m.diffuse_color=(*color,1);m.use_nodes=True
    bsdf=next(n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    bsdf.inputs['Base Color'].default_value=(*color,1);bsdf.inputs['Metallic'].default_value=metal;bsdf.inputs['Roughness'].default_value=rough
    return m


def configure(scene,request):
    p=request['parameters'];actual=json.loads(scene.get('design_parameters','{}'))
    if not actual or any(p.get(k)!=v for k,v in actual.items()):raise ValueError('Saved scene conditions mismatch')
    parts=[o for o in scene.objects if o.type=='MESH' and o.get('source_name')]
    if not parts or len(parts)>6000:raise ValueError('Unsupported generated model')
    # Presentation-only changes never get saved back into the supplied .blend.
    for ob in list(scene.objects):
        if ob.type=='LIGHT' or ob.get('presentation_only'):bpy.data.objects.remove(ob,do_unlink=True)
    contract=load_finish_contract();finish=request['skin_finish'];changed=apply_skin_finish(parts,finish,contract)
    lighting=request['lighting'];warm=lighting=='warm';studio=lighting=='studio'
    world=bpy.data.worlds.new('RENDER_ONLY_WORLD');world.use_nodes=True
    bg=next(n for n in world.node_tree.nodes if n.type=='BACKGROUND');bg.inputs['Color'].default_value=(.77,.73,.67,1) if warm else (.76,.81,.87,1);bg.inputs['Strength'].default_value=.5 if studio else .65;scene.world=world
    bpy.ops.mesh.primitive_plane_add(size=2000,location=(0,0,-.055));ground=bpy.context.object;ground.name='RENDER_ONLY_GROUND';ground['presentation_only']=True
    ground.data.materials.append(material('RENDER_ONLY_GROUND_MAT',(.7,.69,.66) if warm else (.74,.75,.76),0,.82))
    for name,loc,power,size in [('KEY',(-10,-13,20),2500 if studio else 1800,11),('FILL',(13,7,16),1800 if studio else 1000,13),('RIM',(-5,10,12),950,9)]:
        light=bpy.data.lights.new('RENDER_ONLY_'+name,'AREA');light.energy=power;light.shape='DISK';light.size=size
        ob=bpy.data.objects.new(light.name,light);scene.collection.objects.link(ob);ob.location=loc;ob.rotation_euler=(Vector((0,0,2.5))-ob.location).to_track_quat('-Z','Y').to_euler()
    if not studio:
        light=bpy.data.lights.new('RENDER_ONLY_SUN','SUN');light.energy=1.7;light.angle=math.radians(8)
        if warm:light.color=(1,.78,.54)
        ob=bpy.data.objects.new(light.name,light);scene.collection.objects.link(ob);ob.rotation_euler=(math.radians(40 if warm else 30),math.radians(-25),math.radians(-25))
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=64;scene.cycles.use_denoising=True
    scene.cycles.max_bounces=6;scene.cycles.transparent_max_bounces=6;scene.cycles.seed=42
    captured=request.get('view')
    frame=camera_helpers['camera_frame'](captured,request['resolution']) if request['camera']=='current' else None
    scene.render.resolution_x=request['resolution'];scene.render.resolution_y=frame['resolution'][1] if frame else round(request['resolution']*2/3);scene.render.resolution_percentage=100
    scene.render.pixel_aspect_x=frame['pixel_aspect'][0] if frame else 1;scene.render.pixel_aspect_y=frame['pixel_aspect'][1] if frame else 1
    scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGB';scene.render.image_settings.color_depth='8';scene.render.film_transparent=False
    scene.view_settings.view_transform='AgX';scene.view_settings.exposure=.3;scene.render.threads_mode='FIXED';scene.render.threads=2 if os.getenv('MODULAR_LOW_MEMORY','').strip()=='1' else 8
    if not scene.camera:
        camera=bpy.data.cameras.new('RENDER_ONLY_CAMERA');scene.camera=bpy.data.objects.new(camera.name,camera);scene.collection.objects.link(scene.camera)
    cam=scene.camera;cam.data.shift_x=0;cam.data.shift_y=0;cam.data.dof.use_dof=False;cam.data.clip_start=.1
    if frame:
        cam.data.type='PERSP';cam.data.sensor_fit='VERTICAL';cam.data.sensor_height=frame['sensor_height_mm'];cam.data.lens=frame['lens_mm'];cam.data.clip_end=250
        cam.matrix_world=Matrix((frame['right'],frame['up'],frame['back'])).transposed().to_4x4();cam.matrix_world.translation=Vector(frame['position_m'])
        bpy.context.view_layer.update()
        return {'engine':'Blender Cycles','device':'CPU','samples':64,'denoising':True,'view_transform':'AgX','camera_projection':'perspective','camera_position_m':list(cam.location),'camera_frame':frame,'resolution':[scene.render.resolution_x,scene.render.resolution_y],'presentation_skin_objects':changed,'original_geometry_objects':len(parts),'lighting_solar_simulation':False,'camera_automatic_framing':False}
    cam.data.type='ORTHO';cam.data.sensor_fit='AUTO';cam.data.lens=55;cam.data.clip_end=1000
    stacked=p['layout']=='eight';h=4.2 if stacked else 2.3
    setups={'hero':((-19,-25,17 if stacked else 12),(0,0,h)),'facade':((-11,-28,8.7 if stacked else 5.9),(0,-2 if stacked else -1,h)),'roof':((-16,-17,28 if stacked else 23),(0,0,6.5 if stacked else 3.8))}
    position,target=setups[request['camera']];rotation=Matrix.Rotation(math.radians(180-p['azimuth_deg']),3,'Z')
    cam.location=rotation@Vector(position);aim=rotation@Vector(target);cam.rotation_euler=(aim-cam.location).to_track_quat('-Z','Y').to_euler()
    bpy.context.view_layer.update();inverse=cam.rotation_euler.to_matrix().transposed()
    points=[inverse@(ob.matrix_world@Vector(corner)-cam.location) for ob in parts for corner in ob.bound_box]
    xmin,xmax=min(pt.x for pt in points),max(pt.x for pt in points);ymin,ymax=min(pt.y for pt in points),max(pt.y for pt in points)
    cam.location+=cam.rotation_euler.to_matrix()@Vector(((xmin+xmax)/2,(ymin+ymax)/2,40))
    cam.data.ortho_scale=max(xmax-xmin,(ymax-ymin)*scene.render.resolution_x/scene.render.resolution_y)*1.16
    return {'engine':'Blender Cycles','device':'CPU','samples':64,'denoising':True,'view_transform':'AgX','camera_projection':'orthographic','camera_position_m':list(cam.location),'camera_ortho_scale_m':cam.data.ortho_scale,'resolution':[scene.render.resolution_x,scene.render.resolution_y],'presentation_skin_objects':changed,'original_geometry_objects':len(parts),'lighting_solar_simulation':False}


def run(request):
    started=time.monotonic();folder=Path(request['output_dir']);scene=bpy.context.scene
    if request.get('camera_engine_sha256') and hashlib.sha256((ROOT/'app/render_camera.py').read_bytes()).hexdigest()!=request['camera_engine_sha256']:raise ValueError('Camera helper changed after admission')
    if request.get('finish_contract_sha256') and hashlib.sha256(FINISH_CONTRACT.read_bytes()).hexdigest()!=request['finish_contract_sha256']:raise ValueError('Finish contract changed after admission')
    write(folder/'progress.json',{'phase':'preparing','label':'현재 설계 형상·재질 준비'})
    settings=configure(scene,request);scene.render.filepath=str(folder/'render.png')
    write(folder/'progress.json',{'phase':'rendering','label':'Cycles 고화질 이미지 계산','samples':64})
    bpy.ops.render.render(write_still=True)
    image=folder/'render.png'
    result={'status':'succeeded','method':request['method'],'id':request['id'],'revision_id':request['revision_id'],'parameters':request['parameters'],'options':{key:request[key] for key in ('camera','lighting','skin_finish','resolution')},'view':request.get('view'),'camera_engine_sha256':request.get('camera_engine_sha256'),'finish_contract_sha256':request.get('finish_contract_sha256'),'input_fingerprint':request['input_fingerprint'],'source_hashes':request['source_hashes'],'engine_sha256':request['engine_sha256'],'image_sha256':hashlib.sha256(image.read_bytes()).hexdigest(),'image_bytes':image.stat().st_size,'settings':settings,'elapsed_seconds':round(time.monotonic()-started,2),'external_api_calls':0,'original_files_modified':False,'limitations':['현재 생성 리비전의 실제 메시 렌더. 사전 제작 형식 이미지 재사용 아님.','재질·조명은 시각화 가정이며 제품 색상·태양 위치·물리 성능 인증 아님.','웹 Three.js 실시간 미리보기와 별도인 비동기 고화질 내보내기.','원본 BLEND·GLB 변경 없음. 선택 외피 마감은 출력 이미지에만 적용.']}
    write(folder/'result.json',result)


if __name__=='__main__':
    request=json.loads(Path(sys.argv[sys.argv.index('--')+1]).read_text(encoding='utf8'))
    # Bounds the owned process even when the parent server is restarted mid-render.
    timer=threading.Timer(600,lambda:os._exit(124));timer.daemon=True;timer.start()
    try:run(request)
    except Exception:
        import traceback
        (Path(request['output_dir'])/'error.log').write_text(traceback.format_exc(),encoding='utf8')
        write(Path(request['output_dir'])/'result.json',{'status':'failed','error_code':'render_failed'});raise
    finally:timer.cancel()
