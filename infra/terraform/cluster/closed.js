// CloudFront Function, filled in by public.tf. Lets visitors through during opening hours, otherwise says when to come back.
function handler(event) {
  var minutes = Math.floor(Date.now() / 60000 + 330) % 1440;   // of the day in India (UTC+5:30)
  // The node needs the first 10 minutes to start everything
  if (minutes >= ${open} * 60 + 10 && minutes < ${close} * 60) return event.request;
  return {
    statusCode: 503,
    statusDescription: 'Closed',
    headers: { 'content-type': { value: 'text/html; charset=utf-8' }, 'cache-control': { value: 'no-store' } },
    body: '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width"><title>Self-Heal is asleep</title>' +
      '<body style="font-family:system-ui;max-width:36em;margin:15vh auto;padding:0 1em;line-height:1.5">' +
      '<h1>The demo is asleep</h1><p>It runs on free credits, so it is open daily from ${open}:10 to ${close}:00 India time (UTC+5:30).</p>' +
      '<p><a href="https://youtu.be/EfQffGkd3yE">Watch the video</a> or ' +
      '<a href="https://github.com/siddanthosalli99/Self-Heal">read the code</a>.</p>'
  };
}
