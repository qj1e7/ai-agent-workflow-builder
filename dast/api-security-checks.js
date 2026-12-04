// Custom passive checks for JSON APIs and nginx reverse proxy responses.
// Alert IDs 990001-990002 inherit fail-by-default behavior from dast/zap-rules.conf.

function scan(ps, msg, src) {
  var uri = msg.getRequestHeader().getURI().toString();
  var status = msg.getResponseHeader().getStatusCode();
  var contentType = msg.getResponseHeader().getHeader("Content-Type") || "";
  var body = msg.getResponseBody().toString();

  // Check for leaked internal container hostnames or stack traces in responses
  var leakPatterns = [
    { regex: /platform-api:8000/i, name: "Internal Upstream Hostname Leaked" },
    { regex: /portal:8080/i, name: "Internal Portal Hostname Leaked" },
    {
      regex: /Traceback \(most recent call last\):/,
      name: "Python Stack Trace Leaked",
    },
    { regex: /"stackTrace"\s*:/i, name: "JSON Stack Trace Field Leaked" },
  ];

  for (var i = 0; i < leakPatterns.length; i++) {
    if (leakPatterns[i].regex.test(body)) {
      ps.newAlert()
        .setPluginId(990001)
        .setRisk(2) // Medium
        .setConfidence(3) // High
        .setName(leakPatterns[i].name)
        .setDescription(
          "The response leaked internal infrastructure details or stack traces.",
        )
        .setEvidence(body.match(leakPatterns[i].regex)[0])
        .setSolution(
          "Strip upstream hostnames and stack traces in nginx and API error handlers.",
        )
        .setCweId(209)
        .raise();
      break;
    }
  }

  // Ensure authenticated JSON API responses disable caching
  if (
    contentType.indexOf("application/json") !== -1 &&
    status >= 200 &&
    status < 300
  ) {
    var cacheControl = (
      msg.getResponseHeader().getHeader("Cache-Control") || ""
    ).toLowerCase();
    if (cacheControl.indexOf("no-store") === -1) {
      ps.newAlert()
        .setPluginId(990002)
        .setRisk(1) // Low
        .setConfidence(3) // High
        .setName("API Response Missing Cache-Control: no-store")
        .setDescription(
          "Authenticated JSON API responses should include Cache-Control: no-store to prevent shared cache leaks.",
        )
        .setEvidence(cacheControl || "<missing Cache-Control header>")
        .setSolution("Add 'Cache-Control: no-store' to API responses.")
        .setCweId(524)
        .raise();
    }
  }
}
