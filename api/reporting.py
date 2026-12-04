"""BranchGap client PDF templates. Measurements remain separate from suitability."""
import io
import re
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from api.report_maps import ReportMap, map_extent

VERSION = 'client-report-v2'
TITLES = {'preliminary':'Preliminary Market Screening Report', 'detailed':'Detailed Site Comparison Report'}
GREEN = colors.HexColor('#17644c')
INK = colors.HexColor('#20362e')
PALE = colors.HexColor('#ecf4ee')
SIM = 'SIMULATED'
MARK = 'DEMONSTRATION — SYNTHETIC DATA — NOT FOR CUSTOMER USE'
OUTCOME = 'Preliminary comparative findings — final suitability not established.'
ACTIVITY = re.compile(r'\b([\d,]+) pedestrians?\s*/\s*(\d+) minutes?\b', re.I)


def money(value):
    return f'LKR {value:,.0f}' if value is not None else 'Unavailable'


def metric_label(key):
    return {'customer_activity':'Pedestrian activity', 'parking_loading':'Customer parking',
            'road_access':'Road access', 'visibility_frontage':'Visibility and frontage',
            'utility_capacity':'Utilities'}.get(key, key.replace('_',' ').capitalize())


def applicable_metrics(result, profile):
    scope = {criterion['id']:criterion['scope'] for criterion in profile.get('criteria',[])}
    return [(key, value) for key,value in result['metrics'].items()
            if result['kind']!='area' or scope.get(key)!='property']


def property_rows(study):
    run = study['run']
    sites = {s['id']:s for s in run['snapshot']['study']['sites']}
    inventory = run['snapshot'].get('assessment_inventory', {})
    rows = []
    for result in run['results']:
        if result['kind'] != 'property' or result['id'] not in sites:
            continue
        site = sites[result['id']]
        listing = inventory.get(site.get('inventory_id'), {})
        financial = result.get('financial') or {}
        quote = financial.get('inputs') or {}
        constraints = result.get('constraints', {})
        metrics = result['metrics']
        observations = {k:metrics[k] for k in ('customer_activity','parking_loading','road_access',
                                                'visibility_frontage','utility_capacity')
                        if k in metrics and metrics[k]['raw'] is not None}
        simulated = any(SIM in str(v).upper() for v in (listing.get('source'),quote.get('source'),
                                                        *[m['raw'] for m in observations.values()]))
        quoted_rent = quote.get('monthly_rent')
        rent = quoted_rent if quoted_rent is not None else listing.get('rent', site.get('rent'))
        deposit = quote.get('deposit')
        if deposit is None:
            deposit = listing.get('deposit')
        fitout = quote.get('setup')
        if fitout is None:
            fitout = listing.get('fitout')
        raw = str(observations.get('customer_activity', {}).get('raw',''))
        count = ACTIVITY.search(raw)
        availability = constraints.get('availability', {}).get('status')
        area = quote.get('measured_area_m2')
        if area is None:
            area = constraints.get('area', {}).get('actual') if listing.get('transaction') == 'land' else None
        rows.append(dict(pin=chr(65+len(rows)), site=site, result=result, listing=listing,
                         rent=rent, deposit=deposit, fitout=fitout,
                         upfront=None if deposit is None or fitout is None else deposit+fitout,
                         usable=area, simulated=simulated, obs=observations,
                         activity=(int(count[1].replace(',','')), int(count[2])) if count else None,
                         availability=availability))
    return rows


def detailed_supported(study):
    return sum(row['usable'] is not None and (row['rent'] is not None or row['listing'].get('asking_price') is not None)
               for row in property_rows(study)) >= 2


def activity_leader(rows):
    cohort = [row for row in rows if row['activity']]
    if len(cohort) < 2 or len({(r['activity'][1], r['simulated'],r['obs']['customer_activity'].get('rule'))
                               for r in cohort}) != 1:
        return None
    ranked = sorted(cohort, key=lambda row:row['activity'][0], reverse=True)
    return ranked[0]['pin'] if ranked[0]['activity'][0] > ranked[1]['activity'][0] else None


