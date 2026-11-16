import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';

const source = await readFile(new URL('../../src/football_sequence_search/assets/replay.js', import.meta.url), 'utf8');
const { stateAt, createPlaybackClock } = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));

function segment(index, overrides = {}) {
  return {
    segment_index: index, event_index: index + 1, team_id: 779, player_id: 1,
    player_name: 'First Player', type_name: 'Pass', kind: 'motion',
    start_ms: index * 1000, end_ms: (index + 1) * 1000, play_duration_ms: 1000,
    start: [10 + index * 10, 20], end: [20 + index * 10, 20],
    matched_step: index + 1, instant: false, reset_before: false,
    observed_position: null, ownership_confirmed: false, ...overrides,
  };
}

function timeline(segments) {
  return {
    target_team_id: 779, playback_duration_ms: segments.at(-1)?.end_ms || 0,
    players: [{id: 1, name: 'First Player', color: '#123456'}, {id: 2, name: 'Second Player', color: '#abcdef'}],
    segments,
  };
}

test('Pass moves the ball but keeps its actor at the recorded start', () => {
  const frame = stateAt(timeline([segment(0)]), 500);
  assert.deepEqual(frame.ball.position, [15, 20]);
  assert.deepEqual(frame.players[0].position, [10, 20]);
  assert.equal(frame.players[0].active, true);
  assert.equal(frame.ball.carrier_id, null);
});

test('Carry moves both actor and ball; source y is not inverted', () => {
  const frame = stateAt(timeline([segment(0, {type_name: 'Carry', start: [0,0], end: [120,80]})]), 250);
  assert.deepEqual(frame.ball.position, [30, 20]);
  assert.deepEqual(frame.players[0].position, [30, 20]);
  assert.equal(frame.ball.carrier_id, 1);
});

test('Shot moves only the ball, including its recorded last endpoint', () => {
  const data = timeline([segment(0, {type_name: 'Shot', start: [100,30], end: [120,40]})]);
  assert.deepEqual(stateAt(data, 500).ball.position, [110,35]);
  const end = stateAt(data, 1000);
  assert.deepEqual(end.ball.position, [120,40]);
  assert.deepEqual(end.players[0].position, [100,30]);
});

test('Intended recipient is never placed or given ownership before observation', () => {
  const data = timeline([segment(0, {recipient_id:2, recipient_name:'Second Player'})]);
  assert.equal(stateAt(data, 999).players.some(player => player.id === 2), false);
  assert.equal(stateAt(data, 1000).ball.carrier_id, null);
});

test('Actual own receipt cue confirms an observed player at its source position', () => {
  const data = timeline([
    segment(0),
    segment(1, {kind:'cue', type_name:'Ball Receipt*', player_id:2, ownership_confirmed:true, observed_position:[20,20], start:null,end:null}),
  ]);
  const frame = stateAt(data, 1500);
  assert.equal(frame.ball.carrier_id, 2);
  assert.deepEqual(frame.players.find(player => player.id === 2).position,[20,20]);
  assert.equal(frame.players.find(player => player.id === 1).last_known,true);
});

test('An observed receipt without a known player updates only the ball position', () => {
  for (const ownership of [false, true]) {
    const data = timeline([
      segment(0),
      segment(1, {kind:'cue', type_name:'Ball Receipt*', player_id:null,
        ownership_confirmed:ownership, observed_position:[35,40], start:null, end:null}),
    ]);
    const frame = stateAt(data,1500);
    assert.deepEqual(frame.ball.position,[35,40]);
    assert.equal(frame.ball.carrier_id,null);
    assert.equal(frame.ball.last_known,false);
    assert.deepEqual(frame.players.map(player=>player.id),[1]);
    assert.equal(frame.players[0].last_known,true);
  }
});

test('Opponent/unsupported jump clears ball and stale actor positions', () => {
  const data = timeline([segment(0),segment(1,{kind:'jump',team_id:771,player_id:99,start:null,end:null,reset_before:true})]);
  const frame = stateAt(data, 1500);
  assert.equal(frame.ball,null);
  assert.deepEqual(frame.players,[]);
  assert.equal(frame.paths.length,1);
});

test('A missing-position jump never creates a path between valid events', () => {
  const data = timeline([
    segment(0), segment(1,{kind:'jump',start:null,end:null}),
    segment(2,{type_name:'Carry',player_id:2,start:[100,50],end:[110,60]}),
  ]);
  const frame = stateAt(data,2500);
  assert.deepEqual(frame.paths.map(path => path.event_index),[1,3]);
  assert.deepEqual(frame.ball.position,[105,55]);
  assert.equal(frame.paths.some(path => path.start[0]===20 && path.end[0]===100),false);
});

test('Instant zero-duration action jumps immediately without fake interpolation', () => {
  const frame = stateAt(timeline([segment(0,{instant:true,type_name:'Carry'})]),1);
  assert.deepEqual(frame.ball.position,[20,20]);
  assert.deepEqual(frame.players[0].position,[20,20]);
});

test('Unknown/opponent motion is never drawn even if coordinates are supplied', () => {
  const frame = stateAt(timeline([segment(0,{team_id:771})]),500);
  assert.equal(frame.ball,null);
  assert.deepEqual(frame.players,[]);
  assert.deepEqual(frame.paths,[]);
});

test('Direct seek is deterministic, does not depend on playback history, and preserves input', () => {
  const data = timeline([segment(0),segment(1,{type_name:'Carry',player_id:2}),segment(2,{type_name:'Shot',player_id:2})]);
  const before = JSON.stringify(data);
  const direct = stateAt(data,2500);
  for(let time=0;time<=2500;time+=25) stateAt(data,time);
  assert.deepEqual(stateAt(data,2500),direct);
  stateAt(data,100); stateAt(data,2900);
  assert.deepEqual(stateAt(data,2500),direct);
  assert.equal(JSON.stringify(data),before);
  assert.equal(direct.players.find(player=>player.id===2).color,'#abcdef');
});

test('Empty and out-of-range playback requests are clamped', () => {
  assert.equal(stateAt(timeline([]),-10).segment_index,-1);
  const data=timeline([segment(0)]);
  assert.equal(stateAt(data,-100).time_ms,0);
  assert.equal(stateAt(data,2000).time_ms,1000);
  assert.deepEqual(stateAt(data,2000).ball.position,[20,20]);
});

test('Pause, seek, speed and restart affect only the presentation clock', () => {
  const clock=createPlaybackClock(1000);
  clock.play(100);
  assert.equal(clock.getTime(300),200);
  clock.pause(300);
  assert.equal(clock.getTime(900),200);
  clock.seek(500,900);
  clock.setSpeed(2,900);
  clock.play(1000);
  assert.equal(clock.getTime(1100),700);
  clock.setSpeed(0.5,1100);
  assert.equal(clock.getTime(1300),800);
  assert.equal(clock.getTime(2000),1000);
  clock.pause(2000); clock.play(2100);
  assert.equal(clock.getTime(2100),0);
});
