"""Offline report cartography over archived WGS84 features."""
import json
from math import cos, radians

from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable

from api import geodata

ROAD = colors.HexColor('#ab8b68')
INK = colors.HexColor('#20362e')
GREEN = colors.HexColor('#25876a')
WATER = colors.HexColor('#b9d9e6')
PURPLE = colors.HexColor('#75479c')


def map_extent(study):
    sites = [s['coordinates'] for s in study.get('sites', [])]
    outlines = [p for a in study.get('areas', []) for p in a['geometry']['coordinates'][0]]
    points = sites + outlines
    if study.get('search_center'):
        points.append(study['search_center'])
    if not points:
        return None
    x, y = zip(*points)
    pad = (study.get('radius', 500) + 240) / 109000
    return [min(x)-pad, min(y)-pad, max(x)+pad, max(y)+pad]


def map_snapshot(db, study, imports):
    bounds = map_extent(study)
    if not bounds:
        return {}
    west, south, east, north = bounds
    features, sources, ids = [], [], set()
    for version in geodata.versions(db):
        permitted = ('odbl' in version['license'].casefold() if version['kind']=='osm'
                     else version.get('reuse_confirmed') is True)
        if not version['active'] or not permitted:
            continue
        layer = []
        for row in db.execute("""SELECT payload FROM geo_features
                WHERE version=? AND west<=? AND east>=? AND south<=? AND north>=? ORDER BY id LIMIT 6500""",
                              (version['version'], east, west, north, south)):
            feature = json.loads(row[0])
            if not {'roads', 'places', 'water', 'boundaries'}.intersection(feature['categories']):
                continue
            if feature['id'] in ids:
                continue
            ids.add(feature['id'])
            layer.append(feature)
        if layer:
            features.extend(layer)
            sources.append({k:version[k] for k in ('version','attribution','license','license_url','source_at')})
    industry = (study.get('assessment_profile') or {}).get('industry', study['sector'])
    points = []
    for source in imports:
        permitted = 'odbl' in source['license'].casefold() or source['license'] == 'Synthetic test data only'
        if not permitted or source['category'] not in {industry,'hospital','clinic'}:
            continue
        for point in source['points']:
            x, y = point['coordinates']
            if west <= x <= east and south <= y <= north:
                points.append({**point, 'source':source['source'], 'date':source['retrieved_at'],
                               'simulation':source['license'] == 'Synthetic test data only'})
    return dict(bounds=bounds, features=features, sources=sources, points=points)


def frame(bounds, width, height):
    west, south, east, north = bounds
    lon_m = 111195 * cos(radians((south+north)/2))
    lat_m = 111195
    scale = min(width / ((east-west)*lon_m), height / ((north-south)*lat_m))
    offset_x = (width-(east-west)*lon_m*scale)/2
    offset_y = (height-(north-south)*lat_m*scale)/2

    def project(point):
        return (offset_x+(point[0]-west)*lon_m*scale, offset_y+(point[1]-south)*lat_m*scale)
    return project, scale


