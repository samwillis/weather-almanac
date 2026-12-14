const {test} = require('node:test');
const assert = require('node:assert/strict');
const {consumeBriefingEvents} = require('../static/briefing-stream.js');

const frame = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
function body(text, size = 1) {
  const bytes = new TextEncoder().encode(text);
  return new ReadableStream({start(controller) {
    for (let i=0; i<bytes.length; i+=size) controller.enqueue(bytes.slice(i,i+size));
    controller.close();
  }});
}

test('renders deltas split across arbitrary UTF-8 and event boundaries', async () => {
  const text = frame('meta',{model:'test'}) + frame('delta',{text:'A café ⛅'}) + frame('delta',{text:' today.'}) + frame('done',{cached:false});
  for (const size of [1,7,1024]) {
    const events=[];
    await consumeBriefingEvents(body(text,size),(event,data)=>events.push({event,data}));
    assert.equal(events.filter(x=>x.event==='delta').map(x=>x.data.text).join(''),'A café ⛅ today.');
    assert.equal(events.at(-1).event,'done');
  }
});

test('accepts CRLF and a cached full-text response', async () => {
  const events=[];
  const text = (frame('meta',{cached:true}) + frame('delta',{text:'Saved text'}) + frame('done',{cached:true})).replaceAll('\n','\r\n');
  await consumeBriefingEvents(body(text),(event,data)=>events.push({event,data}));
  assert.equal(events[1].data.text,'Saved text');
  assert.equal(events.at(-1).data.cached,true);
});

test('rejects a connection that closes before a done event', async () => {
  await assert.rejects(consumeBriefingEvents(body(frame('delta',{text:'Partial'})),()=>{}),/before the briefing finished/);
});

test('reports stream errors after already-displayed partial text', async () => {
  let displayed='';
  const text=frame('delta',{text:'Partial'})+frame('error',{message:'Try again'});
  await assert.rejects(consumeBriefingEvents(body(text),(event,data)=>{if(event==='delta')displayed+=data.text;}),/Try again/);
  assert.equal(displayed,'Partial');
});
