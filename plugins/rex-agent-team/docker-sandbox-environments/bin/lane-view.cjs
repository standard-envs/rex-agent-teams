// The sandbox service opens a port at http://<sandbox>.localhost:<port>, and playwright-cli answers only to localhost.
// A browser takes every .localhost name to its own machine, so such a name is passed on as the forwarded one.
const { Server } = require("node:http");
const emit = Server.prototype.emit;
Server.prototype.emit = function (event, request, ...rest) {
    const port = /^[\w-]+\.localhost(:\d+)$/i.exec(request?.headers?.host ?? "")?.[1];
    if (port && (event === "request" || event === "upgrade")) {
        request.headers["x-forwarded-host"] = request.headers.host;
        request.headers.host = `localhost${port}`;
    }
    return emit.call(this, event, request, ...rest);
};
