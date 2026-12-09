// Makes one Echo speak or run a voice command. It has no other powers.
//   node echo.js login               log in to Amazon (opens a proxy page on http://localhost:3457)
//   node echo.js devices             list the devices on the account
//   node echo.js check               is the login working, is the configured Echo online
//   node echo.js speak-text <text>   say a sentence with Alexa's voice
//   node echo.js speak-audio <url>   play an MP3 the bridge rendered (must be <public_url>/audio/...)
//   node echo.js command <text>      run a voice command; only "stop", "open <skill>", "ask <skill> to play ..."
// Uses alexa-remote2, an unofficial library that logs in with your Amazon cookie. The cookie stays in echo/auth/.
const fs = require('fs');
const path = require('path');
const Alexa = require('alexa-remote2');

const ROOT = path.join(__dirname, '..');
const conf = JSON.parse(fs.readFileSync(process.env.ALEXA_CLAUDE_CONFIG || path.join(ROOT, 'config.json'), 'utf8'));
const echo = { amazon_page: 'amazon.com', alexa_service_host: 'pitangui.amazon.com', accept_language: 'en-US',
  proxy_language: 'en_US', device: '', ...(conf.echo || {}) };
const AUTH_DIR = path.join(__dirname, 'auth');
const AUTH = path.join(AUTH_DIR, 'auth.json');
const PORT = 3457;
const escape = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const invocation = (conf.invocation_name || 'home agent').toLowerCase();
const AUDIO = new RegExp('^' + escape((conf.public_url || '').replace(/\/$/, '')) + '/audio/[A-Za-z0-9_-]+\\.mp3$');
const COMMAND = new RegExp(`^(stop|open ${escape(invocation)}|ask ${escape(invocation)} to play [a-z0-9 ]{2,80})$`);
const [, , cmd, arg] = process.argv;

const done = (code, obj) => { console.log(JSON.stringify(obj)); process.exit(code); };
const save = data => {
  fs.mkdirSync(AUTH_DIR, { recursive: true });
  fs.writeFileSync(AUTH + '.tmp', JSON.stringify(data), { mode: 0o600 });
  fs.renameSync(AUTH + '.tmp', AUTH);
};

const COMMANDS = ['login', 'devices', 'check', 'speak-text', 'speak-audio', 'command'];
if (!COMMANDS.includes(cmd)) done(2, { ok: false, error: 'usage: ' + COMMANDS.join(' | ') });
if (cmd === 'speak-audio' && !AUDIO.test(arg || '')) done(2, { ok: false, error: 'audio url not allowed' });
if (cmd === 'speak-text' && !(arg || '').trim()) done(2, { ok: false, error: 'empty text' });
if (cmd === 'command' && !COMMAND.test(arg || '')) done(2, { ok: false, error: 'command not allowed' });
if (cmd !== 'login' && !fs.existsSync(AUTH)) done(3, { ok: false, error: 'not logged in: run node echo/echo.js login' });

const alexa = new Alexa();
alexa.on('cookie', () => { if (alexa.cookieData) save(alexa.cookieData); });
const common = {
  amazonPage: echo.amazon_page, alexaServiceHost: echo.alexa_service_host, acceptLanguage: echo.accept_language,
  amazonPageProxyLanguage: echo.proxy_language, deviceAppName: 'alexa-claude-code', useWsMqtt: false,
  usePushConnection: false, bluetooth: false, notifications: false, cookieRefreshInterval: 0,
  formerDataStorePath: path.join(AUTH_DIR, 'device.json'),
};

if (cmd === 'login') {
  fs.mkdirSync(AUTH_DIR, { recursive: true });
  setTimeout(() => done(1, { ok: false, error: 'timed out' }), 60 * 60 * 1000);
  alexa.init({ ...common, cookie: '', proxyOnly: true, proxyOwnIp: 'localhost', proxyPort: PORT,
    proxyListenBind: '127.0.0.1', proxyLogLevel: 'silent' }, err => {
    if (err && /open http/i.test(err.message || '')) {
      return console.log(`Open http://localhost:${PORT}/ in a browser on this computer and log in to Amazon.`);
    }
    if (alexa.cookieData) save(alexa.cookieData);
    if (err) return done(1, { ok: false, error: String(err.message || err).slice(0, 200) });
    setTimeout(() => done(0, { ok: true, logged_in: true }), 1500);
  });
} else {
  setTimeout(() => done(1, { ok: false, error: 'timed out' }), 45000);
  alexa.init({ ...common, cookie: JSON.parse(fs.readFileSync(AUTH, 'utf8')) }, err => {
    if (err) return done(1, { ok: false, error: String(err.message || err).slice(0, 200) });
    const all = Object.values(alexa.serialNumbers);
    if (cmd === 'devices') {
      return done(0, { ok: true, devices: all.map(d => ({ name: d.accountName, family: d.deviceFamily, online: d.online })) });
    }
    const want = echo.device.toLowerCase();
    const found = all.filter(d => want && (d.accountName || '').toLowerCase() === want);
    if (found.length !== 1) {
      return done(1, { ok: false, error: `set echo.device in config.json to one of the names from: node echo/echo.js devices` });
    }
    const dev = found[0];
    if (cmd === 'check') return done(0, { ok: true, device: dev.accountName, online: dev.online });
    const [type, value] = cmd === 'command' ? ['textCommand', arg]
      : cmd === 'speak-audio' ? ['speak', `<audio src="${arg}"/>`] : ['speak', arg.slice(0, 600)];
    alexa.sendSequenceCommand(dev.serialNumber, type, value, e =>
      e ? done(1, { ok: false, error: String(e.message || e).slice(0, 200) }) : done(0, { ok: true }));
  });
}
