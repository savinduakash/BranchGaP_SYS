"""Study attachment and opt-in industry scoring for approved GN catchments."""
from api.gn_boundaries import database
from api.gn_catchment import get_run, is_fresh

FACTOR = 'population_context'


def evidence_for_study(path, study):
    identifiers = study.get('population_catchments', {})
    if not identifiers:
        return {}
    with database(path) as db:
        return {target: dict(run, stale=not is_fresh(db, run))
                for target, identifier in identifiers.items()
                for run in [get_run(db, identifier)]}


def qualifies(run):
    return bool(run and run.get('approval') and not run.get('stale') and run['complete']
                and run['verified_estimate'] is not None)


def score_metric(run, setting):
    eligible = qualifies(run)
    raw = run['verified_estimate'] if eligible else None
    score = None
    rule = 'Approved evidence with complete verified coverage is required.'
    if eligible and setting:
        score = 100 if setting['minimum'] <= raw <= setting['maximum'] else 0
        rule = (f"Industry population context range {setting['minimum']}–{setting['maximum']} | "
                f"{setting['rationale']} | {run['radius_m']} m | {run['census_version']} | "
                f"{run['boundary_version']} | {run['calculation_version']}")
    return dict(raw=raw, score=score, rule=rule,
                source=run['census_version'] if run else 'No approved catchment',
                verification='approved' if eligible else 'unavailable')
