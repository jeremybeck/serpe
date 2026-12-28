"""Section-only browse contract. Legacy repository retains its old DTOs."""
import json
import math
import time
import weakref
import re
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from . import road_repository as legacy, score_config as cfg, states
from .section_config import SECTION_FIELDS
from .sections import display_ref
from .surface import PAVED_ONLY_UNPAVED_LIMIT, PAVED_ONLY_UNKNOWN_LIMIT


class BrowseUnavailable(RuntimeError):
    pass


ATTRIBUTES = ('ref','highway_dominant','lanes_min','lanes_max','maxspeed_mph',
              'surface_class','paved_share','unpaved_share','unknown_share','surface_assumed')
READY = ' and '.join(f's.{k} is not null' for k in (*cfg.SCORE_COLUMNS,*SECTION_FIELDS)
                     if k not in ('prev_section_id','next_section_id'))
_trgm_cache = weakref.WeakKeyDictionary()
_coverage_cache = weakref.WeakKeyDictionary()


def formatted_subtitle(ref,subtitle):
    route=display_ref(ref)
    return (route+' · ' if route else '')+subtitle.rsplit(' · ',1)[-1]


def coverage_bounds():
    engine=legacy.get_engine();now=time.monotonic()
    cached=_coverage_cache.get(engine)
    if cached and now-cached[0]<60:return cached[1]
    from shapely.geometry import shape
    boxes=[shape(f['geometry']).bounds for f in legacy.get_coverage()['features']]
    bounds=(min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)) if boxes else None
    _coverage_cache[engine]=(now,bounds)
    return bounds


def require_ready(conn):
    columns=legacy.available_columns(conn)
    required=(*cfg.SCORE_COLUMNS,*SECTION_FIELDS,*ATTRIBUTES)
    if not all((table,k) in columns for table in ('roads','road_search') for k in required):
        raise BrowseUnavailable('section_schema_not_available')
    if not conn.execute(text(f'select exists(select 1 from road_search s where {READY})')).scalar_one():
        raise BrowseUnavailable('section_dataset_not_available')


# F5 "Drive time from me": a straight-line estimate at 45 mph from the origin (the same
# speed as estimated_time_away_min). The view is clipped to the radius's bounding box,
# so the spatial indexes only see the reachable area; ST_DWithin decides the rest.
DRIVE_MPH = 45
NEAR = 'ST_DWithin({center}::geography,ST_SetSRID(ST_MakePoint(:origin_lon,:origin_lat),4326)::geography,:radius_m)'


def drive_bbox(filters):
    """The view clipped to the drive radius's bounding box; None when they don't overlap."""
    west,south,east,north=filters['bbox']
    if not filters.get('max_away_min'):return west,south,east,north
    lon,lat=filters['origin'];radius=filters['max_away_min']/60*DRIVE_MPH*1609.344
    dlat=radius/111320;dlon=radius/(111320*max(.05,math.cos(math.radians(lat))))
    clipped=(max(west,lon-dlon),max(south,lat-dlat),min(east,lon+dlon),min(north,lat+dlat))
    return clipped if clipped[0]<clipped[2] and clipped[1]<clipped[3] else None


def where(filters):
    clauses=[READY,'s.bbox && ST_MakeEnvelope(:west,:south,:east,:north,4326)',
             'ST_Intersects(r.geom,ST_MakeEnvelope(:west,:south,:east,:north,4326))',
             's.label_step>=:min_step','s.length_mi>=:min_len_mi']
    if filters['paved_only']:
        clauses.extend(["s.surface_class in ('paved','mostly_paved')",'s.unpaved_share<:unpaved_limit','s.unknown_share<:unknown_limit'])
    if filters['lanes_2plus']:clauses.append('s.lanes_min>=2')
    if filters['road_types']:clauses.append('s.highway_dominant=any(:road_types)')
    if filters.get('max_away_min'):clauses.append(NEAR.format(center='r.center'))
    if filters.get('state'):clauses.append(':state=any(s.states)')
    return ' and '.join(clauses)


