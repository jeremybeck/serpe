"""Validated GET API for the section-based mobile browser."""
import logging
import math
import os
import gzip
from flask import Blueprint,jsonify,request
from sqlalchemy.exc import SQLAlchemyError

from core import browse_repository as repository, road_repository,geocoding_service,score_config

api=Blueprint('browse',__name__)
LOGGER=logging.getLogger(__name__)
HIGHWAYS={'motorway','trunk','primary','secondary','tertiary','residential','unclassified',
          'motorway_link','trunk_link','primary_link','secondary_link','tertiary_link'}


@api.after_request
def compress_json(response):
    response.vary.add('Accept-Encoding')
    if response.status_code==200 and request.accept_encodings['gzip']>0:
        raw=response.get_data()
        if len(raw)>1024:
            compressed=gzip.compress(raw,mtime=0)
            if len(compressed)<len(raw):
                response.set_data(compressed)
                response.headers['Content-Encoding']='gzip'
    return response


def number(value,name,minimum,maximum,integer=False):
    try:
        result=float(value)
        if not math.isfinite(result) or not minimum<=result<=maximum or integer and result!=int(result):raise ValueError()
        return int(result) if integer else result
    except (TypeError,ValueError,OverflowError):raise ValueError(f'Invalid {name}')


def coordinates(value,name,count):
    try:parts=value.split(',')
    except AttributeError:raise ValueError(f'{name} is required')
    if len(parts)!=count:raise ValueError(f'{name} requires {count} comma-separated coordinates')
    result=tuple(number(v,name,-180 if i%2==0 else -90,180 if i%2==0 else 90) for i,v in enumerate(parts))
    if count==4 and not(result[0]<result[2] and result[1]<result[3]):raise ValueError('Invalid bbox bounds')
    return result


def boolean(value,name):
    if str(value).lower() not in ('0','1','false','true'):raise ValueError(f'Invalid {name}')
    return str(value).lower() in ('1','true')


def parse_filters(args):
    types=args.get('road_type','all')
    road_types=[] if types=='all' else types.split(',')
    if any(v not in HIGHWAYS for v in road_types):raise ValueError('Invalid road_type')
    sort=args.get('sort','twistiest')
    if sort not in repository.ORDER or sort=='hairpins' and not score_config.SHOW_HAIRPINS:raise ValueError('Invalid or unavailable sort')
    origin=coordinates(args['origin'],'origin',2) if 'origin' in args else None
    if sort=='closest' and origin is None:raise ValueError('Closest sort requires origin')
    return dict(bbox=coordinates(args.get('bbox'),'bbox',4),zoom=number(args.get('zoom',8),'zoom',0,22),
        min_step=number(args.get('min_step',2),'min_step',1,5,True),
        min_len_mi=number(args.get('min_len_mi',5),'min_len_mi',0,10000),
        paved_only=boolean(args.get('paved_only',1),'paved_only'),lanes_2plus=boolean(args.get('lanes_2plus',0),'lanes_2plus'),
        road_types=road_types,sort=sort,origin=origin,count_only=boolean(args.get('count_only',0),'count_only'),
        limit=number(args.get('limit',500),'limit',1,1000,True))


@api.before_request
def postgis_only():
    if os.environ.get('SERPE_DATA_SOURCE','postgis').lower()!='postgis':
        return jsonify(error='not_available',reason='postgis_required'),503


@api.errorhandler(ValueError)
def invalid(exc):return jsonify(error=str(exc)),400


@api.errorhandler(repository.BrowseUnavailable)
def unavailable(exc):return jsonify(error='not_available',reason=str(exc)),503


@api.errorhandler(SQLAlchemyError)
@api.errorhandler(road_repository.PostGISConfigError)
@api.errorhandler(road_repository.PostGISQueryError)
def database_error(exc):
    LOGGER.warning('Browse database unavailable: %s',type(exc).__name__)
    return jsonify(error='not_available',reason='database_unavailable'),503


@api.route('/api/roads',methods=['GET'])
def roads():return jsonify(repository.browse(parse_filters(request.args)))


@api.route('/api/roads/<identifier>',methods=['GET'])
def detail(identifier):
    name=request.args.get('name')
    if name and len(name)>200:raise ValueError('Name is too long')
    center=coordinates(request.args['center'],'center',2) if 'center' in request.args else None
    road,error=repository.detail(identifier,name,center)
    return (jsonify(error),404) if error else jsonify(road)


@api.route('/api/search',methods=['GET'])
def search():
    query=request.args.get('q','').strip()
    if len(query)>200:raise ValueError('Query is too long')
    # Still check readiness on short queries, so schema absence is explicit.
    with road_repository.get_engine().connect() as conn:repository.require_ready(conn)
    if len(query)<2:return jsonify(roads=[],places=[],places_available=True)
    roads,mode=repository.search_roads(query)
    coverage=road_repository.get_coverage()
    bounds=None
    if coverage['features']:
        from shapely.geometry import shape
        from shapely.ops import unary_union
        bounds=unary_union([shape(f['geometry']) for f in coverage['features']]).bounds
    try:
        places=geocoding_service.suggest_places(query,bounds)
        return jsonify(roads=roads,places=places,places_available=True,road_search_mode=mode)
    except geocoding_service.GeocodingError as exc:
        return jsonify(roads=roads,places=[],places_available=False,places_reason=exc.__class__.__name__,road_search_mode=mode)


@api.route('/api/coverage',methods=['GET'])
def coverage():
    with road_repository.get_engine().connect() as conn:repository.require_ready(conn)
    result=road_repository.get_coverage()
    if not result['available']:raise repository.BrowseUnavailable('coverage_not_available')
    return jsonify(result)
