"""Evaluated-mesh deliverables. Runs inside Blender; no external dependencies.

Quantities describe model geometry, not purchasable material quantities. CAD
views are wireframe projections, not construction documents or hidden-line views.
"""
import bpy, bmesh, csv, hashlib, html, json, math, re, uuid, runpy
from pathlib import Path
measure_quantity=runpy.run_path(str(Path(__file__).with_name('quantity_measurements.py')))['measure']
from collections import Counter, defaultdict
from mathutils import Matrix, Vector

NAMESPACE = uuid.UUID('0b7d5390-df62-42d0-81c4-051ac35bc1eb')
LAYERS = {'structure':'주 구조체','shell':'외벽·창호','frame':'외부 골조','skin':'차양·외피','roof':'상부 차양','joints':'접합부','services':'설비','base':'기초·부지','stairs':'계단'}

def family(name):
    return re.sub(r'^RIB_BASE_\d+_(Plate|Grout|Anchor|Washer|Nut)(?:_\d+)?$',r'RIB_BASE_\1',re.sub(r'\.\d+$', '', name))

def classify(name, layer):
    n=name.lower()
    for words, value in [(('aligned_post','frame_post'),'column'),(('beam','purlin'),'beam'),(('tie','link','pad'),'connection'),(('insulation',),'insulation'),(('glass','glazing'),'glazing'),(('duct','supply','return','riser'),'duct'),(('eave','sunshade','scoop','fin'),'shading'),(('footing',),'footing'),(('floor',),'floor')]:
        if any(w in n for w in words):return value
    return layer

def _dxf(lines, path):
    # AC1015, millimetres. Layer names ASCII for broad CAD interoperability.
    out=['0','SECTION','2','HEADER','9','$ACADVER','1','AC1015','9','$INSUNITS','70','4','9','$MEASUREMENT','70','1','0','ENDSEC','0','SECTION','2','TABLES','0','TABLE','2','LTYPE','70','1','0','LTYPE','100','AcDbSymbolTableRecord','100','AcDbLinetypeTableRecord','2','CONTINUOUS','70','0','3','Solid line','72','65','73','0','40','0','0','ENDTAB','0','TABLE','2','LAYER','70',str(len(LAYERS)+1)]
    for layer in ['0',*LAYERS]:
        out += ['0','LAYER','100','AcDbSymbolTableRecord','100','AcDbLayerTableRecord','2',layer,'70','0','62','7','6','CONTINUOUS']
    out += ['0','ENDTAB','0','ENDSEC','0','SECTION','2','BLOCKS','0','ENDSEC','0','SECTION','2','ENTITIES']
    for layer,a,b in lines:
        out += ['0','LINE','100','AcDbEntity','8',layer,'100','AcDbLine','10',f'{a[0]*1000:.3f}','20',f'{a[1]*1000:.3f}','30','0','11',f'{b[0]*1000:.3f}','21',f'{b[1]*1000:.3f}','31','0']
    out += ['0','ENDSEC','0','EOF'];path.write_text('\n'.join(out)+'\n',encoding='ascii')

def _svg(lines, path, title, p, depth):
    # Views remain in building coordinates; true-north azimuth recorded separately.
    pts=[pt for _,a,b in lines for pt in (a,b)]
    xmin=min(q[0] for q in pts); xmax=max(q[0] for q in pts); ymin=min(q[1] for q in pts); ymax=max(q[1] for q in pts)
    scale=min(1060/(xmax-xmin),650/(ymax-ymin)); ox=60-xmin*scale; oy=120+ymax*scale
    colors={'structure':'#313e48','frame':'#4a5963','shell':'#7e8c91','skin':'#a87456','roof':'#939d9e','joints':'#394958','services':'#4d8581','base':'#bec4c3','stairs':'#747d80'}
    content=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1180 900"><rect width="1180" height="900" fill="white"/>',f'<text x="48" y="47" font-family="sans-serif" font-size="25">{title}</text>',f'<text x="48" y="76" font-family="sans-serif" font-size="13">GCL modular AI · {p["layout"]} · 방위각 {p["azimuth_deg"]}° · 치수 m / CAD mm</text>']
    for layer in LAYERS:
        content.append(f'<g id="{layer}" fill="none" stroke="{colors[layer]}" stroke-width="0.65">')
        for kind,a,b in lines:
            if kind==layer:content.append(f'<path d="M{ox+a[0]*scale:.2f},{oy-a[1]*scale:.2f}L{ox+b[0]*scale:.2f},{oy-b[1]*scale:.2f}"/>')
        content.append('</g>')
    content += ['<line x1="48" y1="812" x2="1132" y2="812" stroke="#bbb"/>',f'<text x="48" y="840" font-family="sans-serif" font-size="14">모듈 외곽 12.00 × {depth:.2f} m · 처마 돌출 {p["projection_m"]:.2f} m · 처마 낙차 {p["drop_m"]:.2f} m</text>','<text x="48" y="867" font-family="sans-serif" font-size="12">평가 메쉬 투영선 · 가려진 선 포함 · 시공·제작 및 구조 안전 검증용 도면 아님</text></svg>']
    path.write_text(''.join(content),encoding='utf8')