def parameters(filters):
    west,south,east,north=drive_bbox(filters) or filters['bbox']
    origin=filters.get('origin')
    return {**filters,'west':west,'south':south,'east':east,'north':north,
            'origin_lon':origin[0] if origin else None,'origin_lat':origin[1] if origin else None,
            'radius_m':(filters.get('max_away_min') or 0)/60*DRIVE_MPH*1609.344,
            'state_bit':states.bit(filters['state']) if filters.get('state') else None,
            'unpaved_limit':PAVED_ONLY_UNPAVED_LIMIT,'unknown_limit':PAVED_ONLY_UNKNOWN_LIMIT,
            'tolerance':.02 if filters['zoom']<=7 else .003 if filters['zoom']<=8 else .001 if filters['zoom']<=9 else 0.,
            'limit':150 if filters['zoom']<=7 else filters['limit']}


DISTANCE = '''case when cast(:origin_lon as double precision) is not null then
 ST_Distance(r.center::geography,ST_SetSRID(ST_MakePoint(:origin_lon,:origin_lat),4326)::geography)/1609.344 end'''
ORDER = {'twistiest':'s.peak_density desc,s.curvy_length_m desc',
         'longest':'s.length_mi desc,s.peak_density desc',
         'closest':'distance_mi asc,s.peak_density desc',
         'hairpins':'s.hairpin_count desc,s.peak_density desc'}
SUMMARY_FIELDS = (*SECTION_FIELDS,*cfg.FLOAT_COLUMNS,'label_step',*ATTRIBUTES,'length_mi','avg_speed_kph')


def serialize(row):
    result={key:getattr(row,key) for key in SUMMARY_FIELDS}
    result.update(id=row.section_id,uuid_id=row.uuid_id,stretch_id=row.parent_stretch_id,
                  label=cfg.LABELS[row.label_step-1],geometry=legacy._as_dict(row.geometry),
                  center=legacy._as_dict(row.center)['coordinates'],distance_mi=getattr(row,'distance_mi',None))
    # Use the same route display policy as the pipeline, including old artifacts.
    result['subtitle']=formatted_subtitle(row.ref,row.subtitle)
    result['estimated_drive_time_min']=row.length_mi/(row.avg_speed_kph*.621371)*60 if row.avg_speed_kph else None
    result['estimated_time_away_min']=result['distance_mi']/45*60 if result['distance_mi'] is not None else None
    if cfg.SHOW_HAIRPINS:result['hairpin_count']=int(row.hairpin_count)
    return result


def _count(conn,filters):
    return int(conn.execute(text('select count(*) from road_search s join roads r on r.id=s.road_id where '+where(filters)),parameters(filters)).scalar_one())


# --- A2: narrow serving table (migration 011) --------------------------------
# The 010 view reads the wide roads heap, which cannot stay cached on a 1 GiB
# server at full-US scale. road_browse holds READY rows only, with just the
# filter/rank/name columns. It is trusted only while the writer's census is
# valid and records it; otherwise the original view queries above serve.
LOW_ZOOM = 7
ENVELOPE = 'ST_MakeEnvelope(:west,:south,:east,:north,4326)'
B_DISTANCE = DISTANCE.replace('r.center','b.center')
# Outward-rounded real box: a superset prefilter served by the box index or,
# index-only, by the covering rank indexes. A box inside the view certainly
# intersects it; any other candidate is decided by ST_Intersects on roads.geom.
BOX = 'ST_MakeEnvelope(b.box_w,b.box_s,b.box_e,b.box_n,4326)'
INSIDE = 'b.box_w>=:west and b.box_s>=:south and b.box_e<=:east and b.box_n<=:north'
# A scalar subquery, not EXISTS: Postgres may turn an OR'ed EXISTS into a hashed
# subplan that runs ST_Intersects on every road in the view (A2 QA: 12-14 s at z8 for
# "Any length"). A scalar subquery is always per row, and OR short-circuits, so only
# boxes crossing the view edge pay for the geometry test.
INTERSECTS = 'coalesce((select ST_Intersects(x.geom,'+ENVELOPE+') from roads x where x.id={id}),false)'
B_ORDER = {'twistiest':'b.rank_pos',
           'longest':'b.length_mi desc,b.peak_density desc',
           'closest':'b_distance asc,b.peak_density desc',
           'hairpins':'b.hairpin_count desc,b.peak_density desc'}
