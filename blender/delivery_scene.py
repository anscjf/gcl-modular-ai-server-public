"""Persist a self-contained render setup in customer copies, after geometry export."""
import bpy,json,runpy
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def prepare_delivery_scene(scene,parameters):
    # Reuse the service's neutral original-material preset; no generated mesh
    # edits, no PNG render and no disk writes occur in this helper.
    scope=runpy.run_path(str(ROOT/'blender/render_job_worker.py'))
    before={ob.as_pointer() for ob in scene.objects}
    settings=scope['configure'](scene,{'parameters':parameters,'camera':'hero','lighting':'day','skin_finish':'original','resolution':1280,'view':None})
    group=bpy.data.collections.new(scene.name+'_RENDER_SETUP')
    scene.collection.children.link(group)
    for ob in list(scene.objects):
        if ob.as_pointer() in before and ob is not scene.camera:continue
        if ob.get('source_name'):raise ValueError('Model member in delivery presentation setup')
        # Lights and the backdrop never enter the GLB, schedules or drawings.
        if ob is not scene.camera:ob['presentation_only']=True
        group.objects.link(ob)
        for collection in list(ob.users_collection):
            if collection!=group:collection.objects.unlink(ob)
    group['purpose']='Camera, neutral studio lights and backdrop; not building components'
    scene.render.filepath='//render.png'
    scene['delivery_render_setup']=json.dumps({
        'version':1,'preset':'hero/day/original','settings':settings,
        'note':'Ready for local F12 rendering. Visual lighting assumptions, not site solar analysis. No external files or scripts required for F12.'
    })
    return {'preset':'hero/day/original','settings':settings,'collection':group.name,'ready_for_local_render':True}
