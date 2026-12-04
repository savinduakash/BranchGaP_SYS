"""Read-only district reporting and audited analyst zone configuration."""
import json
from typing import Annotated

from fastapi import HTTPException, Query, Response
from pydantic import Field

from api import gn_boundaries, gn_priority
from api.gn_routes import Input, Label, Evidence, checked


class DistrictReport(Input):
    boundary_version: Label
    census_version: Label
    authority_version: Label | None = None
    towns: list[Label] = Field(default_factory=list, max_length=22)
    weights: dict[str, Annotated[int, Field(strict=True, ge=0, le=100)]] = Field(
        default_factory=lambda: gn_priority.WEIGHTS.copy(), max_length=7)
    discover: bool = True


class TownOverride(Input):
    coordinates: list[Annotated[float, Field(strict=True, allow_inf_nan=False)]] = Field(min_length=2, max_length=2)
    radius_m: int = Field(strict=True, ge=500, le=10000)
    source: Evidence
    reviewer: Label
    district_confirmed: bool
    geometry: dict | None = None


def install(router, db_path, rows, save, audit, serialized, shortlist):
    def overrides():
        return {row['id']: row for row in rows('gn_priority_zone_overrides')}

    @router.get('/priority-zones')
    def priority_zones():
        updates = overrides()
        return [zone | updates.get(zone['id'], {}) for zone in gn_priority.registry()]

    @router.put('/priority-zones/{town_id}')
    @serialized
    def configure_town(town_id: Label, body: TownOverride):
        zone = next((entry for entry in gn_priority.registry() if entry['id'] == town_id), None)
        if not zone or not body.district_confirmed:
            raise HTTPException(422, 'Select a registered town and confirm Kurunegala district membership from evidence')
        details = dict(body.model_dump(exclude={'district_confirmed'}), id=town_id,
                       district_status='analyst-confirmed', confirmed_at=gn_boundaries.now(),
                       source_license=None, source_release=None, source_checksum=None,
                       location_note='Analyst-confirmed research reference point')
        checked(gn_priority.zone_shape, zone | details, checked(gn_boundaries.geometry_library))
        previous = overrides().get(town_id)
        result = save('gn_priority_zone_overrides', details)
        audit('gn.priority_zone.configured', town_id, {'before':previous, 'after':result})
        return result

    @router.post('/priority-zones/report')
    def priority_report(body: DistrictReport, download: bool = Query(False)):
        configured = overrides()
        imports, properties, studies = (rows(kind) for kind in ('imports','properties','studies'))
        suitable = {s['id']: {p['id'] for p in shortlist(s['id'])['final']} for s in studies} if properties else {}
        with gn_boundaries.database(db_path()) as db:
            result = checked(gn_priority.report, db, body.boundary_version, body.census_version,
                             body.authority_version, configured, imports, properties, studies,
                             body.weights, body.towns, body.discover, suitable)
        if download:
            return Response(json.dumps(result, ensure_ascii=False), media_type='application/json',
                            headers={'Content-Disposition':'attachment; filename="kurunegala-gn-priority.json"'})
        return result
