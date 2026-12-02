// API endpoint configuration.
// In GitHub Pages (github.io), point to the production data server.
// In local dev, use same-origin (empty string → relative URLs).
(function () {
  var DATA_SERVER = "";
  if (location.hostname.endsWith("github.io") || location.hostname.endsWith("tnrain.in")) {
    DATA_SERVER = "https://api.tnrain.in";
  }
  window.TNRAIN_API = DATA_SERVER;
})();
