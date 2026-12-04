"""Small, bounded polygon helpers for manually curated discovery areas."""
def point_in_polygon(point, geometry):
    x,y=point
    ring=geometry['coordinates'][0]
    inside=False
    for a,b in zip(ring,ring[1:]):
        cross=(x-a[0])*(b[1]-a[1])-(y-a[1])*(b[0]-a[0])
        if abs(cross)<1e-10 and min(a[0],b[0])<=x<=max(a[0],b[0]) and min(a[1],b[1])<=y<=max(a[1],b[1]): return True
        if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:inside=not inside
    return inside


def validate_polygon(value):
    def orient(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def on(a,b,c):return abs(orient(a,b,c))<1e-12 and min(a[0],b[0])<=c[0]<=max(a[0],b[0]) and min(a[1],b[1])<=c[1]<=max(a[1],b[1])
    def intersects(a,b,c,d):
        o=[orient(a,b,c),orient(a,b,d),orient(c,d,a),orient(c,d,b)]
        return o[0]*o[1]<0 and o[2]*o[3]<0 or on(a,b,c) or on(a,b,d) or on(c,d,a) or on(c,d,b)
    try:
        if value['type']!='Polygon' or len(value['coordinates'])!=1:raise ValueError()
        ring=value['coordinates'][0]
        if not 4<=len(ring)<=201 or ring[0]!=ring[-1]:raise ValueError()
        for p in ring:
            if len(p)!=2 or not (79<=p[0]<=82.5 and 5.8<=p[1]<=10):raise ValueError()
        if len({tuple(p) for p in ring[:-1]})!=len(ring)-1:raise ValueError()
        if abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(ring,ring[1:])))<1e-10:raise ValueError()
        segments=list(zip(ring,ring[1:]))
        for i,(a,b) in enumerate(segments):
            for j,(c,d) in enumerate(segments):
                if j<=i+1 or i==0 and j==len(segments)-1:continue
                if intersects(a,b,c,d):raise ValueError()
    except (KeyError,TypeError,IndexError,ValueError):
        raise ValueError('Use one valid, closed, non-intersecting Sri Lankan GeoJSON Polygon ring with 3–200 vertices')
    return value