ROW_KEYS = {'twistiest':lambda r:(-r.peak_density,-r.curvy_length_m,r.section_id),
            'longest':lambda r:(-r.length_mi,-r.peak_density,r.section_id),
            'closest':lambda r:(r.distance_mi,-r.peak_density,r.section_id),
            'hairpins':lambda r:(-r.rank_hairpins,-r.peak_density,r.section_id)}


def serving(conn):
    dataset,_=legacy._dataset_status(conn)
    return bool(dataset and dataset.get('browse_serving')
                and conn.execute(text("select to_regclass('road_browse')")).scalar_one())


def states_available(conn):
    """Whether the state filter can be served. road_browse's state_mask is trusted only when
    the census records serving version 13+ (migration 013 or a 013-aware publication); a
    publication by older code leaves it empty, so the filter is hidden until the next one.
    Without the serving table, the 010 view reads roads.states directly."""
    if not serving(conn):return True
    dataset,_=legacy._dataset_status(conn)
    return (dataset['browse_serving'].get('version') or 0)>=states.SERVING_VERSION


def browse_where(filters,exact):
    clauses=[f'{BOX} && {ENVELOPE}','b.label_step>=:min_step','b.length_mi>=:min_len_mi']
    if exact:  # Only boxes crossing the view edge need the full geometry.
        clauses.append(f"(({INSIDE}) or {INTERSECTS.format(id='b.road_id')})")
    if filters['paved_only']:
        clauses.extend(["b.surface_class in ('paved','mostly_paved')",'b.unpaved_share<:unpaved_limit','b.unknown_share<:unknown_limit'])
    if filters['lanes_2plus']:clauses.append('b.lanes_min>=2')
    if filters['road_types']:clauses.append('b.highway_dominant=any(:road_types)')
    if filters.get('max_away_min'):clauses.append(NEAR.format(center='b.center'))
    # State filter: every covering browse index carries state_mask (migration 013), so this
    # stays index-only. A road that crosses a state line has both bits: listed in both.
    if filters.get('state'):clauses.append('b.state_mask&:state_bit<>0')
    return ' and '.join(clauses)


def _row_fields():
    fields=','.join('s.'+key for key in SUMMARY_FIELDS)
    if cfg.SHOW_HAIRPINS:fields+=',s.hairpin_count'
    return fields+f''',s.road_id::text as uuid_id,{DISTANCE} as distance_mi,
      ST_AsGeoJSON(case when :tolerance>0 then ST_SimplifyPreserveTopology(coalesce(r.geom_simplified,r.geom),:tolerance)
        else coalesce(r.geom_simplified,r.geom) end,6)::json as geometry,ST_AsGeoJSON(r.center)::json as center'''


def _serving_count(conn,filters,low):
    params=parameters(filters)
    if low:  # Existence-capped: low zoom never reports an exact total above the cap.
        capped=lambda exact:int(conn.execute(text(f'select count(*) from (select 1 from road_browse b where '
            f'{browse_where(filters,exact)} limit :cap) t'),{**params,'cap':params['limit']+1}).scalar_one())
        n=capped(False)  # box prefilter: a superset
        return capped(True) if n<=params['limit'] else n  # at most cap rows: make a reported total exact
    return int(conn.execute(text(f'select count(*) from road_browse b where {browse_where(filters,True)}'),params).scalar_one())


