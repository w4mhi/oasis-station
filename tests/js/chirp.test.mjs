// The core CHIRP plan (web/js/chirp.js): read with the repeater each channel needs, written back as CHIRP's.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as C from '../../src/oasis/web/js/chirp.js';

const PLAN = `﻿Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,DtcsCode,DtcsPolarity,Mode,TStep,Skip,Comment
0,"Club, repeater",444.525000,+,5.000000,Tone,103.5,88.5,023,NN,FM,5.00,,The club
1,Simplex,146.520000,,0.600000,,88.5,88.5,023,NN,NFM,5.00,,
2,Linked,442.900000,+,5.000000,TSQL,88.5,127.3,023,NN,FM,5.00,,
3,DCS one,145.230000,-,0.600000,DTCS,88.5,88.5,047,NN,FM,5.00,,
4,,147.000000,+,0.600000,,88.5,88.5,023,NN,FM,5.00,,
5,Split,145.500000,split,146.000000,,88.5,88.5,023,NN,DV,5.00,,
`;

test('a plan is read with its repeaters: duplex, offset, the tone only where Tone says', () => {
  const r = C.parse(PLAN);
  assert.equal(r.channels.length, 5);                        // the unnamed row is CHIRP's padding
  const m = C.toMemories(r.channels);
  assert.deepEqual(m[0], { f: 444525000, mode: 'FM', name: 'Club, repeater', shift: '+', offset: 5000000, tone_mode: 'TONE', tone: 1035, ch: 0 });
  assert.deepEqual(m[1], { f: 146520000, mode: 'FM', name: 'Simplex', shift: 'S', offset: 0, tone_mode: 'OFF', tone: 1000, ch: 1 });
  assert.equal(m[2].tone_mode, 'TSQL'); assert.equal(m[2].tone, 1273);
  assert.equal(m[3].tone_mode, 'OFF');                       // DTCS: no tone here
  assert.equal(m[4].shift, 'S'); assert.equal(m[4].mode, 'DV');   // split is not a shift
});

test('what is not a plan says so, never an empty list', () => {
  const tr = (k, v) => `${k}${v ? `:${v.columns}` : ''}`;
  assert.equal(C.parse('', tr).error, 'chirp.empty');
  assert.equal(C.parse('a,b\n1,2', tr).error.startsWith('chirp.missing_columns:Location'), true);
  assert.equal(C.parse(PLAN.split('\n')[0], tr).error, 'chirp.no_channels');   // the header alone
});

test('the memories are written back as CHIRP reads them, and read again the same', () => {
  const mems = C.toMemories(C.parse(PLAN).channels);
  const csv = C.exportCsv(mems);
  assert.ok(csv.startsWith('Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,DtcsCode,DtcsPolarity,Mode,TStep'));
  assert.ok(csv.includes('0,"Club, repeater",444.525000,+,5.000000,Tone,103.5,88.5,023,NN,FM,5.00'));
  assert.deepEqual(C.toMemories(C.parse(csv).channels), mems);
  assert.equal(C.exportCsv([]).trim(), csv.split('\n')[0]);
});

test('a channel keeps its Location: shown as its number, written back at it', () => {
  const plan = 'Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,Mode\n12,Twelve,146.520000,,0,,88.5,88.5,FM\nx,NoLoc,146.550000,,0,,88.5,88.5,FM\n';
  const m = C.toMemories(C.parse(plan).channels);
  assert.equal(m[0].ch, 12);
  assert.ok(!('ch' in m[1]));                                     // no Location: none invented
  const csv = C.exportCsv(m).split('\n');
  assert.ok(csv[1].startsWith('12,Twelve,') && csv[2].startsWith('1,NoLoc,'));   // its Location, else its place
});
