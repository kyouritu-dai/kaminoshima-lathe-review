"""Pick a displayed polyline pose; never change NC or interference analysis."""
from dataclasses import dataclass
import math
from shapely import STRtree
from shapely.geometry import LineString,box

@dataclass(frozen=True)
class Hit:
    segment:int
    fraction:float
    point:tuple
    distance:float

class TrajectoryIndex:
    def __init__(self,segments):
        self.segments=segments
        self.tree=STRtree([LineString(s.points) for s in segments])

    def hits(self,point,tolerance,allowed=lambda index:True):
        if not math.isfinite(tolerance) or tolerance<=0:return []
        z,r=point;results=[]
        for raw in self.tree.query(box(z-tolerance,r-tolerance,z+tolerance,r+tolerance)):
            i=int(raw)
            if not allowed(i):continue
            points=self.segments[i].points;best=None
            for edge,(a,b) in enumerate(zip(points,points[1:])):
                dz,dr=b[0]-a[0],b[1]-a[1];length2=dz*dz+dr*dr
                t=max(0.,min(1.,((z-a[0])*dz+(r-a[1])*dr)/length2)) if length2 else 0.
                q=(a[0]+t*dz,a[1]+t*dr);distance=math.hypot(q[0]-z,q[1]-r)
                if distance<=tolerance and (best is None or distance<best.distance):
                    best=Hit(i,(edge+t)/(len(points)-1),q,distance)
            if best is not None:results.append(best)
        # Stabilize coincident forward/reverse paths against projection roundoff.
        # This is a sub-pixel picking tie only, never a machining tolerance.
        return sorted(results,key=lambda h:(round(h.distance/tolerance,9),h.segment))