def _serving_browse(conn,filters):
    """Low zoom: the top-ranked roads in view, re-ordered by the chosen sort.
    z>=8: exact count M and the first page in the chosen order."""
    params=parameters(filters);low=filters['zoom']<=LOW_ZOOM;limit=params['limit']
    if low and filters['count_only']:
        n=_serving_count(conn,filters,True)
        return {'roads':[],'count':min(n,limit),'count_exact':n<=limit,'truncated':n>limit},n
    if low:
        candidates=2*limit+1
        # Candidates in twistiest order (rank_pos) from an index-only rank scan,
        # or the box index for sparse views; then exact membership, then rows.
        rows=conn.execute(text(f'''with c as materialized (select b.road_id,b.rank_pos,({INSIDE}) as inside from road_browse b
            where {browse_where(filters,False)} order by b.rank_pos limit :candidates),
          k as materialized (select c.road_id,c.rank_pos from c where c.inside or {INTERSECTS.format(id='c.road_id')}
            order by c.rank_pos limit :take)
          select {_row_fields()},s.curvy_length_m,s.hairpin_count as rank_hairpins,(select count(*) from c) as candidates
          from k join road_search s on s.road_id=k.road_id join roads r on r.id=k.road_id
          order by k.rank_pos'''),
          {**params,'candidates':candidates,'take':limit+1}).all()
        truncated=len(rows)>limit or bool(rows and rows[0].candidates==candidates)
        rows=rows[:limit]
        if filters['sort']!='twistiest':rows=sorted(rows,key=ROW_KEYS[filters['sort']])
        roads=[serialize(row) for row in rows]
        return {'roads':roads,'count':len(roads),'count_exact':not truncated,'truncated':truncated},len(roads)
    count=_serving_count(conn,filters,False)
    roads=[]
    if count and not filters['count_only']:
        rows=conn.execute(text(f'''with c as materialized (select b.road_id,{B_DISTANCE} as b_distance
            from road_browse b where {browse_where(filters,True)} order by {B_ORDER[filters['sort']]},b.section_id limit :limit)
          select {_row_fields()} from c join road_search s on s.road_id=c.road_id join roads r on r.id=c.road_id
          order by {ORDER[filters['sort']]},s.section_id'''),params).all()
        roads=[serialize(row) for row in rows]
    return {'roads':roads,'count':count,'count_exact':True,
            'truncated':not filters['count_only'] and count>len(roads)},count


# Zero-result suggestions are a hint. Relaxing the length leaves the
# long-road indexes, so probes share a time budget; a probe that runs out is
# skipped rather than holding the single API worker for seconds.
SUGGESTION_BUDGET_MS = 300


def _serving_suggestion(conn,filters):
    low=filters['zoom']<=LOW_ZOOM;candidates=[];start=time.monotonic();relaxable=[];answered=set()
    for key,value,label in SUGGESTIONS:
        if filters.get(key,value)==value:continue
        relaxable.append((key,value,label))
        remaining=int(SUGGESTION_BUDGET_MS-(time.monotonic()-start)*1000)
        if remaining<20:continue  # out of budget: keep listing what could be relaxed
        savepoint=conn.begin_nested()
        try:
            # Serial plain index scans honour the timeout promptly; a parallel GiST bitmap
            # build does not (measured: a 300 ms timeout took ~1.8 s to cancel).
            conn.execute(text(f"set local statement_timeout={remaining}; set local enable_bitmapscan=off; set local max_parallel_workers_per_gather=0"))
            n=_serving_count(conn,{**filters,key:value},low)
            savepoint.commit();answered.add(key)
        except DBAPIError as exc:
            savepoint.rollback()
            if '57014' not in (getattr(exc.orig,'sqlstate',None),getattr(exc.orig,'pgcode',None)):raise  # only a cancelled probe is skipped
            continue
        if n:candidates.append((n,{'filter':key,'value':value,'count':n,'label':label}))
    conn.execute(text('set local statement_timeout to default; set local enable_bitmapscan to default; set local max_parallel_workers_per_gather to default'))
    if candidates:return max(candidates,key=lambda r:r[0])[1]
    # v1 polish (F5 QA N3): on a cold cache every probe can run out of budget. The one-tap
    # fix must still appear, so offer the first relaxable filter (priority order) whose
    # probe didn't answer, without a count. A probe that answered zero rules its filter out.
    unanswered=[r for r in relaxable if r[0] not in answered]
    if unanswered:
        key,value,label=unanswered[0]
        return {'filter':key,'value':value,'count':None,'label':label}
    return None


