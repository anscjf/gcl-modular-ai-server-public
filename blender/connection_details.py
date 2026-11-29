"""Repeatable external-rib base detail for assembly coordination, assumed sizes only."""
import bpy,bmesh,json,math
from mathutils import Matrix,Vector

SPEC={'status':'assumed_for_coordination','plate_mm':[320,320,20],'hole_diameter_mm':22,'anchor_nominal_diameter_mm':16,'anchor_embedment_mm':180,'anchor_grid_mm':[220,220],'washer_mm':[32,18,3],'nut_across_flats_mm':24,'thread_geometry':'omitted','structural_capacity':'not_verified','post_end_cut_and_weld':'horizontal_seat_geometry_only; weld_unresolved'}

def ring_mesh(name, outer, inner, height, sides=24):
    vertices=[]
    for z in (-height/2,height/2):
        for radius in (outer,inner):
            vertices.extend((radius*math.cos(2*math.pi*i/sides),radius*math.sin(2*math.pi*i/sides),z) for i in range(sides))
    faces=[]
    for i in range(sides):
        j=(i+1)%sides
        faces += [(i,j,2*sides+j,2*sides+i),(sides+j,sides+i,3*sides+i,3*sides+j),(j,i,sides+i,sides+j),(2*sides+i,2*sides+j,3*sides+j,3*sides+i)]
    mesh=bpy.data.meshes.new(name);mesh.from_pydata(vertices,[],faces);mesh.update();return mesh

def box_mesh(name,x,y,z):
    bm=bmesh.new();bmesh.ops.create_cube(bm,size=1)
    for v in bm.verts:v.co.x*=x;v.co.y*=y;v.co.z*=z
    mesh=bpy.data.meshes.new(name);bm.to_mesh(mesh);bm.free();return mesh

def cylinder_mesh(name,radius,height):
    bm=bmesh.new();bmesh.ops.create_cone(bm,cap_ends=True,cap_tris=False,segments=24,radius1=radius,radius2=radius,depth=height)
    mesh=bpy.data.meshes.new(name);bm.to_mesh(mesh);bm.free();return mesh

