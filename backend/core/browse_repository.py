"""Section-only browse contract. Legacy repository retains its old DTOs."""
import json
import time
import weakref
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from . import road_repository as legacy, score_config as cfg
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


def require_ready(conn):
    columns=legacy.available_columns(conn)
    required=(*cfg.SCORE_COLUMNS,*SECTION_FIELDS,*ATTRIBUTES)
    if not all((table,k) in columns for table in ('roads','road_search') for k in required):
        raise BrowseUnavailable('section_schema_not_available')
    if not conn.execute(text(f'select exists(select 1 from road_search s where {READY})')).scalar_one():
        raise BrowseUnavailable('section_dataset_not_available')


def where(filters):
    clauses=[READY,'s.bbox && ST_MakeEnvelope(:west,:south,:east,:north,4326)',
             'ST_Intersects(r.geom,ST_MakeEnvelope(:west,:south,:east,:north,4326))',
             's.label_step>=:min_step','s.length_mi>=:min_len_mi']
    if filters['paved_only']:
        clauses.extend(["s.surface_class in ('paved','mostly_paved')",'s.unpaved_share<:unpaved_limit','s.unknown_share<:unknown_limit'])
    if filters['lanes_2plus']:clauses.append('s.lanes_min>=2')
    if filters['road_types']:clauses.append('s.highway_dominant=any(:road_types)')
    return ' and '.join(clauses)


def parameters(filters):
    west,south,east,north=filters['bbox']
    origin=filters.get('origin')
    return {**filters,'west':west,'south':south,'east':east,'north':north,
            'origin_lon':origin[0] if origin else None,'origin_lat':origin[1] if origin else None,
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
    ref=display_ref(row.ref)
    result['subtitle']=(ref+' · ' if ref else '')+row.subtitle.rsplit(' · ',1)[-1]
    result['estimated_drive_time_min']=row.length_mi/(row.avg_speed_kph*.621371)*60 if row.avg_speed_kph else None
    result['estimated_time_away_min']=result['distance_mi']/45*60 if result['distance_mi'] is not None else None
    if cfg.SHOW_HAIRPINS:result['hairpin_count']=int(row.hairpin_count)
    return result


def _count(conn,filters):
    return int(conn.execute(text('select count(*) from road_search s join roads r on r.id=s.road_id where '+where(filters)),parameters(filters)).scalar_one())


def browse(filters):
    with legacy.get_engine().connect() as conn:
        require_ready(conn)
        count=_count(conn,filters)
        suggestion=None
        if count==0:
            candidates=[]
            for key,value,label in [('min_len_mi',0.,'Any length'),('min_step',1,'Any twistiness'),
                                    ('lanes_2plus',False,'Any width'),('road_types',[],'Any road type'),('paved_only',False,'Any surface')]:
                if filters[key]!=value:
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
    return {'roads':rows,'count':count,'truncated':filters['zoom']<=7 or (not filters['count_only'] and count>len(rows)),
            'suggestion':suggestion,'count_only':filters['count_only']}


def detail(identifier,name=None,center=None):
    with legacy.get_engine().connect() as conn:
        require_ready(conn)
        match=conn.execute(text('''select s.section_id,('''+READY+''') as ready
          from road_search s join roads r on r.id=s.road_id
          where s.section_id=:id or r.id::text=:id or s.path_id=:id or s.parent_stretch_id=:id
          order by case when s.section_id=:id or r.id::text=:id then 0 else 1 end,
            r.path_index,s.section_index,s.section_id limit 1'''),
          {'id':identifier}).first()
        if match is None:
            hint=None
            if name and center:
                candidate=conn.execute(text('''select s.section_id,s.title,s.subtitle,ST_AsGeoJSON(r.center)::json as center
                  from road_search s join roads r on r.id=s.road_id where '''+READY+'''
                  and (lower(s.road_name)=lower(:name) or lower(s.ref)=lower(:name)
                    or regexp_replace(lower(:name),'[ -]','','g')=any(string_to_array(regexp_replace(lower(s.ref),'[ -]','','g'),';')))
                  order by ST_Distance(r.center::geography,ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography),s.section_id limit 1'''),
                  {'name':name,'lon':center[0],'lat':center[1]}).first()
                if candidate:hint={'id':candidate.section_id,'name':candidate.title,'subtitle':candidate.subtitle,
                                   'center':legacy._as_dict(candidate.center)['coordinates']}
            return None,{'error':'road_not_found','hint':hint,'reason':'nearest_same_name_match' if hint else 'supply_saved_name_and_center' if not(name and center) else 'no_same_name_match'}
        if not match.ready:raise BrowseUnavailable('section_scores_not_available')
        row=conn.execute(text('select '+','.join('s.'+k for k in SUMMARY_FIELDS)+
            (',s.hairpin_count' if cfg.SHOW_HAIRPINS else '')+''',s.road_id::text as uuid_id,
            ST_AsGeoJSON(coalesce(d.full_geom,r.geom),7)::json as geometry,ST_AsGeoJSON(r.center)::json as center,
            d.heatmap_segments,d.metrics,r.properties from road_search s join roads r on r.id=s.road_id
            left join road_details d on d.road_id=r.id where s.section_id=:id'''),{'id':match.section_id}).first()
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
                next_row=conn.execute(text('select section_id,title,subtitle from road_search where section_id=:id'),{'id':section}).first()
                if next_row:result['continues'][direction]={'id':next_row.section_id,'title':next_row.title,'subtitle':next_row.subtitle}
        return result,None


def search_roads(query):
    with legacy.get_engine().connect() as conn:
        require_ready(conn)
        engine=conn.engine;now=time.monotonic()
        cached=_trgm_cache.get(engine)
        if not cached or now-cached[0]>=60:
            mode=bool(conn.execute(text("""select exists(select 1 from pg_extension where extname='pg_trgm')
              and (select count(*) from pg_indexes where schemaname=current_schema()
              and indexname in ('road_search_name_trgm_idx','road_search_ref_trgm_idx'))=2""")).scalar_one())
            _trgm_cache[engine]=(now,mode)
        else:mode=cached[1]
        fuzzy=' or s.road_name % :q or s.ref % :q' if mode else ''
        escaped=query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        statement=text('''select s.parent_stretch_id as id,min(s.title) as title,
          ST_AsGeoJSON(ST_Centroid(ST_Collect(r.center)))::json as center,
          jsonb_agg(jsonb_build_object('id',s.section_id,'title',s.title,'subtitle',s.subtitle,'ref',s.ref,
          'length_mi',s.length_mi,'label_step',s.label_step) order by r.path_index,s.section_index) as sections
          from road_search s join roads r on r.id=s.road_id where '''+READY+'''
          and (s.road_name ilike :pattern or s.ref ilike :pattern or regexp_replace(s.ref,'[ -]','','g') ilike :compact_pattern'''+fuzzy+''')
          group by s.parent_stretch_id order by min(s.title),s.parent_stretch_id limit 20''')
        results=[]
        for r in conn.execute(statement,{'q':query,'pattern':'%'+escaped+'%',
                   'compact_pattern':'%'+escaped.replace(' ','').replace('-','')+'%'}).all():
            for section in r.sections:
                ref=display_ref(section.get('ref'))
                if ref:section['subtitle']=ref+' · '+section['subtitle'].rsplit(' · ',1)[-1]
            results.append({'id':r.id,'title':r.title,'center':legacy._as_dict(r.center)['coordinates'],'sections':r.sections})
        return results,('trigram' if mode else 'ilike')
