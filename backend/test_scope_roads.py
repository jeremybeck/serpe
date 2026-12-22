import json
import math
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import sqlite3
from pipeline.scope_roads import keep, scope
from pipeline.score_roads import prepare_reference,reference_percentile


@pytest.mark.parametrize('highway,score,length,expected', [
    ('primary',0,0,True), ('unclassified',None,None,True),
    ('residential',50,.5,True), ('residential',49.999,.5,False),
    ('residential',50,.4999,False), ('residential',None,1,False),
    ('residential',math.nan,1,False), ('residential',75,math.inf,False)])
def test_strict_boundaries(highway,score,length,expected):
    assert keep(dict(highway=highway,score_0_100=score,length_mi=length)) is expected


def test_scope_uses_physical_length_instead_of_mercator_length():
    row=dict(highway='residential',score_0_100=50,length_mi=.7,scored_length_m=.4*1609.344)
    assert not keep(row)
    row['scored_length_m']=.5*1609.344
    assert keep(row)


def test_scope_artifact_preserves_schema_and_accounts_for_every_class(tmp_path):
    rows=[dict(highway=h,score_0_100=s,length_mi=l,path_id=str(i)) for i,(h,s,l) in enumerate([
        ('primary',0,1),('residential',49,1),('residential',50,.5),('unclassified',0,.1)])]
    source=tmp_path/'source.parquet';output=tmp_path/'strict.parquet'
    pq.write_table(pa.Table.from_pylist(rows),source)
    result=scope(source,output)
    assert pq.read_table(output).to_pylist()==[rows[i] for i in (0,2,3)]
    assert result['counts_by_highway']['residential']=={'kept':1,'dropped':1}
    assert result['kept_paths']+result['dropped_paths']==result['input_paths']==4
    assert json.loads(output.with_suffix('.scope.json').read_text())==result


def test_reduced_dataset_does_not_renormalize_original_percentiles(tmp_path):
    source=tmp_path/'reference.parquet'
    pq.write_table(pa.Table.from_pylist([dict(path_id=p,peak_density=d,curvy_length_m=1.,score_0_100=s)
        for p,d,s in [('dropped',10.,0.),('kept',30.,50.),('best',50.,100.)]]),source)
    with sqlite3.connect(':memory:') as conn:
        artifact=tmp_path/'reference-copy.parquet'
        prepare_reference(conn,source,artifact)
        assert pq.read_table(artifact).to_pylist()==pq.read_table(source).to_pylist()
        assert reference_percentile(conn,dict(path_id='kept',peak_density=30.,curvy_length_m=1.))==50.
        assert reference_percentile(conn,dict(path_id='new-section',peak_density=20.,curvy_length_m=1.))==50.
        assert reference_percentile(conn,dict(path_id='new-section',peak_density=55.,curvy_length_m=1.))==100.
