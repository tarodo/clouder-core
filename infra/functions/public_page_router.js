// CloudFront viewer-request function of the public page (infra/public_page.tf):
// www -> the bare domain, /3 -> /3/index.html.
function handler(event) {
  var req = event.request;
  var host = req.headers.host ? req.headers.host.value : '';
  if (host.indexOf('www.') === 0) {
    return {
      statusCode: 301,
      statusDescription: 'Moved Permanently',
      headers: { location: { value: 'https://' + host.slice(4) + req.uri } },
    };
  }
  var last = req.uri.split('/').pop();
  if (last === '') {
    req.uri += 'index.html';
  } else if (last.indexOf('.') < 0) {
    req.uri += '/index.html';
  }
  return req;
}