def clean_detail_meshes(scene, objects):
    """Weld known detail meshes in local coordinates, then verify world output.

    Blender mesh coordinates are float32. Translating a detail to ~8 m before
    welding and inverse-transforming it quantizes coordinates by ~0.5 microns:
    larger than the 0.1-micron weld tolerance. This formerly reintroduced thin
    faces. Keep the evaluated local coordinates; never round-trip translation.
    Source datablocks and every non-detail object remain untouched.
    """
    bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get();repairs=[]
    def metrics(local,world):
        bm=local.copy();bm.transform(world);bm.normal_update()
        values={'area':sum(f.calc_area() for f in bm.faces),
                'bad':sum(f.calc_area()<1e-12 for f in bm.faces),
                'bounds':[(min(v.co[i] for v in bm.verts),max(v.co[i] for v in bm.verts)) for i in range(3)],
                'closed':all(e.is_manifold for e in bm.edges)}
        bm.free();return values
    for ob in objects:
        name=ob.get('source_name','')
        if ob.type!='MESH' or not(name.startswith('Fan_grille') or name.startswith('ERV_access_panel')):continue
        ev=ob.evaluated_get(dg);mesh=ev.to_mesh();bm=bmesh.new();bm.from_mesh(mesh)
        if not bm.verts:bm.free();ev.to_mesh_clear();continue
        before=metrics(bm,ob.matrix_world);local_bad=sum(f.calc_area()<1e-12 for f in bm.faces)
        if not before['bad'] and not local_bad:bm.free();ev.to_mesh_clear();continue
        count=len(bm.verts);face_count=len(bm.faces)
        # Frobenius norm bounds every directional stretch, including shear.
        stretch=math.sqrt(sum(float(x)**2 for row in ob.matrix_world.to_3x3() for x in row))
        tolerance=1e-7/max(stretch,1e-12)
        bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=tolerance)
        bmesh.ops.dissolve_degenerate(bm,edges=list(bm.edges),dist=tolerance)
        bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        if not bm.verts or not bm.faces:bm.free();ev.to_mesh_clear();continue
        after=metrics(bm,ob.matrix_world)
        bounds_delta=max(abs(a-b) for x,y in zip(before['bounds'],after['bounds']) for a,b in zip(x,y))
        area_delta=abs(after['area']-before['area'])
        accepted=(after['bad']==0 and bounds_delta<1e-6 and area_delta<max(1e-6,before['area']*1e-5)
                  and (not before['closed'] or after['closed']))
        if accepted:
            new=bpy.data.meshes.new(ob.name+'_CLEAN');bm.to_mesh(new)
            for mat in ob.data.materials:new.materials.append(mat)
            # Verify the exact stored float32 local mesh before installing it.
            check=bmesh.new();check.from_mesh(new);stored=metrics(check,ob.matrix_world);check.free()
            if stored['bad']==0:
                ob.data=new;ob.modifiers.clear();ob['geometry_repair']='local_coincident_vertices_and_zero_area_edges'
                repairs.append({'name':name,'method':'evaluated_local_coordinates_no_translation_roundtrip',
                                'merged_vertices':count-len(bm.verts),'removed_faces':face_count-len(bm.faces),
                                'degenerate_faces_before':before['bad'],'local_degenerate_faces_before':local_bad,
                                'degenerate_faces_after':stored['bad'],'world_weld_tolerance_m':1e-7,
                                'bounds_tolerance_m':1e-6,'bounds_change_m':bounds_delta,
                                'area_change_m2':area_delta,'closed_before':before['closed'],'closed_after':stored['closed']})
            else:bpy.data.meshes.remove(new)
        bm.free();ev.to_mesh_clear()
    bpy.context.view_layer.update();scene['mesh_repairs']=json.dumps(repairs)
    return repairs