def add_base_details(scene, objects, rotation, identifier):
    if any('RIB_BASE_' in ob.get('source_name','') for ob in objects):return []
    footings=[o for o in objects if o.get('source_name','').startswith('Independent_rib_footing')]
    if not footings:return []
    inverse=rotation.inverted()
    def bounds(ob):
        points=[inverse@ob.matrix_world@Vector(v) for v in ob.bound_box]
        return [(min(v[i] for v in points),max(v[i] for v in points)) for i in range(3)]
    footings.sort(key=lambda o:tuple(round(sum(q)/2,4) for q in bounds(o)))
    coll=bpy.data.collections.new('STUDIO_'+identifier[:8]+'_CONNECTION_DETAILS');scene.collection.children.link(coll)
    metal=bpy.data.materials.get('GYEOP_Assumed_galvanized_connection')
    if metal is None:
        metal=bpy.data.materials.new('GYEOP_Assumed_galvanized_connection')
    # Node display names are translated by Blender's Korean UI preferences.
    # Identify nodes by RNA type and repair a partially created material after a retry.
    metal.diffuse_color=(.43,.48,.5,1);metal.use_nodes=True
    bsdf=next((n for n in metal.node_tree.nodes if n.type=='BSDF_PRINCIPLED'),None)
    if bsdf is None:bsdf=metal.node_tree.nodes.new('ShaderNodeBsdfPrincipled')
    output=next((n for n in metal.node_tree.nodes if n.type=='OUTPUT_MATERIAL'),None)
    if output is None:output=metal.node_tree.nodes.new('ShaderNodeOutputMaterial')
    if not output.inputs['Surface'].is_linked:metal.node_tree.links.new(bsdf.outputs['BSDF'],output.inputs['Surface'])
    bsdf.inputs['Base Color'].default_value=(.43,.48,.5,1);bsdf.inputs['Metallic'].default_value=.65;bsdf.inputs['Roughness'].default_value=.38
    grout=bpy.data.materials.get('GYEOP_Assumed_grout')
    if grout is None:grout=bpy.data.materials.new('GYEOP_Assumed_grout');grout.diffuse_color=(.42,.42,.40,1)
    plate=box_mesh('RIB_BASE_Plate_320x320x20',.32,.32,.02)
    proto=bpy.data.objects.new('STUDIO_DETAIL_PLATE_TEMP',plate);coll.objects.link(proto)
    bm=bmesh.new()
    for x in (-.11,.11):
        for y in (-.11,.11):bmesh.ops.create_cone(bm,cap_ends=True,cap_tris=False,segments=24,radius1=.011,radius2=.011,depth=.06,matrix=Matrix.Translation((x,y,0)))
    cutter_mesh=bpy.data.meshes.new('STUDIO_DETAIL_HOLES_TEMP');bm.to_mesh(cutter_mesh);bm.free()
    cutter=bpy.data.objects.new('STUDIO_DETAIL_HOLES_TEMP',cutter_mesh);coll.objects.link(cutter)
    modifier=proto.modifiers.new('Four_22mm_assumed_anchor_holes','BOOLEAN');modifier.operation='DIFFERENCE';modifier.solver='EXACT';modifier.object=cutter
    bpy.context.view_layer.update();bpy.context.view_layer.objects.active=proto
    bpy.ops.object.modifier_apply(modifier=modifier.name);plate=proto.data
    bpy.data.objects.remove(cutter,do_unlink=True);bpy.data.meshes.remove(cutter_mesh)
    bpy.data.objects.remove(proto,do_unlink=True)
    washer=ring_mesh('RIB_BASE_Washer_32x18x3',.016,.009,.003)
    nut=ring_mesh('RIB_BASE_Assumed_M16_hex_nut',.024/math.sqrt(3),.009/math.cos(math.pi/6),.014,6)
    for mesh in (plate,washer,nut):mesh.materials.append(metal)
    added=[];rib_bounds=[(o,bounds(o)) for o in objects if o.get('source_name','').startswith('Angled_external_rib')]
    for i,footing in enumerate(footings,1):
        b=bounds(footing);x,y=[sum(q)/2 for q in b[:2]];top=b[2][1]
        nearby=[(ob,r) for ob,r in rib_bounds if abs(sum(r[0])/2-x)<.1 and abs(sum(r[1])/2-y)<.65 and r[2][0]>top]
        # Seat at measured lowest rib point. End cut and welding remain unresolved.
        rib_bottom=min((r[2][0] for _,r in nearby),default=top+.04)
        gap=max(.005,rib_bottom-top-.02);plate_bottom=top+gap;plate_top=plate_bottom+.02
        # Preserve the prism side planes while extending its lower end to a
        # horizontal seating plane. A geometric end cut, not a weld design.
        if nearby:
            lower=min(nearby,key=lambda pair:pair[1][2][0])[0]
            transform=inverse@lower.matrix_world;back=transform.inverted()
            axis=(transform.to_3x3()@Vector((0,0,1))).normalized()
            local_min=min(v.co.z for v in lower.data.vertices)
            if abs(axis.z)>.8:
                lower.data=lower.data.copy()
                for vertex in lower.data.vertices:
                    if abs(vertex.co.z-local_min)<1e-6:
                        point=transform@vertex.co;point+=axis*((plate_top-point.z)/axis.z);vertex.co=back@point
                lower.data.update();lower['post_base_seat']='horizontal_plane_assumed; weld_unresolved'
        rod_bottom=top-.18;rod_top=plate_top+.035
        rod=cylinder_mesh(f'RIB_BASE_Assumed_M16_anchor_{i:02d}',.008,rod_top-rod_bottom);rod.materials.append(metal)
        grout_mesh=box_mesh(f'RIB_BASE_Grout_{i:02d}',.34,.34,gap);grout_mesh.materials.append(grout)
        def add(kind,mesh,position):
            source=f'RIB_BASE_{i:02d}_{kind}';ob=bpy.data.objects.new('STUDIO_'+identifier[:8]+'_'+source,mesh);coll.objects.link(ob)
            ob.matrix_world=rotation@Matrix.Translation(position);ob['source_name']=source;ob['studio_layer']='joints';ob['studio_kind']='connection_detail';ob['assumed_specification']=json.dumps(SPEC);ob['assembly_id']=f'RIB_BASE_{i:02d}';ob['detail_role']=kind.split('_')[0];added.append(ob)
        add('Plate',plate,(x,y,plate_bottom+.01));add('Grout',grout_mesh,(x,y,top+gap/2))
        for j,(dx,dy) in enumerate([(-.11,-.11),(-.11,.11),(.11,-.11),(.11,.11)],1):
            add(f'Anchor_{j}',rod,(x+dx,y+dy,(rod_top+rod_bottom)/2))
            add(f'Washer_{j}',washer,(x+dx,y+dy,plate_top+.0015))
            add(f'Nut_{j}',nut,(x+dx,y+dy,plate_top+.003+.007))
    bpy.context.view_layer.update();scene['connection_detail_specification']=json.dumps(SPEC)
    return added