class ReportMap(Flowable):
    def __init__(self, study, snapshot, pins, width=490, height=430):
        super().__init__()
        self.width, self.height = width, height
        self.data = snapshot
        self.study = study
        self.pins = pins

    def draw(self):
        w, h = self.width, self.height
        project, scale = frame(self.data['bounds'], w, h)
        d = Drawing(w, h)
        d.add(Rect(0,0,w,h,fillColor=colors.HexColor('#f5f5ec'),strokeColor=None))

        def xy(points):
            return [value for point in points for value in project(point)]

        labels = []
        for f in self.data.get('features', []):
            g, tags, categories = f['geometry'], f['tags'], f['categories']
            coords, kind = g['coordinates'], g['type']
            if 'water' in categories and kind in ('Polygon','MultiPolygon'):
                for poly in ([coords] if kind=='Polygon' else coords):
                    d.add(Polygon(xy(poly[0]),fillColor=WATER,strokeColor=None))
            if {'roads','boundaries'}.intersection(categories) and kind in ('LineString','MultiLineString'):
                for line in ([coords] if kind=='LineString' else coords):
                    major = tags.get('highway') in ('trunk','primary','secondary','tertiary')
                    d.add(PolyLine(xy(line),strokeWidth=1.45 if major else .55,
                                   strokeColor=ROAD if major else colors.HexColor('#c8beaa')))
                    if major and (tags.get('name') or tags.get('ref')):
                        mid = line[len(line)//2]
                        labels.append((mid,tags.get('name') or tags['ref'],7))
            if 'places' in categories and kind=='Point' and tags.get('name'):
                labels.insert(0,(coords,tags['name'],11 if tags.get('place') == 'town' else 8))
        for area in self.study.get('areas', []):
            shape = Polygon(xy(area['geometry']['coordinates'][0]),strokeColor=GREEN,strokeWidth=1.4,
                            fillColor=colors.Color(.18,.56,.37,alpha=.13))
            d.add(shape)
        used = [(w-40,h-58,w,h)]
        points = self.data.get('points', [])
        point_positions = [project(p['coordinates']) for p in points]
        for p, (x,y) in zip(points, point_positions):
            hospital = p['category'] in ('hospital','clinic')
            d.add(Circle(x,y,3.5,fillColor=GREEN if hospital else ROAD,strokeColor=colors.white))
            if hospital:
                labels.insert(0,(p['coordinates'],p['name'],8))
            used.append((x-5,y-5,x+5,y+5))
        for pin, site, simulated in self.pins:
            x,y = project(site['coordinates'])
            d.add(Circle(x,y,self.study.get('radius',500)*scale,strokeColor=PURPLE,
                         strokeDashArray=[2,3],strokeWidth=.9,fillColor=None))
            pin_x, pin_y = x,y
            if any((px-x)**2+(py-y)**2<15**2 for px,py in point_positions):
                pin_x, pin_y = (x+15 if x+75<w else x-15), y-15
                d.add(Line(x,y,pin_x,pin_y,strokeColor=PURPLE,strokeWidth=1))
                d.add(Circle(x,y,2,fillColor=PURPLE,strokeColor=None))
            d.add(Circle(pin_x,pin_y,8,fillColor=PURPLE,strokeColor=colors.white))
            d.add(String(pin_x,pin_y-3,pin,textAnchor='middle',fontName='Helvetica-Bold',fontSize=8,fillColor=colors.white))
            used.append((pin_x-10,pin_y-10,pin_x+10,pin_y+10))
            if simulated:
                label_x = pin_x+11 if pin_x+66 < w else pin_x-66
                d.add(String(label_x,pin_y-3,'SIMULATED',fontName='Helvetica-Bold',fontSize=7,fillColor=PURPLE))
                used.append((label_x,pin_y-5,label_x+53,pin_y+7))
        seen = set()
        for point, label, size in labels:
            if label in seen:
                continue
            px,py = project(point)
            label = label[:45]
            tw = stringWidth(label,'Helvetica-Bold',size)
            for x,y in ((px+7,py+6),(px-tw-7,py+6),(px+7,py-12),(px-tw-7,py-12)):
                if not (8<=x and x+tw<w-17 and 35<y<h-16):
                    continue
                if any(x<r and x+tw>l and y-3<t and y+size>b for l,b,r,t in used):
                    continue
                d.add(Rect(x-2,y-2,tw+4,size+3,fillColor=colors.Color(1,1,1,alpha=.82),strokeColor=None))
                d.add(String(x,y,label,fontSize=size,fontName='Helvetica-Bold',fillColor=INK))
                used.append((x-3,y-3,x+tw+3,y+size+3))
                seen.add(label)
                break
        d.add(Rect(w-37,h-55,26,43,fillColor=colors.white,strokeColor=None))
        d.add(String(w-24,h-23,'N',textAnchor='middle',fontName='Helvetica-Bold',fontSize=10,fillColor=INK))
        d.add(Polygon([w-24,h-27,w-29,h-44,w-24,h-40,w-19,h-44],fillColor=INK,strokeColor=None))
        metres = min((100,250,500,1000,2000,5000),key=lambda tick:abs(tick*scale-76))
        span = metres*scale
        d.add(Rect(10,8,span+18,23,fillColor=colors.white,strokeColor=None))
        d.add(Line(18,15,18+span,15,strokeColor=INK,strokeWidth=2))
        for x in (18,18+span):
            d.add(Line(x,12,x,18,strokeColor=INK))
        d.add(String(18,21,f'{metres:,} m',fontSize=8,fillColor=INK))
        c = self.canv
        c.saveState()
        path = c.beginPath()
        path.rect(0,0,w,h)
        c.clipPath(path,stroke=0,fill=0)
        renderPDF.draw(d,c,0,0)
        c.restoreState()
