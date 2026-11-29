"""Load only one source layout and discard library scenes before export."""
import bpy,gc


def load_layout(master,layout):
    name={'two':'A_TWO_MODULES','eight':'B_EIGHT_MODULES'}[layout]
    if name not in bpy.data.scenes:
        with bpy.data.libraries.load(str(master),link=False) as (source,target):
            if name not in source.scenes:raise ValueError('Source layout scene missing')
            target.scenes=[name]
    return bpy.data.scenes[name]


def retain_generated_scene(scene):
    # Copies keep their mesh/material datablocks alive. Remove only nonactive
    # scene owners, then purge truly unused data, never the retained model.
    keep=set(scene.objects)
    for prior in list(bpy.data.scenes):
        if prior==scene:continue
        for ob in list(prior.objects):
            if ob not in keep:bpy.data.objects.remove(ob,do_unlink=True)
        bpy.data.scenes.remove(prior)
    bpy.data.orphans_purge(do_local_ids=True,do_linked_ids=False,do_recursive=True)
    gc.collect()
