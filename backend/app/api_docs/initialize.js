"use strict";
// Self-hosted swagger-ui-dist 5.36.0. All API requests stay on this installation.
window.ui = SwaggerUIBundle({
  url: "/openapi.json", dom_id: "#swagger-ui", deepLinking: true, validatorUrl: null,
  requestInterceptor(request) {
    if (new URL(request.url, location.href).origin !== location.origin) throw new Error("Choose the local API.");
    request.credentials = "same-origin";
    if (!["GET", "HEAD", "OPTIONS"].includes((request.method || "GET").toUpperCase())) {
      request.headers["X-Nexus-Request"] = "1";
    }
    return request;
  },
});
