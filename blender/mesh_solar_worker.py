"""Read-only annual direct-window irradiation on a frozen generated .blend.
Invoked only by app.mesh_solar with a server-owned request path; no paid/network calls.
"""
import bpy,sys,json,math,time,hashlib,runpy
from pathlib import Path
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT=Path(__file__).resolve().parents[1]
helpers=runpy.run_path(str(ROOT/'app/solar_geometry.py'))


def write(path,value):
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False),encoding='utf8')
    for attempt in range(20):
        try:temporary.replace(path);return
        except PermissionError:
            if attempt==19:raise
            time.sleep(.05)


def transparent(ob,material=None):
    name=ob.get('source_name',ob.name).lower()
    if ob.get('component_class')=='glazing' or any(s in name for s in ('glass','glazing','clerestoryscreen')):return True
    if material:
        if any(s in material.name.lower() for s in ('glass','glazing')):return True
        if material.use_nodes:
            for node in material.node_tree.nodes:
                if node.type=='BSDF_PRINCIPLED':
                    socket=node.inputs.get('Transmission Weight') or node.inputs.get('Transmission')
                    if socket and socket.default_value>0:return True
    return False


def extract(scene,grid_n):
    bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get()
    vertices=[];faces=[];windows=[];excluded=[];objects=0
    for ob in scene.objects:
        if ob.type!='MESH' or not ob.get('studio_layer'):continue
        ev=ob.evaluated_get(dg);mesh=ev.to_mesh();mesh.calc_loop_triangles()
        pts=np.array([tuple(ob.matrix_world@v.co) for v in mesh.vertices],dtype=float)
        if not np.isfinite(pts).all():raise ValueError('Non-finite evaluated geometry')
        name=ob.get('source_name',ob.name)
        if ob.get('component_class')=='glazing' or name.startswith(('Perimeter_glass','End_glazing')):
            # These supplied panes are cuboids. Select their actual outward, largest
            # vertical polygon; do not count the inner back face or thin edge faces.
            candidates=[];object_center=pts.mean(axis=0)
            for polygon in mesh.polygons:
                poly=pts[list(polygon.vertices)]
                normal=np.array(ob.matrix_world.to_3x3().inverted().transposed()@polygon.normal);normal/=np.linalg.norm(normal)
                if abs(normal[2])>.01 or np.dot(normal[:2],object_center[:2])<=0:continue
                area=sum(np.linalg.norm(np.cross(poly[i]-poly[0],poly[i+1]-poly[0]))/2 for i in range(1,len(poly)-1))
                candidates.append((area,poly,normal))
            if not candidates:raise ValueError('No outward glazing face: '+name)
            face_area,poly,normal=max(candidates,key=lambda item:item[0])
            samples,area,center=helpers['rectangle_samples'](poly,normal,grid_n)
            if abs(face_area-area)>max(1e-5,area*1e-5):raise ValueError('Non-rectangular pane: '+name)
            # Outward offset avoids glass/frame coplanar floating-point self-hits.
            samples+=normal*1e-4
            azimuth=(math.degrees(math.atan2(normal[0],normal[1]))+360)%360
            windows.append({'id':ob.get('component_id',name),'name':name,'area_m2':area,'center_m':center.tolist(),'normal':normal.tolist(),'azimuth_deg':azimuth,'floor':1+int(round((center[2]-2.075)/3.3)),'samples':samples})
            excluded.append({'name':name,'reason':'receiving_glazing_no_transmittance_assumption'})
        else:
            off=len(vertices);vertices.extend(pts.tolist());added=0
            for triangle in mesh.loop_triangles:
                material=mesh.materials[triangle.material_index] if triangle.material_index<len(mesh.materials) else None
                if transparent(ob,material):continue
                faces.append(tuple(off+i for i in triangle.vertices));added+=1
            if not added:excluded.append({'name':name,'reason':'transparent_or_glazing_excluded_from_opaque_occluders'})
            else:objects+=1
        ev.to_mesh_clear()
    if not windows or len(windows)>128 or len(faces)>1500000:raise ValueError('Unsupported model complexity or no glazing')
    tri=np.asarray(vertices,dtype=np.float32)[np.asarray(faces,dtype=np.int64)]
    bounds=[tri.min(axis=(0,1)).tolist(),tri.max(axis=(0,1)).tolist()]
    if np.max(np.abs(tri))>100 or max(w['area_m2'] for w in windows)>100:raise ValueError('Metre-scale generated geometry check failed')
    return BVHTree.FromPolygons(vertices,faces,all_triangles=True,epsilon=0),tri,windows,excluded,objects,bounds