# F5: the loosest length suggestion is 2 mi, the shortest Length the app offers. "Any
# length" stays an API-only value: at z5-7 it walks all 1.7M roads (1-2.6 s p95 under
# the P4b cap), so the UI never asks for it (README Length chip: 2 / 5 / 10 / 20 mi).
SUGGESTIONS=[('max_away_min',0,'Any distance'),('min_len_mi',2.,'2 mi or longer'),('min_step',1,'Any twistiness'),
             ('lanes_2plus',False,'Any width'),('road_types',[],'Any road type'),('paved_only',False,'Any surface')]


def browse(filters):
    with legacy.get_engine().connect() as conn:
        require_ready(conn)
        if drive_bbox(filters) is None:  # the view and the drive radius don't overlap
            return {'roads':[],'count':0,'count_exact':True,'truncated':False,'count_only':filters['count_only'],
                    'suggestion':{'filter':'max_away_min','value':0,'count':None,'label':'Any distance'}}
        if filters.get('state') and not states_available(conn):
            raise BrowseUnavailable('state_filter_not_available')
        if serving(conn):
            if filters.get('max_away_min'):
                # Drive time: the covering 2 mi indexes carry the centre, so the radius test can stay
                # index-only. A bitmap scan would visit ~7k heap rows per view (0.9-1.3 s cold, P4b cap).
                conn.execute(text('set local enable_bitmapscan=off'))
            result,count=_serving_browse(conn,filters)
            result.update(suggestion=_serving_suggestion(conn,filters) if count==0 else None,count_only=filters['count_only'])
            return result
        count=_count(conn,filters)
        suggestion=None
        if count==0:
            candidates=[]
            for key,value,label in SUGGESTIONS:
                if filters.get(key,value)!=value:
                    n=_count(conn,{**filters,key:value})
                    if n:candidates.append((n,{'filter':key,'value':value,'count':n,'label':label}))
            if candidates:suggestion=max(candidates,key=lambda r:r[0])[1]
        rows=[]
        if count and not filters['count_only']:
            fields=','.join('s.'+key for key in SUMMARY_FIELDS)
            if cfg.SHOW_HAIRPINS:fields+=',s.hairpin_count'
            statement=text(f'''select {fields},s.road_id::text as uuid_id,{DISTANCE} as distance_mi,
              ST_AsGeoJSON(case when :tolerance>0 then ST_SimplifyPreserveTopology(coalesce(r.geom_simplified,r.geom),:tolerance)
                else coalesce(r.geom_simplified,r.geom) end,6)::json as geometry,
              ST_AsGeoJSON(r.center)::json as center
              from road_search s join roads r on r.id=s.road_id where {where(filters)}
              order by {ORDER[filters['sort']]},s.section_id limit :limit''')
            rows=[serialize(row) for row in conn.execute(statement,parameters(filters)).all()]
    return {'roads':rows,'count':count,'count_exact':True,'truncated':filters['zoom']<=7 or (not filters['count_only'] and count>len(rows)),
            'suggestion':suggestion,'count_only':filters['count_only']}


def _serving_hint(conn,name,center):
    """The stale-id hint from road_browse's name/ref/compact-ref indexes (F3).

    Same match and order as the view query below (READY rows only, nearest by
    geography, then section id), without scanning every road: at full-US
    scale the view version took ~21 s and held the API worker."""
    compact=re.sub('[ -]','',name.lower())
    pattern='%'+re.sub(r'([\\%_])',r'\\\1',compact)+'%'
    normalized="regexp_replace(b.ref,'[ -]','','g')"
    matches=' union '.join(f'(select b.road_id from road_browse b where {clause})' for clause in (
        'lower(b.road_name)=lower(:name)','lower(b.ref)=lower(:name)',
        f"{normalized} ilike :pattern and :compact=any(string_to_array(lower({normalized}),';'))"))
    return conn.execute(text(f'''with m as ({matches})
      select b.section_id,b.title,b.subtitle,b.ref,ST_AsGeoJSON(b.center)::json as center from m join road_browse b on b.road_id=m.road_id
      order by ST_Distance(b.center::geography,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography),b.section_id limit 1'''),
      {'name':name,'compact':compact,'pattern':pattern,'lon':center[0],'lat':center[1]}).first()