def render_pdf(study, property_snapshot, *, report_type='preliminary', appendix=False, map_data=None):
    run = study['run']
    snapshot = run['snapshot']
    study_snapshot = snapshot['study']
    map_data = map_data or {'bounds':map_extent(study_snapshot)}
    rows = property_rows(study)
    leader = activity_leader(rows)
    demo = MARK in study['title']
    title = TITLES[report_type]
    sink = io.BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='Kicker',fontName='Helvetica-Bold',fontSize=9,leading=13,textColor=GREEN))
    styles.add(ParagraphStyle(name='ReportTitle',fontName='Helvetica-Bold',fontSize=27,leading=31,textColor=INK,spaceAfter=10))
    styles.add(ParagraphStyle(name='ReportSection',fontName='Helvetica-Bold',fontSize=21,leading=25,textColor=INK,spaceAfter=10))
    styles.add(ParagraphStyle(name='ReportSub',fontName='Helvetica-Bold',fontSize=13,leading=17,textColor=GREEN,spaceBefore=8,spaceAfter=5))
    styles.add(ParagraphStyle(name='ReportText',fontSize=10,leading=15,textColor=INK,spaceAfter=8,splitLongWords=True))
    styles.add(ParagraphStyle(name='ReportSmall',fontSize=8.5,leading=11.5,textColor=INK,spaceAfter=4,splitLongWords=True))
    story = []

    def p(text, style='ReportText'):
        return Paragraph(escape(str(text)),styles[style])

    def add(text, style='ReportText'):
        story.append(p(text,style))

    def section(number, heading):
        add(number, 'Kicker')
        add(heading, 'ReportSection')

    def table(values, widths):
        item = Table([[p(value,'ReportSmall') for value in line] for line in values],colWidths=widths,
                     repeatRows=1,hAlign='LEFT')
        item.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),PALE),('VALIGN',(0,0),(-1,-1),'TOP'),
            ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f7f9f7')]),
            ('LINEBELOW',(0,0),(-1,0),.7,GREEN),('BOTTOMPADDING',(0,0),(-1,-1),5),
            ('TOPPADDING',(0,0),(-1,-1),6)]))
        story.extend([item,Spacer(1,12)])

    def availability(row):
        return {'pass':('Simulated confirmation' if row['simulated'] else 'Availability confirmed at assessment'),
                'fail':'Unavailable at assessment','unresolved':'Unconfirmed'}.get(row['availability'], 'Unconfirmed')

    def compliance(row, key):
        state = row['result'].get('constraints',{}).get(key,{}).get('status')
        return {'pass':'Meets requirement','fail':'Outside requirement','unresolved':'Check pending',
                'not_applicable':'No requirement set'}.get(state,'Check pending')

    def evidence_text(metric):
        value = str(metric['raw'])
        source = metric.get('source','Source unavailable')
        if SIM in value.upper():
            status = 'Simulated test input'
            value = value.removeprefix('SIMULATED — NOT FIELD VERIFIED | ')
            source = source.split(' | ',1)[0]
        elif metric.get('score') is not None:
            status = 'Analyst-qualified finding'
        else:
            status = 'Recorded observation; qualification pending'
        return f"{value}  [{status} · {source} · {(metric.get('observed_at') or 'Date unavailable')[:10]}]"

    signed = study.get('assessment_signoff', {})
    title_line = study['title'].split(' | ',1)[-1] if demo else study['title']
    add('BRANCHGAP  /  LOCATION INTELLIGENCE', 'Kicker')
    add(title, 'ReportTitle')
    if demo:
        add(MARK, 'Kicker')
    add(title_line, 'ReportSub')
    add(f"{study.get('client') or 'Client reference unavailable'}  |  {study['scope']}")
    section('01 / DECISION BRIEF','Executive decision brief')
    add(OUTCOME, 'ReportSub')
    if demo:
        add('No investment or opening recommendation. The fictional reviews exercise the software only.', 'ReportSmall')
    if not run.get('eligible_properties'):
        add('No suitable available property was identified in this assessment.')
    add(f"{len(study_snapshot.get('areas',[]))} search zones · {len(rows)} assessed properties · "
        f"{sum(row['availability']=='pass' and not row['simulated'] for row in rows)} properties with recorded current availability")
    if property_snapshot.get('provisional'):
        add(f"{len(property_snapshot['provisional'])} advertised inventory leads lacked current confirmation at export.", 'ReportSmall')
    if study.get('budget') is not None or study.get('min_area') is not None:
        add(f"Rental ceiling {money(study.get('budget'))} per month · Minimum usable area "
            + (f"{study['min_area']:g} m²" if study.get('min_area') is not None else 'unspecified'))
    add('Decision basis', 'ReportSub')
    add('A formal suitability score requires qualified evidence at the study’s coverage threshold. A failed or unresolved mandatory check prevents an unconditional recommendation.')
    if run.get('assessment_profile'):
        add(f"Versioned industry assessment · {run['assessment_profile']['label']} · "
            f"{run['assessment_profile']['minimum_coverage']}% minimum qualified evidence coverage.", 'ReportSmall')
    if signed:
        add(f"Snapshot reviewed by {signed['analyst']} · {study.get('reviewed_at','')[:10]}", 'ReportSmall')
    if leader:
        add(f"Property {leader} has the highest recorded {'simulated ' if next(r for r in rows if r['pin']==leader)['simulated'] else ''}"
            "pedestrian count among comparable timed observations. The counts describe the recorded periods only.")
    add('Use this report to choose the next checks. Customer demand, revenue, profit, legal permission and operational readiness require their own evidence.')

    story.append(PageBreak())
    section('02 / GEOGRAPHY','Geographic overview')
    if map_data.get('bounds'):
        pins = [(r['pin'],r['site'],r['simulated']) for r in rows]
        story.append(ReportMap(study_snapshot,map_data,pins))
        story.append(Spacer(1,8))
        add('Green outline: search zone · Purple letter: property · Purple dashes: radial catchment · Green point: hospital/clinic · Ochre point: recorded competitor · Tan line: mapped road', 'ReportSmall')
        if not any('roads' in feature['categories'] for feature in map_data.get('features', [])):
            add('Boundary and point fallback. No permitted road layer was available for this area.', 'ReportSmall')
        for source in map_data.get('sources',[]):
            add(f"{source['attribution']} · {source['license']} · {source['license_url']} · source date {source['source_at'][:10]}", 'ReportSmall')
        if any('OpenStreetMap' in x['source'] for x in map_data.get('points',[])) and not any('OpenStreetMap' in x['attribution'] for x in map_data.get('sources',[])):
            add('© OpenStreetMap contributors · ODbL · https://www.openstreetmap.org/copyright', 'ReportSmall')
    else:
        add('Geographic map unavailable. The saved snapshot contains no candidate coordinates or search geometry.')
    if demo:
        add('SIMULATED property coordinates and competitor stand-ins are test inputs. They do not identify actual premises.', 'ReportSmall')
    add(f"Search radius {study.get('search_radius_km',0):g} km · Property catchment {study.get('radius',500)} m. "
        "Distances are straight-line or radial. Walking routes, road distances and travel times require separate analysis.", 'ReportSmall')

    story.append(PageBreak())
    section('03 / MARKET','Market and competitor context')
    points = map_data.get('points',[])
    for point in points[:10]:
        add(f"{point['name']} · {point['source']} · {point['date'][:10]} "
            f"· {'Simulated test input' if point['simulation'] else 'Recorded location; current operation unverified'}", 'ReportSmall')
    if len(points)>10:
        add(f"Showing 10 of {len(points)} mapped points. Consult the accompanying snapshot for full references.",'ReportSmall')
    if not points:
        add('There are no displayable market points in the permitted map snapshot. Field coverage remains unknown.')
    add('Point counts describe the supplied records, whose coverage may be incomplete. Confirm operating competitors and collect comparable demand observations before drawing a market conclusion.')
    for area in study_snapshot.get('areas',[]):
        evidence = area.get('discovery_evidence') or {}
        if evidence:
            add(f"{area['label']} · {evidence['anchor_count']} relevant recorded anchors · "
                f"{evidence['competitor_records']} recorded competitors in the discovery grid cell.", 'ReportSmall')
    for entry in study_snapshot.get('external_geodata',{}).values():
        screen = entry.get('result', {})
        approval = entry.get('approval') or {}
        if not approval or not screen:
            continue
        add('Reviewed external geographic evidence', 'ReportSub')
        add(f"{approval.get('reviewer','Analyst')} · {(approval.get('reviewed_at') or '')[:10]} · "
            f"{screen.get('radius_m',study.get('radius',500))} m map screen.", 'ReportSmall')
        for source in screen.get('sources',[]):
            add(f"{source.get('attribution','External source')} · {source.get('license','Licence unavailable')} · "
                f"{(source.get('source_at') or '')[:10]}", 'ReportSmall')
    for pop in snapshot.get('population_evidence',{}).values():
        add('Population and Catchment Analysis', 'ReportSub')
        add(f"{pop['method'].capitalize()} · {pop['census_version']} · Geographic coverage {pop['geographic_coverage']:.1%}.", 'ReportSmall')
        if pop['complete'] and pop.get('approval') and not pop.get('stale') and pop['verified_estimate'] is not None:
            add(f"Estimated population: approximately {pop['verified_estimate']:,.0f}. The estimate assumes uniform population within each source unit.", 'ReportSmall')
        else:
            add('Whole-catchment population unavailable. Current review and complete verified coverage are required.', 'ReportSmall')
    if not snapshot.get('population_evidence'):
        add('Population evidence is unavailable for these candidates.', 'ReportSmall')
    section('04 / OPTIONS','Property comparison')
    if rows:
        table([['Pin / property','Monthly rent','Usable area','Availability','Qualified weight']]+[
            [f"{r['pin']} · {r['site']['label']}",money(r['rent']),
             f"{r['usable']:g} m²" if r['usable'] is not None else 'Unmeasured',
             availability(r),f"{r['result']['coverage']:g}%"] for r in rows], [168,82,67,101,72])
    else:
        add('Property candidates have yet to be documented. Treat search zones as areas for further investigation.')

    if rows:
        story.append(PageBreak())
    section('05 / SITE FINDINGS','Individual property findings')
    if not rows:
        add('No individual premises were included in this assessment.')
    for row in rows:
        record = row['result']
        body = [p(f"{row['pin']} · {row['site']['label']}",'ReportSub'),
                p(f"{'SIMULATED TEST INPUT · ' if row['simulated'] else ''}{availability(row)} · "
                  f"Suitability {'N/A' if record['score'] is None else str(record['score'])} · "
                  f"{record['coverage']:g}% qualified coverage",'ReportSmall')]
        if report_type == 'detailed' and row['listing'].get('evidence'):
            body.append(p(f"Availability record · {row['listing']['evidence']} · "
                          f"{(row['listing'].get('verified_at') or 'Date unavailable')[:10]}", 'ReportSmall'))
        if row['pin']==leader:
            body.append(p('Highest recorded pedestrian count among comparable observation periods.','ReportSmall'))
        for key in ('customer_activity','parking_loading','road_access','visibility_frontage','utility_capacity'):
            if key in row['obs']:
                body.append(p(f"{metric_label(key)} · {evidence_text(row['obs'][key])}", 'ReportSmall'))
        geographic = record.get('geographic_evidence',{})
        competitor_count = geographic.get('observed_competitors')
        if competitor_count is not None:
            body.append(p(f"{competitor_count} recorded competitors in the {study.get('radius',500)} m radial catchment. Coverage is unknown.",'ReportSmall'))
        proposal = snapshot.get('score_proposals',{}).get(record['id'],{})
        nearby = [m for r in proposal.get('rows',[]) if r['indicator'] in ('competitive_gap','institutions_logistics')
                  for m in r['metrics'] if m['id']=='nearest_mapped']
        if nearby and not proposal.get('stale'):
            body.append(p('Mapped proximity · ' + ' · '.join(
                f"{m.get('feature') or 'Recorded feature'} {m['value']:g} m straight-line" for m in nearby), 'ReportSmall'))
        if not row['obs']:
            body.append(p('Field observations remain unavailable for the key access and activity indicators.', 'ReportSmall'))
        story.append(KeepTogether(body))

    if rows:
        story.append(PageBreak())
    section('06 / COSTS','Financial comparison')
    if rows:
        table([['ID','Rent per month','Rent check','Area check','Deposit','Fit-out','Known upfront¹']]+[
            [r['pin'],money(r['rent']),compliance(r,'price'),compliance(r,'area'),money(r['deposit']),
             money(r['fitout']),money(r['upfront'])] for r in rows],[24,81,73,73,78,77,84])
        add('¹ Known upfront is deposit plus fit-out when both are recorded. Licensing, equipment, inventory, utilities and other expenses are outside this subtotal.', 'ReportSmall')
        chart_rows = [r for r in rows if r['rent'] is not None]
        if chart_rows:
            ceiling = study.get('budget')
            top = max([r['rent'] for r in chart_rows] + [ceiling or 0,1]) * 1.08
            chart = Drawing(490,45+len(chart_rows)*34)
            for i,row in enumerate(chart_rows):
                y = chart.height-31-i*34
                chart.add(String(4,y+3,row['pin'],fontName='Helvetica-Bold',fontSize=10,fillColor=INK))
                chart.add(Rect(25,y,row['rent']/top*320,13,fillColor=GREEN,strokeColor=None))
                chart.add(String(358,y+2,money(row['rent']),fontSize=9,fillColor=INK))
                if ceiling:
                    x=25+ceiling/top*320
                    chart.add(Rect(x,y-2,1,17,fillColor=colors.HexColor('#ae6429'),strokeColor=None))
            chart.add(String(25,11,'Monthly rent · vertical marks indicate the rental ceiling' if ceiling else 'Monthly rent',fontSize=9,fillColor=INK))
            story.append(chart)
        for row in rows:
            gates = row['result'].get('constraints',{})
            diffs = []
            for key, caption, unit in (('price','Rent headroom','LKR/month'),('area','Usable-area headroom','m²')):
                gate = gates.get(key,{})
                a,b = gate.get('actual'),gate.get('required')
                if isinstance(a,(int,float)) and isinstance(b,(int,float)) and (key != 'price' or row['listing'].get('transaction', 'rent') == 'rent'):
                    diffs.append(f"{caption} {((b-a) if key=='price' else (a-b)):+,g} {unit}")
            financial = row['result'].get('financial') or {}
            if financial.get('monthly_cost_lkr') is not None:
                diffs.append(f"Documented monthly cost {financial['monthly_cost_lkr']:,.2f} LKR")
            if diffs:
                add(f"{row['pin']} · " + ' · '.join(diffs), 'ReportSmall')
            quote = financial.get('inputs') or {}
            if quote:
                add(f"{row['pin']} · Cost and area source {quote['source']} · {quote['observed_at'][:10]}"
                    + (' · Historical quote' if not financial.get('current') else ''), 'ReportSmall')
    else:
        add('No property costs were documented for comparison.')

    story.append(PageBreak())
    section('07 / DUE DILIGENCE','Risks, permissions and open checks')
    property_gaps = [set(row['result'].get('unknown_gates',[])) for row in rows]
    common_gaps = set.intersection(*property_gaps) if len(property_gaps)>1 else set()
    if common_gaps:
        add('Unresolved for all properties · ' + '; '.join(sorted(common_gaps)), 'ReportSmall')
    for r in run['results']:
        missing = [gate for gate in r.get('unknown_gates',[])
                   if r['kind']!='property' or gate not in common_gaps]
        blockers = r.get('blockers',[])
        profile = run.get('assessment_profile', {})
        applicable = dict(applicable_metrics(r, profile))
        relevant = [value for value in applicable.values() if value.get('raw') is not None]
        missing_categories = {criterion['category'] for criterion in profile.get('criteria', [])
                              if criterion['id'] in applicable and criterion.get('weight', 0)
                              and applicable[criterion['id']].get('raw') is None}
        add(r['label'], 'ReportSub')
        if blockers:
            add('Blocked · ' + '; '.join(blockers), 'ReportSmall')
        if missing:
            add('Unresolved · ' + '; '.join(missing), 'ReportSmall')
        if not r.get('unknown_gates') and not blockers:
            add('No unresolved checks were recorded in this snapshot. Reconfirm time-sensitive findings.', 'ReportSmall')
        if r['score'] is None:
            add(f"Formal suitability unavailable · {r['coverage']:g}% qualified coverage · {len(relevant)} indicators with raw observations.", 'ReportSmall')
        if missing_categories:
            add('Evidence gaps · ' + ', '.join(label for key,label in profile['categories'].items()
                                                if key in missing_categories), 'ReportSmall')
    section('08 / RESEARCH DECISIONS','Recommended next research')
    for item in (
        'Confirm current availability, written terms, owner authority and permitted use before committing funds.',
        'Measure usable area and inspect access, parking, utilities, and any industry-specific operating requirements.',
        'Obtain authoritative environmental and safety evidence and verify comparable market observations at representative times.',
    ):
        add(item)
    if signed and run.get('eligible_properties') and not demo:
        add(f"Analyst note · {signed['recommendation']}", 'ReportSmall')
    if appendix:
        story.append(PageBreak())
        section('APPENDIX / AUDIT TRAIL','Technical evidence appendix')
        add(f"Profile {run['profile_version']} · assessment engine {run['engine_version']} · input SHA-256 {run['snapshot_hash']}",'ReportSmall')
        criterion = {r['id']:r for r in run.get('assessment_profile',{}).get('criteria',[])}
        for result in run['results']:
            add(result['label'],'ReportSub')
            metrics = applicable_metrics(result, run.get('assessment_profile', {}))
            table([['Indicator','Observation / source / date','Qualified score']]+[
                [criterion.get(k,{}).get('label',metric_label(k)),
                 f"{m['raw']} · {m['source']} · {(m.get('observed_at') or '')[:10]}" if m['raw'] is not None else 'Evidence unavailable',
                 m['score'] if m['score'] is not None else 'N/A'] for k,m in metrics],[122,296,72])
            proposal = snapshot.get('score_proposals',{}).get(result['id'])
            if proposal:
                add(f"Measurement snapshot {proposal['computed_at']} · {proposal['input_hash']}",'ReportSmall')
                for row in proposal['rows']:
                    for metric in row['metrics']:
                        add(f"{row['label']} · {metric['value']} {metric['unit']} · {metric['method']}",'ReportSmall')
                    if row['metrics']:
                        add(f"Suggested score {row['proposed_score'] if row['proposed_score'] is not None else 'N/A'} · {row['reason']}",'ReportSmall')
                for event in proposal.get('reviews',[]):
                    add(f"{event['reviewed_at']} · {event['reviewer']} · {event['status']} · {event['justification']}",'ReportSmall')
        for source in snapshot.get('sources',[]):
            add(f"{source['source']} · {source['retrieved_at']} · {source['license']} · SHA-256 {source['checksum']}",'ReportSmall')
        for limitation in run.get('limitations',[]):
            add(limitation,'ReportSmall')

    def footer(canvas, doc):
        canvas.setStrokeColor(GREEN)
        canvas.line(18*mm,16*mm,192*mm,16*mm)
        canvas.setFillColor(INK)
        canvas.setFont('Helvetica',8)
        canvas.drawString(18*mm,11*mm,MARK if demo else f"BRANCHGAP  /  {run['id'][:8]}")
        canvas.drawRightString(192*mm,11*mm,str(doc.page))

    doc = SimpleDocTemplate(sink,pagesize=(210*mm,297*mm),leftMargin=17*mm,rightMargin=17*mm,topMargin=17*mm,
                            bottomMargin=20*mm,title=title,author='BranchGap')
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return sink.getvalue()