def run(request):
    start=time.monotonic();scene=bpy.context.scene
    engine_hashes={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ('blender/mesh_solar_worker.py','app/solar_geometry.py')}
    if engine_hashes!=request.get('engine_hashes'):raise ValueError('Analysis engine changed after admission; recalculation required')
    actual=json.loads(scene.get('design_parameters','{}'))
    # Server has normalized legacy default fields; original saved values must agree.
    if any(request['parameters'].get(k)!=v for k,v in actual.items()) or not actual:raise ValueError('Saved scene design parameters mismatch')
    if abs(scene.unit_settings.scale_length-1)>1e-8:raise ValueError('Only metre-scale geometry supported')
    n=request['grid_n'];bvh,tri,windows,excluded,objects,bounds=extract(scene,n)
    sun=np.asarray(request['sun_vectors'],dtype=float);dni=np.asarray(request['dni'],dtype=float);months=np.asarray(request['months'])
    if len(dni)!=8760 or sun.shape!=(8760,3):raise ValueError('Expected complete 8760-hour TMY')
    total=np.zeros((3,8760));comparisons=[];window_rows=[];rays=0
    direction_vectors=[Vector(row) for row in sun]
    for wi,window in enumerate(windows):
        normal=np.asarray(window['normal']);incidence=sun@normal
        active=np.flatnonzero((sun[:,2]>0)&(incidence>1e-8)&(dni>0));blocked=np.zeros(8760)
        points=[Vector(row) for row in window['samples']]
        # Deterministic independent tests spread across all receiving panes/seasons.
        check_indices=set(active[np.linspace(0,len(active)-1,min(4,len(active)),dtype=int)].tolist()) if len(active) else set()
        for hour in active:
            if time.monotonic()-start>900:raise TimeoutError('Mesh solar worker exceeded 900 seconds')
            direction=direction_vectors[hour];hits=[bvh.ray_cast(point,direction,100)[0] is not None for point in points]
            blocked[hour]=sum(hits)/len(points);rays+=len(points)
            if hour in check_indices:
                for pi in (0,len(points)//2,len(points)-1):
                    independent=helpers['ray_triangle_hit'](window['samples'][pi],sun[hour],tri)
                    comparisons.append({'window_id':window['id'],'hour_index':int(hour),'point_index':pi,'bvh_hit':hits[pi],'numpy_hit':independent,'match':hits[pi]==independent})
        arrays=np.asarray(helpers['annual_window_energy'](dni,sun,normal,window['area_m2'],blocked));total+=arrays
        incident,shaded,arriving=map(float,arrays.sum(axis=1))
        window_rows.append({k:v for k,v in window.items() if k!='samples'}|{'sample_count':len(points),'incident_direct_kwh':incident,'blocked_direct_kwh':shaded,'arriving_direct_kwh':arriving,'blocked_pct':shaded/incident*100 if incident else None,'monthly_arriving_direct_kwh':[float(arrays[2,months==m].sum()) for m in range(1,13)]})
        write(Path(request['progress_path']),{'status':'running','completed_windows':wi+1,'total_windows':len(windows),'elapsed_seconds':round(time.monotonic()-start,1)})
    mismatch=sum(not c['match'] for c in comparisons)
    incident,shaded,arriving=map(float,total.sum(axis=1))
    by_floor=[]
    for floor in sorted({row['floor'] for row in window_rows}):
        rows=[row for row in window_rows if row['floor']==floor]
        by_floor.append({'floor':floor,**{key:sum(row[key] for row in rows) for key in ['area_m2','incident_direct_kwh','blocked_direct_kwh','arriving_direct_kwh']}})
    return {'status':'succeeded' if mismatch==0 else 'verification_failed','method':request['method'],'revision_id':request['revision_id'],'input_fingerprint':request['input_fingerprint'],'parameters':request['parameters'],'hashes':request['hashes'],'engine_hashes':engine_hashes,'weather':request['weather'],'grid_n':n,'hours':8760,'unit':'kWh/year at exterior glazing surface, before glass transmission','summary':{'window_count':len(windows),'window_area_m2':sum(w['area_m2'] for w in windows),'incident_direct_kwh':incident,'blocked_direct_kwh':shaded,'arriving_direct_kwh':arriving,'blocked_pct':shaded/incident*100 if incident else None},'windows':window_rows,'by_floor':by_floor,'monthly':[{'month':m,'incident_direct_kwh':float(total[0,months==m].sum()),'blocked_direct_kwh':float(total[1,months==m].sum()),'arriving_direct_kwh':float(total[2,months==m].sum())} for m in range(1,13)],'hourly':{'incident_direct_kwh':total[0].tolist(),'blocked_direct_kwh':total[1].tolist(),'arriving_direct_kwh':total[2].tolist()},'geometry':{'opaque_objects':objects,'triangles':len(tri),'bounds_m':bounds,'coordinate_system':'Blender world metres, X east, Y north, Z up','rotation':'Saved evaluated world matrices; no second azimuth rotation','excluded_transparent_objects':excluded,'opaque_policy':'All tagged non-glazing model meshes; named glazing/Glass materials/transmission materials excluded. Transparent surfaces assumed non-blocking; optical transmission not calculated.'},'verification':{'method':'Independent NumPy two-sided ray/triangle vs Blender BVH on selected identical rays','checked_rays':len(comparisons),'mismatches':mismatch,'passed':mismatch==0,'comparisons':comparisons,'grid_convergence_verified':False},'ray_count':rays,'elapsed_seconds':round(time.monotonic()-start,2),'external_api_calls':0,'hvac_effect_calculated':False,'limitations':['대전 TMY 관측점 태양 위치·직달일사 사용. 현장 실측·해당 연도 실제 기상 아님.','외측 유리면 도달 직달일사만 계산. 유리 투과율·SHGC·실내 일사·전체 냉난방 효과 미산정.','산란·반사·주변 건물·지형·사용자 수평 차폐각 미반영. 현재 리비전 자체 불투명 메시만 차폐물.','투명 지붕 스크린은 차폐물 제외. 실제 투과율 입력이 없어 완전 통과로 가정.','창면 균등 표본 근사. 독립 광선 교차 비교는 선택 표본 검사이며 창면 격자 수렴 증명이 아님.','기존 하지·동지 solar_by_floor 및 9변수 에너지 surrogate와 독립된 수치 결과.']}


if __name__=='__main__':
    source=Path(sys.argv[sys.argv.index('--')+1]);request=json.loads(source.read_text(encoding='utf8'));output=Path(request['output_path'])
    try:write(output,run(request))
    except Exception as exc:
        write(output,{'status':'failed','error_code':'mesh_solar_failed','error':str(exc)[:350]});raise
