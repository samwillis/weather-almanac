// The same parser is used by the browser and the dependency-free Node tests.
async function consumeBriefingEvents(body, onEvent) {
  if (!body) throw new Error('Your browser could not read the briefing stream.');
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let eventName = 'message';
  let dataLines = [];
  let completed = false;

  function line(value) {
    value = value.replace(/\r$/, '');
    if (!value) {
      if (dataLines.length) {
        const data = JSON.parse(dataLines.join('\n'));
        if (eventName === 'error') throw new Error(data.message || 'The briefing was interrupted.');
        onEvent(eventName, data);
        if (eventName === 'done') completed = true;
      }
      eventName = 'message';
      dataLines = [];
    } else if (value.startsWith('event:')) {
      eventName = value.slice(6).trimStart();
    } else if (value.startsWith('data:')) {
      dataLines.push(value.slice(5).replace(/^ /, ''));
    }
  }

  try {
    while (!completed) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream:true});
      let newline;
      while (!completed && (newline = buffer.indexOf('\n')) !== -1) {
        line(buffer.slice(0, newline));
        buffer = buffer.slice(newline + 1);
      }
    }
    if (!completed) throw new Error('The connection closed before the briefing finished. Please try again.');
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

if (typeof module !== 'undefined') module.exports = {consumeBriefingEvents};
