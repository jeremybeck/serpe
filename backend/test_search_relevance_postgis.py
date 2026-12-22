"""Flagship road recall on the full Colorado build, with realistic name density."""
import os
from urllib.parse import urlsplit
import pytest
from core import road_repository as legacy,browse_repository as browse

pytestmark=pytest.mark.postgis
CASES=[('Trail Ridge Road','Trail Ridge Road'),('Trail Ridge','Trail Ridge Road'),
       ('Lookout Mountain Road','Lookout Mountain Road'),('Lookout Mountain','Lookout Mountain Road'),
       ('Pikes Peak Highway','Pikes Peak Highway'),('Million Dollar Highway','Million Dollar Highway'),
       ('Million Dollar','Million Dollar Highway'),('US 550','Million Dollar Highway'),
       ('Flagstaff Road','Flagstaff Road'),('Bear Creek Road','Bear Creek Road'),
       ('Golden Gate Canyon','Golden Gate Canyon Road'),('Coal Creek Canyon','Coal Creek Canyon Drive'),
       ('CO 72','Coal Creek Canyon Drive'),('Guanella','Guanella Pass Road'),
       ('Buzzard Divide','Buzzard Divide Road'),('US-550','Million Dollar Highway')]


@pytest.fixture(autouse=True)
def colorado(monkeypatch):
    parsed=urlsplit(os.environ.get('DATABASE_URL',''))
    if not os.environ.get('DATABASE_URL') or os.environ.get('DATABASE_URL')!=os.environ.get('SERPE_BROWSE_FIXTURE_URL') and (parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55475 or parsed.path!='/serpe_a1_colorado'):
        pytest.skip('Dedicated full Colorado fixture not selected')
    for key in list(os.environ):
        if key.startswith('PG'):monkeypatch.delenv(key)
    legacy.reset_engine_cache()


@pytest.mark.parametrize('query,target',CASES)
def test_flagship_road_stays_in_first_page(query,target):
    results,mode=browse.search_roads(query)
    assert mode=='trigram'
    assert target.casefold() in {r['title'].casefold() for r in results},(query,[r['title'] for r in results])


def test_exact_name_precedes_fuzzy_and_typos_still_work():
    results,_=browse.search_roads('Lookout Mountain Road')
    assert results[0]['title']=='Lookout Mountain Road'
    typo,_=browse.search_roads('Lokout Moutain Road')
    assert typo[0]['title']=='Lookout Mountain Road'


def test_interstate_continues_and_stale_hint_use_the_selected_subtitle_policy():
    from sqlalchemy import text
    with legacy.get_engine().connect() as conn:
        rows=conn.execute(text("select section_id,ref from road_search where section_count>1 and ref ~ '(^|;)I[ -][0-9]' order by section_id")).all()
    assert rows
    for row in rows:
        selected,error=browse.detail(row.section_id)
        assert error is None and selected['subtitle'].startswith('I-')
        for neighbour in selected['continues'].values():
            if neighbour:
                other,error=browse.detail(neighbour['id'])
                assert error is None and neighbour['subtitle']==other['subtitle']
        _,stale=browse.detail('retired-interstate',name=browse.display_ref(row.ref),center=selected['center'])
        assert stale['hint']['id']==selected['id']
        assert stale['hint']['subtitle']==selected['subtitle']
