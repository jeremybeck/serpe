import { describe,it,expect } from 'vitest';
import { roadStyle,roadPositions } from './roadStyle';
describe('fixed road encodings',()=>{
  const approved=[['#9AA0A6',2],['#FAD33D',3],['#D9600B',4],['#A01040',5],['#3A0E60',5]];
  it.each(approved.map(([color,weight],i)=>[i+1,color,weight]))('step %i always has the approved colour/weight', (label_step,color,weight)=>{
    expect(roadStyle({label_step,surface_class:'paved'})).toMatchObject({color,weight,opacity:1});
  });
  it('uses opacity for dirt/mixed and dashes for unknown, preserving step colour',()=>{
    for(const surface_class of ['unpaved','mixed'])expect(roadStyle({label_step:4,surface_class})).toMatchObject({color:'#A01040',opacity:.45});
    expect(roadStyle({label_step:3,surface_class:'unknown'})).toMatchObject({color:'#D9600B',opacity:1,dashArray:'8 6'});
    for(const label_step of [0,6,null,undefined])expect(roadStyle({label_step})).toBeNull();
  });
});
describe('road geometry positions',()=>{
  it('converts lon/lat to Leaflet lat/lon without mutating the API geometry',()=>{
    const geometry={type:'LineString',coordinates:[[-105,39,2000],[-106,40,2200]]};
    expect(roadPositions(geometry)).toEqual([[[39,-105],[40,-106]]]);
    expect(geometry.coordinates[0]).toEqual([-105,39,2000]);
  });
  it('keeps disconnected MultiLineString parts separate',()=>{
    expect(roadPositions({type:'MultiLineString',coordinates:[[[-1,2],[-3,4]],[[5,6],[7,8]]]})).toEqual([[[2,-1],[4,-3]],[[6,5],[8,7]]]);
  });
  it('has no painted positions for missing or unsupported geometry',()=>{
    for(const geometry of [undefined,null,{type:'Polygon',coordinates:[]}])expect(roadPositions(geometry)).toEqual([]);
    expect(roadPositions({type:'LineString',coordinates:[]})).toEqual([[]]);
  });
});