def export_quality(scene, objects, target, parameters, catalog):
    scene.unit_settings.system='METRIC';scene.unit_settings.scale_length=1
    bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get()
    unrotate=Matrix.Rotation(math.radians(parameters['azimuth_deg']-180),4,'Z')
    rows=[]; issues=[];plan=[];front=[];edge_seen={'plan':set(),'front':set()}
    for ob in objects:
        if ob.type!='MESH':continue
        name=ob.get('source_name',ob.name);layer=ob.get('studio_layer','shell');uid=str(uuid.uuid5(NAMESPACE,parameters['layout']+'/'+name))
        ob['component_id']=uid;ob['component_class']=classify(name,layer);ob['design_stage']='coordination';ob['specification_status']='assumed_for_coordination' if ob.get('assumed_specification') else 'unverified';ob['quantity_basis']='evaluated_mesh'
        ev=ob.evaluated_get(dg);mesh=ev.to_mesh();bm=bmesh.new();bm.from_mesh(mesh)
        world=ob.matrix_world; local=unrotate@world
        bm.transform(world);bm.normal_update()
        points=[local@v.co for v in mesh.vertices]; wp=[world@v.co for v in mesh.vertices]
        finite=all(math.isfinite(c) for v in wp for c in v)
        if not points or not finite:issues.append({'rule':'valid_geometry','severity':'error','component_id':uid,'name':name,'message':'비어 있거나 유효하지 않은 좌표'});bm.free();ev.to_mesh_clear();continue
        minimum=[min(v[i] for v in points) for i in range(3)];maximum=[max(v[i] for v in points) for i in range(3)]
        dims=[maximum[i]-minimum[i] for i in range(3)];closed=all(e.is_manifold for e in bm.edges)
        volume=abs(bm.calc_volume(signed=True)) if closed else None
        area=sum(f.calc_area() for f in bm.faces);degenerate=sum(f.calc_area()<1e-12 for f in bm.faces)
        if degenerate:issues.append({'rule':'degenerate_faces','severity':'warning','component_id':uid,'name':name,'count':degenerate,'message':'면적 0에 가까운 면 존재'})
        row={'component_id':uid,'name':name,'family':family(name),'layer':layer,'class':ob['component_class'],'floor':ob.get('floor') or max(1,min(catalog['floors'],int((minimum[2]-.3)/3.3)+1)), 'x_m':round((minimum[0]+maximum[0])/2,5),'y_m':round((minimum[1]+maximum[1])/2,5),'z_m':round((minimum[2]+maximum[2])/2,5),'bbox_x_m':round(dims[0],5),'bbox_y_m':round(dims[1],5),'bbox_z_m':round(dims[2],5),'mesh_area_m2':round(area,5),'mesh_volume_m3':round(volume,6) if volume is not None else None,'closed_mesh':closed,'vertices':len(mesh.vertices),'faces':len(mesh.polygons),'material':'; '.join(m.name for m in ob.data.materials if m),'specification_status':'assumed_for_coordination' if ob.get('assumed_specification') else 'unverified','assembly_id':ob.get('assembly_id',''),'detail_role':ob.get('detail_role',''),'assumed_specification':ob.get('assumed_specification','')}
        row.update(measure_quantity(ob))
        rows.append(row)
        # Shared module boundaries may have structural connections but no outer skin.
        if layer=='skin' and abs(row['x_m'])<5.9 and abs(row['y_m'])<catalog['depth']/2-.1:
            issues.append({'rule':'internal_skin','severity':'error','component_id':uid,'name':name,'message':'공유 접합면 안쪽 외피 배치 의심'})
        # Feature edges only: retain true creases / boundaries, omit coplanar tessellation.
        for e in bm.edges:
            if len(e.link_faces)==2 and e.calc_face_angle(0)<.15:continue
            a,b=[unrotate@v.co for v in e.verts]
            for label,axes,output in [('plan',(0,1),plan),('front',(0,2),front)]:
                pa=tuple(round(a[i],5) for i in axes);pb=tuple(round(b[i],5) for i in axes)
                if pa==pb:continue
                key=(layer,*sorted((pa,pb)))
                if key not in edge_seen[label]:edge_seen[label].add(key);output.append((layer,pa,pb))
        bm.free();ev.to_mesh_clear()
    grouped=defaultdict(lambda:{'count':0,'mesh_area_m2':0.,'closed_mesh_volume_m3':0.,'open_mesh_count':0})
    for r in rows:
        key=(r['family'],r['layer'],r['bbox_x_m'],r['bbox_y_m'],r['bbox_z_m']);g=grouped[key];g['count']+=1;g['mesh_area_m2']+=r['mesh_area_m2'];g['closed_mesh_volume_m3']+=r['mesh_volume_m3'] or 0;g['open_mesh_count']+=not r['closed_mesh']
    schedule=[dict(zip(('family','layer','bbox_x_m','bbox_y_m','bbox_z_m'),key),**{k:round(v,5) if isinstance(v,float) else v for k,v in values.items()}) for key,values in sorted(grouped.items())]
    for filename,data in [('components.csv',rows),('quantities.csv',schedule)]:
        with (target/filename).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(data[0]));writer.writeheader();writer.writerows(data)
    required=['80mm_exterior_insulation','Thermal_break_pad','ERV_EA_discharge','ERV_OA_intake']
    families=set(r['family'] for r in rows)
    for required_name in required:
        if required_name not in families:issues.append({'rule':'required_component','severity':'warning','name':required_name,'message':'설계 검토 필수 부품 누락'})
    checks=[{'id':'component_identity','label':'부재 식별자','status':'pass' if len({r['component_id'] for r in rows})==len(rows) else 'fail','detail':f'{len(rows)}개 고유 ID'}, {'id':'internal_skin','label':'공유 접합면 외피','status':'fail' if any(x['rule']=='internal_skin' for x in issues) else 'pass','detail':'외피 중심점과 모듈 외곽 비교'}, {'id':'geometry','label':'메쉬 유효성','status':'fail' if any(x['rule']=='valid_geometry' for x in issues) else ('review' if any(x['rule']=='degenerate_faces' for x in issues) else 'pass'),'detail':'빈 메쉬·유한 좌표·퇴화면 검사'}, {'id':'specification','label':'제작 사양','status':'review','detail':'강종·판두께·체결재·용접·제작공차 미확정'}, {'id':'engineering','label':'구조·결로 성능','status':'review','detail':'구조계산·열교해석·방재 및 법규 검토 필요'}]
    report={'schema_version':'1.1','stage':'설계 조정용 모델','envelope_adjustments':json.loads(scene.get('envelope_adjustments','{}')),'profile_geometry':json.loads(scene.get('profile_geometry','{}')),'parameters':parameters,'components':len(rows),'layer_counts':dict(Counter(r['layer'] for r in rows)),'closed_meshes':sum(r['closed_mesh'] for r in rows),'open_meshes':sum(not r['closed_mesh'] for r in rows),'checks':checks,'issues':issues,'repairs':json.loads(scene.get('mesh_repairs','[]')),'connection_detail_specification':json.loads(scene.get('connection_detail_specification','{}')),'quantity_basis':'변경 후 평가 메쉬의 형상량. 부재는 중공 단면·개구·철근·체결 상세 확정 전이므로 발주 물량·중량으로 사용 불가.','drawing_basis':'건물 좌표계의 평가 메쉬 평면·정면 투영선. 가려진 선 포함. CAD 단위 mm.','limitations':['구조 내력 및 접합부 안전 검증 제외','개별 부품 사이 간섭·공차 검사 제외','레이어 존재 여부만 검사하며 단열·기밀 연속성 성능 보증 제외','접합면 외피 검사는 중심점 기반으로 경계 교차 형상 일부 누락 가능'],'schedule':schedule}
    (target/'model-quality.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    for lines,stem,title in [(plan,'plan','평면 투영'),(front,'elevation','정면 투영')]:
        _dxf(lines,target/(stem+'.dxf'));_svg(lines,target/(stem+'.svg'),title,parameters,catalog['depth'])
    scene['model_quality_status']='coordination_review_required';scene['model_quality_components']=len(rows)
    return report
