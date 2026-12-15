// Custom passive checks for JSON APIs and nginx reverse proxy responses.
// Alert IDs 990001-990002 inherit fail-by-default behavior from dast/zap-rules.conf.

function scan(ps, msg, src) {
  var uri = msg.getRequestHeader().getURI().toString();
  var status = msg.getResponseHeader().getStatusCode();
  var responseHeaders = msg.getResponseHeader().toString();
  var contentType = msg.getResponseHeader().getHeader("Content-Type") || "";
  var body = msg.getResponseBody().toString();
  var responseSurface = responseHeaders + "\n" + body;

  // Check for leaked internal container hostnames or stack traces in response headers and bodies
  var isSeededSystemsList =
    uri.indexOf("/api/v1/settings/systems") !== -1 &&
    msg.getRequestHeader().getMethod() === "GET";

  var leakPatterns = [
    {
      regex: /platform-api:8000/i,
      name: "Internal Upstream Hostname Leaked",
      skipOnSystemsList: true,
    },
    {
      regex: /portal:8080/i,
      name: "Internal Portal Hostname Leaked",
      skipOnSystemsList: true,
    },
    {
      regex: /Traceback \(most recent call last\):/,
      name: "Python Stack Trace Leaked",
      skipOnSystemsList: false,
    },
    {
      regex: /"stackTrace"\s*:/i,
      name: "JSON Stack Trace Field Leaked",
      skipOnSystemsList: false,
    },
  ];

  for (var i = 0; i < leakPatterns.length; i++) {
    var target =
      isSeededSystemsList && leakPatterns[i].skipOnSystemsList
        ? responseHeaders
        : responseSurface;
    var match = target.match(leakPatterns[i].regex);
    if (match) {
      ps.newAlert()
        .setPluginId(990001)
        .setRisk(2) // Medium
        .setConfidence(3) // High
        .setName(leakPatterns[i].name)
        .setDescription(
          "The response headers or body leaked internal infrastructure details or stack traces.",
        )
        .setEvidence(match[0])
        .setSolution(
          "Strip upstream hostnames and stack traces in nginx and API error handlers.",
        )
        .setCweId(209)
        .raise();
      break;
    }
  }

  // Ensure authenticated JSON API responses disable caching
  var isApiEndpoint =
    uri.indexOf("/api/") !== -1 || uri.indexOf(":8000/") !== -1;
  if (
    isApiEndpoint &&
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
