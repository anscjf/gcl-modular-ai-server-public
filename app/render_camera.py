"""Pure camera geometry: Three Y-up ↔ Blender Z-up and perspective projection."""
import math


def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def norm(v):return math.sqrt(dot(v,v))
def unit(v):
    length=norm(v)
    if length<1e-12:raise ValueError('Degenerate camera direction')
    return tuple(x/length for x in v)
def to_blender(v):return (v[0],-v[2],v[1])
def to_three(v):return (v[0],v[2],-v[1])


def camera_frame(view,resolution=1280):
    def vector(key,bound):
        v=view[key]
        if not isinstance(v,(list,tuple)) or len(v)!=3 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or abs(x)>bound for x in v):raise ValueError('Invalid camera '+key)
        return tuple(float(x) for x in v)
    position=vector('position',500);target=vector('target',500);up=vector('up',2)
    direction=tuple(b-a for a,b in zip(position,target));distance=norm(direction)
    if not .5<=distance<=1000 or not .5<=norm(up)<=2:raise ValueError('Unsupported camera distance or up vector')
    forward=unit(direction);up=unit(up);right=cross(forward,up)
    if norm(right)<1e-5:raise ValueError('Camera up vector is parallel to its view direction')
    right=unit(right);corrected_up=unit(cross(right,forward));fov=view['fov_deg'];aspect=view['aspect']
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in (fov,aspect)) or not 10<=fov<=100 or not .5<=aspect<=3:raise ValueError('Unsupported vertical field of view or aspect ratio')
    if resolution not in (1280,1920):raise ValueError('Unsupported render width')
    height=round(resolution/aspect)
    if not 1<=height<=3840:raise ValueError('Render height limit exceeded')
    # Pixel aspect compensates integer height rounding, keeping camera NDC exact.
    pixel_ratio=aspect/(resolution/height)
    return {'position_m':to_blender(position),'target_m':to_blender(target),'right':to_blender(right),'up':to_blender(corrected_up),'back':to_blender(tuple(-x for x in forward)),
            'vertical_fov_deg':float(fov),'requested_aspect':float(aspect),'resolution':[resolution,height],'pixel_aspect':[max(1.,pixel_ratio),max(1.,1/pixel_ratio)],
            'sensor_height_mm':24.,'lens_mm':12./math.tan(math.radians(fov)/2),'projection':'perspective','coordinate_conversion':'Three (x,y,z) -> Blender (x,-z,y); no second model azimuth rotation'}


def project_point(point,view,coordinates='three'):
    """Independent normalized device XY; useful for deterministic projection tests."""
    frame=camera_frame(view)
    point=to_blender(point) if coordinates=='three' else point
    delta=tuple(x-y for x,y in zip(point,frame['position_m']));depth=-dot(delta,frame['back'])
    if depth<=0:raise ValueError('Point lies behind the camera')
    tangent=math.tan(math.radians(frame['vertical_fov_deg'])/2)
    return (dot(delta,frame['right'])/(depth*tangent*frame['requested_aspect']),dot(delta,frame['up'])/(depth*tangent),depth)
