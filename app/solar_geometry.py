"""Independent, SI-metre ray/triangle reference and rectangular-pane sampling."""
import numpy as np


def rectangle_samples(vertices, normal, grid_n):
    points=np.asarray(vertices,dtype=float);normal=np.asarray(normal,dtype=float)
    normal=normal/np.linalg.norm(normal);center=points.mean(axis=0)
    if not np.isfinite(points).all() or np.max(np.abs((points-center)@normal))>1e-5:
        raise ValueError('Window surface is not a finite plane')
    vertical=np.array([0.,0.,1.]);horizontal=np.cross(vertical,normal)
    if np.linalg.norm(horizontal)<.99:raise ValueError('Only vertical rectangular glazing is supported')
    horizontal/=np.linalg.norm(horizontal);vertical=np.cross(normal,horizontal)
    uv=np.column_stack([(points-center)@horizontal,(points-center)@vertical]);lo=uv.min(axis=0);hi=uv.max(axis=0)
    if min(hi-lo)<.05:raise ValueError('Invalid glazing dimensions')
    # No bounding-box area substitution for a non-rectangular pane.
    corners=np.array([[lo[0],lo[1]],[hi[0],lo[1]],[hi[0],hi[1]],[lo[0],hi[1]]])
    if any(np.min(np.linalg.norm(uv-c,axis=1))>1e-5 for c in corners):
        raise ValueError('Glazing surface is not rectangular')
    fractions=(np.arange(grid_n)+.5)/grid_n
    samples=np.array([center+horizontal*(lo[0]+u*(hi[0]-lo[0]))+vertical*(lo[1]+v*(hi[1]-lo[1])) for u in fractions for v in fractions])
    return samples,float(np.prod(hi-lo)),center


def ray_triangle_hit(origin,direction,triangles,max_distance=100.,epsilon=1e-8):
    """Two-sided Moller-Trumbore reference; no BVH/library intersection dependency."""
    tri=np.asarray(triangles,dtype=float);origin=np.asarray(origin,dtype=float);direction=np.asarray(direction,dtype=float)
    if len(tri)==0:return False
    # Broad-phase ray segment AABB; useful for comparison on a complete model.
    end=origin+direction*max_distance;mask=np.all(tri.max(axis=1)>=np.minimum(origin,end)-epsilon,axis=1)&np.all(tri.min(axis=1)<=np.maximum(origin,end)+epsilon,axis=1)
    tri=tri[mask]
    if not len(tri):return False
    e1=tri[:,1]-tri[:,0];e2=tri[:,2]-tri[:,0];h=np.cross(direction,e2);a=np.einsum('ij,ij->i',e1,h)
    good=np.abs(a)>epsilon
    inv=np.divide(1.,a,out=np.zeros_like(a),where=good);s=origin-tri[:,0]
    u=inv*np.einsum('ij,ij->i',s,h);q=np.cross(s,e1);v=inv*(q@direction);t=inv*np.einsum('ij,ij->i',e2,q)
    return bool(np.any(good&(u>=-epsilon)&(v>=-epsilon)&(u+v<=1+epsilon)&(t>epsilon)&(t<max_distance)))


def annual_window_energy(dni,sun_vectors,normal,area_m2,blocked_fraction):
    """Hourly EPW irradiance W/m2 × one hour → kWh. No SHGC/HVAC multiplier."""
    dni=np.asarray(dni,dtype=float);sun=np.asarray(sun_vectors,dtype=float);blocked=np.asarray(blocked_fraction,dtype=float)
    if len(dni)!=len(sun) or len(dni)!=len(blocked) or not np.isfinite(dni).all() or not np.isfinite(blocked).all():raise ValueError('Invalid hourly arrays')
    if np.any(dni<0) or np.any((blocked<0)|(blocked>1)) or area_m2<=0:raise ValueError('Invalid irradiance, area or blocked fraction')
    incidence=np.maximum(0,sun@np.asarray(normal));incidence=np.where(sun[:,2]>0,incidence,0)
    incident=dni*incidence*area_m2/1000
    return incident,incident*blocked,incident*(1-blocked)
