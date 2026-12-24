// The connection to the panel app. It comes back by itself, and keeps the session over a reload.

const handlers = {};
let socket = null, version = null;

/** Call `handler` for every message of this type. "link" reports true or false for the connection itself. */
export function on(type, handler) {
  (handlers[type] ??= []).push(handler);
}

export function send(type, fields = {}) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type, ...fields }));
}

function tell(type, message) {
  for (const handler of handlers[type] ?? []) handler(message);
}

export function connect() {
  const url = new URL("ws", location.href);
  url.protocol = url.protocol.replace("http", "ws");
  socket = new WebSocket(url);
  socket.onopen = () => {
    send("hello", { session: sessionStorage.session });
    tell("link", true);
  };
  socket.onmessage = event => {
    const message = JSON.parse(event.data);
    tell(message.type, message);
  };
  socket.onclose = () => {
    tell("link", false);
    setTimeout(connect, 1000);
  };
}

on("session", message => {
  sessionStorage.session = message.id;
  version ??= message.version;
  if (version !== message.version) location.reload();  // the app has been updated
});
setInterval(() => send("ping"), 10_000);  // tells the app that the panel is on the screen