def detail(identifier,name=None,center=None):
    with legacy.get_engine().connect() as conn:
        require_ready(conn)
        road_uuid=legacy.resolve_road_id(conn,identifier,section_capable=True)
        match=conn.execute(text('select s.section_id,('+READY+') as ready from road_search s where s.road_id=cast(:road_uuid as uuid)'),
                           {'road_uuid':road_uuid}).first() if road_uuid else None
        if match is None:
            hint=candidate=None
            if name and center and serving(conn):
                candidate=_serving_hint(conn,name,center)
            elif name and center:
                candidate=conn.execute(text('''select s.section_id,s.title,s.subtitle,s.ref,ST_AsGeoJSON(r.center)::json as center
                  from road_search s join roads r on r.id=s.road_id where '''+READY+'''
                  and (lower(s.road_name)=lower(:name) or lower(s.ref)=lower(:name)
                    or regexp_replace(lower(:name),'[ -]','','g')=any(string_to_array(regexp_replace(lower(s.ref),'[ -]','','g'),';')))
                  order by ST_Distance(r.center::geography,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography),s.section_id limit 1'''),
                  {'name':name,'lon':center[0],'lat':center[1]}).first()
            if candidate:hint={'id':candidate.section_id,'name':candidate.title,'subtitle':formatted_subtitle(candidate.ref,candidate.subtitle),
                               'center':legacy._as_dict(candidate.center)['coordinates']}
            return None,{'error':'road_not_found','hint':hint,'reason':'nearest_same_name_match' if hint else 'supply_saved_name_and_center' if not(name and center) else 'no_same_name_match'}
        if not match.ready:raise BrowseUnavailable('section_scores_not_available')
        row=conn.execute(text('select '+','.join('s.'+k for k in SUMMARY_FIELDS)+
            (',s.hairpin_count' if cfg.SHOW_HAIRPINS else '')+''',s.road_id::text as uuid_id,
            ST_AsGeoJSON(coalesce(d.full_geom,r.geom),7)::json as geometry,ST_AsGeoJSON(r.center)::json as center,
            d.heatmap_segments,d.metrics,r.properties from road_search s join roads r on r.id=s.road_id
            left join road_details d on d.road_id=r.id where s.road_id=cast(:road_uuid as uuid)'''),{'road_uuid':road_uuid}).first()
        if row.heatmap_segments is None:raise BrowseUnavailable('section_display_runs_not_available')
        result=serialize(row)
        metrics=legacy._as_dict(row.metrics) or {}
        if not metrics.get('display_runs') or not legacy._heatmap_from_json(row.heatmap_segments):
            raise BrowseUnavailable('section_display_runs_not_available')
        result.update(display_runs=metrics.get('display_runs') or [],heatmap_segments=legacy._heatmap_from_json(row.heatmap_segments),
            best_stretch={'start_m':row.best_stretch_start_m,'end_m':row.best_stretch_end_m},
            continues={'prev':None,'next':None},attributes={k:getattr(row,k) for k in ATTRIBUTES})
        result['twisty_plus_share']=sum(b-a for a,b,bucket in result['display_runs'] if bucket>=3)/row.scored_length_m
        ways=(legacy._as_dict(row.properties) or {}).get('way_attributes') or []
        result['attributes']['seasonal_notes']=sorted({f'{k}: {v}' for w in ways for k,v in w.get('tags',{}).items()
                                                     if 'seasonal' in k or 'conditional' in k})
        for direction,section in [('prev',row.prev_section_id),('next',row.next_section_id)]:
            if section:
                next_row=conn.execute(text('''select s.section_id,s.title,s.subtitle,s.ref from roads r
                  join road_search s on s.road_id=r.id where r.stable_id=:id'''),{'id':section}).first()
                if next_row:result['continues'][direction]={'id':next_row.section_id,'title':next_row.title,'subtitle':formatted_subtitle(next_row.ref,next_row.subtitle)}
        return result,None


