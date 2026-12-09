"""Local QA contract for website → shared server; no network, writes or pricing."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import re

PICKUP_ZONE='Europe/Vilnius'
UTC=timezone.utc

def normalize_local(value, *, pickup_zone):
    if pickup_zone!=PICKUP_ZONE:
        raise ValueError('unsupported_pickup_zone')
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}',value):
        raise ValueError('invalid_local_time')
    wall=datetime.fromisoformat(value)
    zone=ZoneInfo(pickup_zone)
    candidates={wall.replace(tzinfo=zone,fold=fold).astimezone(UTC) for fold in (0,1)}
    valid=[d for d in candidates if d.astimezone(zone).replace(tzinfo=None)==wall]
    if len(valid)!=1:
        raise ValueError('ambiguous_local_time' if valid else 'nonexistent_local_time')
    return valid[0]

def normalize_route(data, *, now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('clock_needs_zone')
    zone=data['pickup_zone']
    pickup=normalize_local(data['pickup_local'],pickup_zone=zone)
    if pickup<=now:
        raise ValueError('pickup_in_past')
    direction=data['direction']
    stops=data['stop_ids']
    if direction not in ('one-way','round-trip') or not isinstance(stops,list) or len(stops)>3:
        raise ValueError('invalid_route')
    if any(not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,120}',value) for value in stops):
        raise ValueError('invalid_stop')
    back=data.get('return_local')
    if back is not None and direction!='round-trip':
        raise ValueError('unexpected_return')
    return_at=normalize_local(back,pickup_zone=zone) if back is not None else None
    if return_at is not None and return_at<=pickup:
        raise ValueError('return_not_after_departure')
    format_utc=lambda d:d.isoformat(timespec='seconds').replace('+00:00','Z')
    return dict(pickup_at=format_utc(pickup),pickup_zone=zone,
                return_at=format_utc(return_at) if return_at else None,
                outbound_stop_ids=stops.copy(),
                return_route='direct' if direction=='round-trip' else None,
                price_state='pending_confirmation' if direction=='round-trip' or stops else 'quote_required')
