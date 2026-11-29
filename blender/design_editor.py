"""Run once in Blender's Text Editor. Editable GCL modular AI scene parameters, no network."""
import bpy,json,math
from mathutils import Matrix

class GYEOP_OT_load(bpy.types.Operator):
    bl_idname='gyeop.load';bl_label='Load scene parameters'
    def execute(self,context):
        p=json.loads(context.scene.get('design_parameters','{}'))
        for attr,key,default in [('gyeop_projection','projection_m',.85),('gyeop_drop','drop_m',.1),('gyeop_azimuth','azimuth_deg',180),('gyeop_roof_slope','roof_slope_deg',9.62),('gyeop_porosity','porosity_pct',43.6)]:setattr(context.scene,attr,p.get(key,default))
        return {'FINISHED'}

class GYEOP_OT_apply(bpy.types.Operator):
    bl_idname='gyeop.apply';bl_label='Apply geometry';bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=context.scene
        if 'design_parameters' not in s:self.report({'ERROR'},'Open a generated GCL modular AI design scene first');return {'CANCELLED'}
        p=json.loads(s['design_parameters']);depth=6 if p['layout']=='two' else 12
        helper_name=s.get('envelope_editor_text')
        if not helper_name and (abs(s.gyeop_roof_slope-9.62)>1e-6 or abs(s.gyeop_porosity-43.6)>1e-6):
            self.report({'ERROR'},'Regenerate this legacy scene to enable roof / porosity editing.');return {'CANCELLED'}
        old=p['azimuth_deg'];new=s.gyeop_azimuth;rot=Matrix.Rotation(math.radians(old-new),4,'Z')
        for ob in s.objects:
            if not ob.get('studio_layer'):continue
            ob.matrix_world=rot@ob.matrix_world
            if ob.get('studio_kind')=='eave':
                sign=-1 if ob.get('face')=='S' else 1;floor=ob.get('floor',1)-1
                for j,v in enumerate(ob.data.vertices):
                    t=-1+2*(j//13)/24;q=(j%13)/12
                    v.co.y=sign*(depth/2+.48+(s.gyeop_projection-.48-.12*t*t)*q)
                    v.co.z=3.4+floor*3.3-s.gyeop_drop*q+.025*(1-t*t)*math.sin(q*math.pi)
                ob.data.update()
        p.update(azimuth_deg=new,projection_m=s.gyeop_projection,drop_m=s.gyeop_drop,roof_slope_deg=s.gyeop_roof_slope,porosity_pct=s.gyeop_porosity)
        if helper_name and bpy.data.texts.get(helper_name):
            scope={};exec(bpy.data.texts[helper_name].as_string(),scope);s['envelope_adjustments']=json.dumps(scope['apply_envelope'](list(s.objects),p))
        s['design_parameters']=json.dumps(p)
        if 'mesh_ray_check' in s:del s['mesh_ray_check']
        s['evaluation_status']='Geometry edited; rerun evaluation before using previous results.'
        s['model_quality_status']='stale_after_geometry_edit'
        s['quantity_status']='Regenerate quantities and drawings after geometry editing.'
        self.report({'INFO'},'Geometry updated. Previous evaluation invalidated.');return {'FINISHED'}

class GYEOP_PT_design(bpy.types.Panel):
    bl_label='GCL modular AI';bl_idname='GYEOP_PT_design';bl_space_type='VIEW_3D';bl_region_type='UI';bl_category='GCL'
    def draw(self,context):
        col=self.layout.column();p=json.loads(context.scene.get('design_parameters','{}'));col.label(text='Roof: '+p.get('roof_profile','stepped'));col.label(text='Facade: '+p.get('facade_pattern','triangular'));col.operator('gyeop.load');col.prop(context.scene,'gyeop_projection');col.prop(context.scene,'gyeop_drop');col.prop(context.scene,'gyeop_azimuth');col.prop(context.scene,'gyeop_roof_slope');col.prop(context.scene,'gyeop_porosity');col.operator('gyeop.apply');col.label(text='Re-evaluate after editing.',icon='INFO')

classes=[GYEOP_OT_load,GYEOP_OT_apply,GYEOP_PT_design]
def register():
    for cls in classes:
        previous=getattr(bpy.types,cls.__name__,None)
        if previous:bpy.utils.unregister_class(previous)
        bpy.utils.register_class(cls)
    bpy.types.Scene.gyeop_projection=bpy.props.FloatProperty(name='Projection (m)',default=.85,min=.65,max=1.4)
    bpy.types.Scene.gyeop_drop=bpy.props.FloatProperty(name='Drop (m)',default=.1,min=.05,max=.4)
    bpy.types.Scene.gyeop_azimuth=bpy.props.FloatProperty(name='Azimuth (deg)',default=180,min=90,max=270)
    bpy.types.Scene.gyeop_roof_slope=bpy.props.FloatProperty(name='Canopy slope (deg)',default=9.62,min=6,max=16)
    bpy.types.Scene.gyeop_porosity=bpy.props.FloatProperty(name='Opening ratio (%)',default=43.6,min=25,max=65)
    bpy.ops.gyeop.load()
if __name__=='__main__':register()