SEARCH_CAP = 400  # Candidate sections per relevance tier; common names stop here.


def _serving_search(conn,params,route_query,mode):
    """Two phases on road_browse. Pick the 20 stretches from capped candidates
    per tier (exact, prefix, substring), then twistiest first within a tier, then
    aggregate only those stretches' matching sections."""
    normalized="regexp_replace(b.ref,'[ -]','','g')"
    literal='b.road_name ilike :pattern or b.ref ilike :pattern'
    # Rank 0: the road's ref IS the query ("US 34" for "US-34"); rank 1: its ref list
    # carries it ("IA 27;…;US 34"). Both are ordered by matched length, below.
    exact_ref=[(0,'lower(b.ref)=lower(:q)')]
    if route_query:
        literal+=f' or {normalized} ilike :compact_pattern'
        exact_ref+=[(0,f"{normalized} ilike :compact_pattern and lower({normalized})=lower(:compact)"),
                    (1,f"{normalized} ilike :compact_pattern and lower(:compact)=any(string_to_array(lower({normalized}),';'))")]
    # v1 polish (F5 QA N1): an exact route ref ("CO-72", "US 550") names a road, so
    # its tier comes first and is ordered by the stretch's matched length: the
    # highway itself before in-town fragments that carry the same ref. Exact names
    # follow, twistiest first. All exact tiers read the (ref, rank) and (name, rank)
    # indexes; prefix/substring tiers stop at the cap in index order, as in A2.
    tiers=[*((rank,clause,'order by b.rank_pos') for rank,clause in exact_ref),
           (2,'lower(b.road_name)=lower(:q)','order by b.rank_pos'),
           (3,'lower(b.road_name) like lower(:prefix) or lower(b.ref) like lower(:prefix)',''),
           (4,literal,'')]
    candidates=' union all '.join(f'(select b.parent_stretch_id,{rank} as rank,b.peak_density,b.length_mi from road_browse b where {where} {order} limit :cap)'
                                  for rank,where,order in tiers)
    aggregate='''select b.parent_stretch_id as id,min(b.title) as title,
          ST_AsGeoJSON(ST_Centroid(ST_Collect(b.center)))::json as center,
          jsonb_agg(jsonb_build_object('id',b.section_id,'title',b.title,'subtitle',b.subtitle,'ref',b.ref,
          'length_mi',b.length_mi,'label_step',b.label_step) order by b.path_index,b.section_index) as sections'''
    rows=conn.execute(text(f'''with c as ({candidates}),
        top as (select parent_stretch_id,min(rank) as rank,max(peak_density) as peak,
            case when min(rank)<=1 then sum(length_mi) filter (where rank<=1) end as ref_length from c group by parent_stretch_id
          order by min(rank),ref_length desc nulls last,max(peak_density) desc,parent_stretch_id limit 20)
        {aggregate} from top join road_browse b on b.parent_stretch_id=top.parent_stretch_id where ({literal})
        group by b.parent_stretch_id order by min(top.rank),max(top.ref_length) desc nulls last,max(top.peak) desc,min(b.title),b.parent_stretch_id'''),
        {**params,'cap':SEARCH_CAP}).all()
    if not rows and mode:
        rows=_fuzzy_fallback(conn,f'''{aggregate} from road_browse b where :q <% b.road_name
          group by b.parent_stretch_id order by max(similarity(:q,b.road_name)) desc,max(word_similarity(:q,b.road_name)) desc,min(b.title),b.parent_stretch_id limit 20''',params)
    return rows


# v1 polish (orch ruling on QA N1): a query no tier matches falls back to fuzzy names.
# On the capped full-US DB that scan took 2.6-4.5 s ("WA-20"), holding the API's one
# worker. It is now index-bound (name trigram GIN only, word similarity >= 0.7, which
# keeps typos such as "Lokout Moutain Road" (0.71) and partial names such as "Peak to
# Peak" -> "Peak-to-Peak Highway" (1.0)), ranked by whole-name similarity so the
# closest name leads, and budgeted; a fallback that runs out returns
# no roads, and the search response still carries places.
FUZZY_FLOOR = 0.7
FUZZY_BUDGET_MS = 400


