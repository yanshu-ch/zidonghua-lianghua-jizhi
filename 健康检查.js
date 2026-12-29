(async () => {
  const url = 'http://127.0.0.1:8899/api/health';
  try {
    const r = await fetch(url, {
      headers: { 'user-agent': 'JianweiWatchdog/1.0', 'bypass-tunnel-reminder': '1' },
      signal: AbortSignal.timeout(15000)
    });
    if (!r.ok) process.exit(1);
    const j = await r.json();
    process.exit(j && j.ok ? 0 : 1);
  } catch (e) {
    process.exit(1);
  }
})();
