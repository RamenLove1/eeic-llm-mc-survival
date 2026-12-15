// Run one command on a bot through the MindServer's own 'run-command' API (as ADMIN), without changing Mindcraft.
// The experiment runner uses it to give the goal again when the bot stops working on it before the goal is reached.
//   node scripts/mindserver_cmd.mjs <mindserver-port> <agent> <command> '<params json>'
//   e.g. node scripts/mindserver_cmd.mjs 8090 andy '!goal' '{"prompt": "..."}'
// Prints the result as JSON. Exit code 0 on success, 1 if the command failed, 2 if the MindServer was not reachable.
import { createRequire } from 'module';

const require = createRequire(new URL('../mindcraft/package.json', import.meta.url));
const { io } = require('socket.io-client');

const [port, agent, name, paramsJson] = process.argv.slice(2);
const socket = io(`http://localhost:${port}`, { reconnection: false, timeout: 5000 });
const timer = setTimeout(() => { console.error('timed out'); process.exit(2); }, 15000);

socket.on('connect_error', (e) => { console.error('cannot reach the MindServer:', e.message); process.exit(2); });
socket.on('connect', () => {
    socket.emit('run-command', agent, { name, params: JSON.parse(paramsJson || '{}') }, (res) => {
        clearTimeout(timer);
        console.log(JSON.stringify(res));
        socket.close();
        process.exit(res?.error ? 1 : 0);
    });
});