def _fuzzy_fallback(conn,sql,params):
    savepoint=conn.begin_nested()
    try:
        conn.execute(text(f'set local statement_timeout={FUZZY_BUDGET_MS}; set local pg_trgm.word_similarity_threshold={FUZZY_FLOOR};'
                          ' set local max_parallel_workers_per_gather=0'))
        rows=conn.execute(text(sql),params).all()
        savepoint.commit()
    except DBAPIError as exc:
        savepoint.rollback()
        if '57014' not in (getattr(exc.orig,'sqlstate',None),getattr(exc.orig,'pgcode',None)):raise
        rows=[]
    conn.execute(text('set local statement_timeout to default; set local pg_trgm.word_similarity_threshold to default;'
                      ' set local max_parallel_workers_per_gather to default'))
    return rows


def search_roads(query):
    with legacy.get_engine().connect() as conn:
        require_ready(conn)
        engine=conn.engine;now=time.monotonic()
        cached=_trgm_cache.get(engine)
        if not cached or now-cached[0]>=60:
            mode=bool(conn.execute(text("""select exists(select 1 from pg_extension where extname='pg_trgm')
              and (select count(*) from pg_indexes where schemaname=current_schema()
              and indexname in ('road_search_name_trgm_idx','road_search_ref_trgm_idx','road_search_compact_ref_trgm_idx'))=3""")).scalar_one())
            _trgm_cache[engine]=(now,mode)
        else:mode=cached[1]
        escaped=query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        compact=escaped.replace(' ','').replace('-','')
        route_query=bool(re.fullmatch(r'(?:I|US|[A-Z]{2})[ -]*\d+[A-Z]?',query.strip(),re.I))
        normalized="regexp_replace(s.ref,'[ -]','','g')"
        literal='s.road_name ilike :pattern or s.ref ilike :pattern'
        if route_query:literal+=f' or {normalized} ilike :compact_pattern'
        # Group relevance before LIMIT. Fuzzy results are a fallback only; they
        # must never displace a real substring match from the first page.
        rank=f'''case when lower(s.road_name)=lower(:q) or lower(s.ref)=lower(:q)
          or lower(:compact)=any(string_to_array(lower({normalized}),';')) then 0
          when s.road_name ilike :prefix or s.ref ilike :prefix then 1 else 2 end'''
        select='''select s.parent_stretch_id as id,min(s.title) as title,
          ST_AsGeoJSON(ST_Centroid(ST_Collect(r.center)))::json as center,
          jsonb_agg(jsonb_build_object('id',s.section_id,'title',s.title,'subtitle',s.subtitle,'ref',s.ref,
          'length_mi',s.length_mi,'label_step',s.label_step) order by r.path_index,s.section_index) as sections
          from road_search s join roads r on r.id=s.road_id where '''+READY+' and '
        params={'q':query,'pattern':'%'+escaped+'%','prefix':escaped+'%',
                'compact':compact,'compact_pattern':'%'+compact+'%'}
        if serving(conn):
            rows=_serving_search(conn,params,route_query,mode)
        else:
            statement=text(select+'('+literal+') group by s.parent_stretch_id order by min('+rank+'),min(s.title),s.parent_stretch_id limit 20')
            rows=conn.execute(statement,params).all()
        if not rows and mode and not serving(conn):
            rows=_fuzzy_fallback(conn,select+':q <% s.road_name group by s.parent_stretch_id order by max(similarity(:q,s.road_name)) desc,max(word_similarity(:q,s.road_name)) desc,min(s.title),s.parent_stretch_id limit 20',params)
        results=[]
        for r in rows:
            for section in r.sections:
                section['subtitle']=formatted_subtitle(section.get('ref'),section['subtitle'])
            results.append({'id':r.id,'title':r.title,'center':legacy._as_dict(r.center)['coordinates'],'sections':r.sections})
        return results,('trigram' if mode else 'ilike')
