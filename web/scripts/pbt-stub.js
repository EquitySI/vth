#!/usr/bin/env node
const fs = require('fs');
const path = require('path');
const { DatabaseSync } = require('node:sqlite');

function findDbPath() {
  if (process.env.VT_DATABASE && fs.existsSync(process.env.VT_DATABASE)) {
    return process.env.VT_DATABASE;
  }
  const candidates = [
    process.env.VT_PROJECT_ROOT ? path.join(process.env.VT_PROJECT_ROOT, "alpha.sqlite3") : null,
    path.join(process.cwd(), "alpha.sqlite3"),
    path.join(process.cwd(), "..", "alpha.sqlite3"),
    path.resolve(__dirname, "../../alpha.sqlite3"),
    path.resolve(__dirname, "../../../alpha.sqlite3"),
    path.resolve(__dirname, "../../../../alpha.sqlite3"),
  ].filter(Boolean);

  for (const c of candidates) {
    if (c && fs.existsSync(c)) {
      return c;
    }
  }
  return path.join(process.cwd(), "alpha.sqlite3");
}

function getDb() {
  const dbPath = findDbPath();
  if (!fs.existsSync(dbPath)) {
    return null;
  }
  const db = new DatabaseSync(dbPath);
  db.exec('PRAGMA foreign_keys = ON;');
  return db;
}

const args = process.argv.slice(2);
let isJson = args.includes('--json');
let isNdjson = args.includes('--ndjson');

function emitJson(schema, data) {
  process.stdout.write(JSON.stringify({ ok: true, schema, data }) + '\n');
  process.exit(0);
}

function emitError(code, message, details = {}, exitCode = 1) {
  if (isJson || isNdjson) {
    process.stdout.write(JSON.stringify({
      ok: false,
      schema: 'vt.error.v1',
      error: { code, message, details }
    }) + '\n');
  } else {
    process.stderr.write(`Error [${code}]: ${message}\n`);
  }
  process.exit(exitCode);
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function handleStream(command, stepsCount, finalResult) {
  let cancelled = false;
  process.on('SIGTERM', () => {
    cancelled = true;
    process.stdout.write(JSON.stringify({ event: 'cancelled', message: 'cancelled by user', partial_output: false }) + '\n');
    process.stdout.write(JSON.stringify({
      event: 'error',
      ok: false,
      schema: 'vt.error.v1',
      error: { code: 'CANCELLED', message: 'Command cancelled by user', details: {} }
    }) + '\n');
    process.exit(4);
  });

  process.stdout.write(JSON.stringify({ event: 'start', command, total: stepsCount }) + '\n');
  await sleep(100);

  for (let i = 1; i <= stepsCount; i++) {
    if (cancelled) return;
    const percent = Math.min(100, Number(((i / stepsCount) * 100).toFixed(1)));
    process.stdout.write(JSON.stringify({
      event: 'progress',
      done: i,
      total: stepsCount,
      percent,
      stage: 'running',
      label: `step_${i}`
    }) + '\n');
    await sleep(80);
  }

  process.stdout.write(JSON.stringify({ event: 'result', ok: true, schema: finalResult.schema, data: finalResult.data }) + '\n');
  process.exit(0);
}

async function main() {
  const cmd = args[0];

  // =================== VERSION ===================
  if (cmd === 'version') {
    emitJson('vt.version.v1', { version: '0.1.0', python: '3.14.0', polars: '1.24.0' });
  }

  // =================== ALPHAS ===================
  if (cmd === 'alphas') {
    const sub = args[1];
    const alphas = [
      {
        name: 'sample_momentum',
        description: 'Time-series momentum cross-sectional strategy',
        params: [{ name: 'lookback', type: 'int', default: 20 }],
        lookback: 20,
        tags: ['momentum', 'trend'],
        source_file: 'alphas/sample_momentum.py'
      },
      {
        name: 'trend_atr',
        description: 'Exponential moving average trend following with ATR position sizing',
        params: [
          { name: 'fast_span', type: 'int', default: 12 },
          { name: 'slow_span', type: 'int', default: 26 },
          { name: 'atr_mult', type: 'float', default: 2.0 }
        ],
        lookback: 50,
        tags: ['trend', 'volatility'],
        source_file: 'alphas/trend_atr.py'
      },
      {
        name: 'cs_momentum',
        description: 'Cross-sectional relative strength momentum top quintile',
        params: [
          { name: 'lookback', type: 'int', default: 30 },
          { name: 'long_top', type: 'int', default: 3 }
        ],
        lookback: 30,
        tags: ['cross-sectional', 'rank'],
        source_file: 'alphas/cs_momentum.py'
      },
      {
        name: 'liquidity_reversal',
        description: 'Mean-reversion on high volume illiquid bars',
        params: [
          { name: 'window', type: 'int', default: 14 },
          { name: 'threshold', type: 'float', default: 1.5 }
        ],
        lookback: 14,
        tags: ['mean-reversion', 'liquidity'],
        source_file: 'alphas/liquidity_reversal.py'
      },
      {
        name: 'iqr_breakout',
        description: 'Interquartile range volatility breakout strategy',
        params: [{ name: 'factor', type: 'float', default: 1.5 }],
        lookback: 20,
        tags: ['breakout', 'volatility'],
        source_file: 'alphas/iqr_breakout.py'
      },
      {
        name: 'quantile_reversion',
        description: 'Reversion on lowest quintile performers',
        params: [{ name: 'quantile', type: 'float', default: 0.1 }],
        lookback: 25,
        tags: ['mean-reversion'],
        source_file: 'alphas/quantile_reversion.py'
      }
    ];

    if (sub === 'list') {
      emitJson('vt.alphas.list.v1', { items: alphas, errors: [] });
    }
    if (sub === 'show') {
      const name = args[2];
      const item = alphas.find(a => a.name === name);
      if (!item) {
        emitError('ALPHA_NOT_FOUND', `Alpha '${name}' not found`, {}, 1);
      }
      emitJson('vt.alphas.show.v1', { ...item, source_sha: 'a1b2c3d4e5f67890123456789abcdef0123456789abcdef0123456789abcdef0' });
    }
  }

  // =================== PROFILES ===================
  if (cmd === 'profiles') {
    const sub = args[1];
    const profiles = [
      {
        market_id: 'binance_spot',
        description: 'Binance spot market with USDT quote',
        currency: 'USDT',
        source: 'builtin',
        timezone: 'UTC',
        trading_sessions: ['00:00-24:00'],
        weekmask: '1111111',
        holidays: [],
        trading_days_per_year: 365,
        allow_short: false,
        max_leverage: 1.0,
        lot_size: 0.00001,
        min_qty: 0.00001,
        min_notional: 5.0,
        tick_size: 0.01,
        taker_fee_bps: 10.0,
        maker_fee_bps: 10.0
      },
      {
        market_id: 'binance_spot_longshort',
        description: 'Research profile that allows free short positions (not realistic)',
        currency: 'USDT',
        source: 'profiles/binance_spot_longshort.yaml',
        timezone: 'UTC',
        trading_sessions: ['00:00-24:00'],
        weekmask: '1111111',
        holidays: [],
        trading_days_per_year: 365,
        allow_short: true,
        max_leverage: 2.0,
        lot_size: 0.00001,
        min_qty: 0.00001,
        min_notional: 5.0,
        tick_size: 0.01,
        taker_fee_bps: 10.0,
        maker_fee_bps: 10.0
      }
    ];

    if (sub === 'list') {
      emitJson('vt.profiles.list.v1', {
        items: profiles.map(p => ({
          market_id: p.market_id,
          description: p.description,
          currency: p.currency,
          source: p.source
        }))
      });
    }

    if (sub === 'show') {
      const id = args[2];
      const p = profiles.find(x => x.market_id === id);
      if (!p) {
        emitError('PROFILE_INVALID', `Profile '${id}' not found`, {}, 1);
      }
      emitJson('vt.profiles.show.v1', p);
    }

    if (sub === 'validate') {
      const file = args[2];
      if (!file || !fs.existsSync(file)) {
        emitError('PROFILE_INVALID', `File '${file}' not found`, { problems: [{ field: 'file', message: 'File not found' }] }, 1);
      }
      const content = fs.readFileSync(file, 'utf8');
      const problems = [];
      if (!content.includes('market_id')) {
        problems.push({ field: 'market_id', message: 'market_id is required' });
      }
      if (problems.length > 0) {
        emitError('PROFILE_INVALID', `Profile validation failed with ${problems.length} problems`, { valid: false, problems }, 1);
      }
      emitJson('vt.profiles.validate.v1', { valid: true, problems: [] });
    }
  }

  // =================== DATA ===================
  if (cmd === 'data') {
    const sub = args[1];
    const datasets = [
      {
        name: 'sample_crypto_panel',
        path: 'data/sample_crypto_panel.parquet',
        source: 'binance',
        symbols: 10,
        interval: '1h',
        start: '2025-01-01T00:00:00Z',
        end: '2025-06-30T00:00:00Z',
        rows: 43200,
        size_bytes: 3500000,
        updated_at: '2025-07-01T12:00:00Z',
        refreshable: true,
        modified: false
      },
      {
        name: 'sample_crypto_daily',
        path: 'data/sample_crypto_daily.parquet',
        source: 'binance',
        symbols: 10,
        interval: '1d',
        start: '2024-01-01T00:00:00Z',
        end: '2025-06-30T00:00:00Z',
        rows: 5470,
        size_bytes: 450000,
        updated_at: '2025-07-01T12:00:00Z',
        refreshable: true,
        modified: false
      }
    ];

    if (sub === 'list') {
      emitJson('vt.data.list.v1', { items: datasets });
    }

    if (sub === 'show') {
      const name = args[2];
      const d = datasets.find(x => x.name === name);
      if (!d) {
        emitError('DATA_ERROR', `Dataset '${name}' not found`, {}, 1);
      }
      emitJson('vt.data.show.v1', {
        ...d,
        columns: [
          { name: 'datetime', dtype: 'Datetime(time_unit=us, time_zone=UTC)' },
          { name: 'symbol', dtype: 'String' },
          { name: 'open', dtype: 'Float64' },
          { name: 'high', dtype: 'Float64' },
          { name: 'low', dtype: 'Float64' },
          { name: 'close', dtype: 'Float64' },
          { name: 'volume', dtype: 'Float64' }
        ],
        recipe: { command: 'data.fetch', symbols: ['BTCUSDT', 'ETHUSDT'], interval: d.interval, start: d.start, end: d.end, base_url: 'binance' },
        fingerprint: 'vt1:b7e12f389a4',
        symbol_list: ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'XRPUSDT', 'DOGEUSDT', 'ADAUSDT', 'AVAXUSDT', 'LINKUSDT', 'DOTUSDT']
      });
    }

    if (sub === 'preview') {
      const name = args[2];
      const limit = 20;
      const rows = [];
      for (let i = 0; i < limit; i++) {
        rows.push([
          `2025-06-30T${String(i).padStart(2, '0')}:00:00Z`,
          'BTCUSDT',
          95000 + i * 10,
          95200 + i * 10,
          94800 + i * 10,
          95100 + i * 10,
          125.4 + i
        ]);
      }
      emitJson('vt.data.preview.v1', {
        name,
        columns: ['datetime', 'symbol', 'open', 'high', 'low', 'close', 'volume'],
        rows,
        limit,
        offset: 0,
        total: 43200
      });
    }

    if (sub === 'inspect') {
      const file = args[2];
      emitJson('vt.data.inspect.v1', {
        path: file,
        rows: 43200,
        symbols: 10,
        symbol_list: ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'],
        start: '2025-01-01T00:00:00Z',
        end: '2025-06-30T00:00:00Z',
        interval: '1h',
        columns: [
          { name: 'datetime', dtype: 'Datetime(time_unit=us, time_zone=UTC)', nulls: 0 },
          { name: 'symbol', dtype: 'String', nulls: 0 },
          { name: 'close', dtype: 'Float64', nulls: 0 }
        ],
        fingerprint: 'vt1:sample789'
      });
    }

    if (sub === 'fetch' || sub === 'refresh') {
      if (isNdjson) {
        return handleStream('data.fetch', 5, {
          schema: 'vt.data.fetch.v1',
          data: {
            source: 'binance',
            symbols: ['BTCUSDT'],
            interval: '1h',
            start: '2025-01-01T00:00:00Z',
            end: '2025-06-30T00:00:00Z',
            rows: 4320,
            output: 'data/sample_crypto_panel.parquet',
            instruments_output: null,
            appended: false,
            problem_count: 0
          }
        });
      }
      emitJson('vt.data.fetch.v1', {
        source: 'binance',
        symbols: ['BTCUSDT'],
        interval: '1h',
        start: '2025-01-01T00:00:00Z',
        end: '2025-06-30T00:00:00Z',
        rows: 4320,
        output: 'data/sample_crypto_panel.parquet',
        instruments_output: null,
        appended: false,
        problem_count: 0
      });
    }
  }

  // =================== RUNS ===================
  if (cmd === 'runs') {
    const sub = args[1];
    const db = getDb();
    if (!db) {
      emitError('STORE_ERROR', 'Snapshot database alpha.sqlite3 not found', {}, 1);
    }

    if (sub === 'list') {
      let page = 1;
      let pageSize = 20;
      let alphaFilter = '';
      let profileFilter = '';
      let kindFilter = '';

      for (let i = 2; i < args.length; i++) {
        if (args[i] === '--page' && args[i + 1]) page = parseInt(args[++i], 10);
        if (args[i] === '--page-size' && args[i + 1]) pageSize = parseInt(args[++i], 10);
        if (args[i] === '--alpha' && args[i + 1]) alphaFilter = args[++i];
        if (args[i] === '--profile' && args[i + 1]) profileFilter = args[++i];
        if (args[i] === '--kind' && args[i + 1]) kindFilter = args[++i];
      }

      let where = 'WHERE 1=1';
      const params = {};
      if (alphaFilter) {
        where += ' AND r.alpha_name LIKE :alpha';
        params.alpha = `%${alphaFilter}%`;
      }
      if (profileFilter) {
        where += ' AND r.profile_id = :profile';
        params.profile = profileFilter;
      }
      if (kindFilter) {
        where += ' AND r.kind = :kind';
        params.kind = kindFilter;
      }

      const countRow = db.prepare(`SELECT count(*) as total FROM runs r ${where}`).get(params);
      const total = countRow ? countRow.total : 0;

      const offset = (page - 1) * pageSize;
      const rows = db.prepare(`
        SELECT r.id, r.kind, r.created_at, r.alpha_name as alpha, r.profile_id as profile,
               r.combinations, r.objective,
               (SELECT s.sharpe_ratio FROM run_steps s WHERE s.run_id = r.id AND s.rank = 1) AS best_objective,
               r.checked
        FROM runs r
        ${where}
        ORDER BY r.created_at DESC
        LIMIT :pageSize OFFSET :offset
      `).all({ ...params, pageSize, offset });

      emitJson('vt.runs.list.v1', {
        page,
        page_size: pageSize,
        total,
        items: rows.map(r => ({
          ...r,
          checked: Boolean(r.checked)
        }))
      });
    }

    if (sub === 'show') {
      const idPrefix = args[2];
      if (!idPrefix) {
        emitError('CONFIG_ERROR', 'Missing run id', {}, 1);
      }

      const runRow = db.prepare(`SELECT * FROM runs WHERE id LIKE :idPrefix LIMIT 2`).all({ idPrefix: `${idPrefix}%` });
      if (runRow.length === 0) {
        emitError('STORE_ERROR', `Run '${idPrefix}' not found`, {}, 1);
      }
      if (runRow.length > 1) {
        emitError('STORE_ERROR', `Ambiguous run id '${idPrefix}'`, {}, 1);
      }
      const r = runRow[0];

      let page = 1;
      let pageSize = 20;
      let withCurve = args.includes('--with-curve');

      for (let i = 3; i < args.length; i++) {
        if (args[i] === '--page' && args[i + 1]) page = parseInt(args[++i], 10);
        if (args[i] === '--page-size' && args[i + 1]) pageSize = parseInt(args[++i], 10);
      }

      const totalSteps = db.prepare('SELECT count(*) as total FROM run_steps WHERE run_id = :id').get({ id: r.id }).total;
      const offset = (page - 1) * pageSize;
      const stepsRows = db.prepare(`
        SELECT * FROM run_steps WHERE run_id = :id ORDER BY CASE WHEN rank IS NULL THEN 999999 ELSE rank END ASC LIMIT :pageSize OFFSET :offset
      `).all({ id: r.id, pageSize, offset });

      const steps = stepsRows.map(s => {
        let metrics = {};
        let testMetrics = null;
        try { if (s.metrics_json) metrics = JSON.parse(s.metrics_json); } catch {}
        try { if (s.test_metrics_json) testMetrics = JSON.parse(s.test_metrics_json); } catch {}
        let paramsObj = {};
        try { if (s.params_json) paramsObj = JSON.parse(s.params_json); } catch {}

        return {
          rank: s.rank,
          idx: s.idx,
          params: paramsObj,
          eligible: Boolean(s.eligible),
          error: s.error || null,
          metrics,
          test_metrics: testMetrics
        };
      });

      let equityCurve = null;
      if (withCurve) {
        const art = db.prepare(`
          SELECT * FROM run_artifacts WHERE run_id = :id AND artifact_type = 'equity' LIMIT 1
        `).get({ id: r.id });
        if (art && art.payload) {
          try {
            if (art.format === 'json') {
              const parsed = JSON.parse(art.payload);
              equityCurve = parsed.rows || [];
            }
          } catch {}
        }
      }

      let config = {};
      try { if (r.config_json) config = JSON.parse(r.config_json); } catch {}
      let overfit = null;
      try { if (r.overfit_json) overfit = JSON.parse(r.overfit_json); } catch {}

      emitJson('vt.runs.show.v1', {
        run: {
          id: r.id,
          kind: r.kind,
          created_at: r.created_at,
          alpha: r.alpha_name,
          alpha_source_sha: r.alpha_source_sha || '',
          profile: r.profile_id,
          data_path: r.data_path,
          data_fingerprint: r.data_fingerprint,
          data_start: r.data_start,
          data_end: r.data_end,
          symbols: r.symbols,
          bar_interval: r.bar_interval,
          engine_version: r.engine_version,
          config_hash: r.config_hash,
          config,
          objective: r.objective,
          combinations: r.combinations,
          split_at: r.split_at,
          overfit,
          checked: Boolean(r.checked),
          unsafe_imports: Boolean(r.unsafe_imports),
          seconds: r.seconds || 0,
          note: r.note
        },
        page,
        page_size: pageSize,
        total: totalSteps,
        steps,
        equity_curve: equityCurve
      });
    }

    if (sub === 'export') {
      const idPrefix = args[2];
      let what = 'equity';
      let format = 'json';
      let step = 1;
      let variant = 'main';

      for (let i = 3; i < args.length; i++) {
        if (args[i] === '--what' && args[i + 1]) what = args[++i];
        if (args[i] === '--format' && args[i + 1]) format = args[++i];
        if (args[i] === '--step' && args[i + 1]) step = parseInt(args[++i], 10);
        if (args[i] === '--variant' && args[i + 1]) variant = args[++i];
      }

      const runRow = db.prepare(`SELECT id FROM runs WHERE id LIKE :idPrefix LIMIT 1`).get({ idPrefix: `${idPrefix}%` });
      if (!runRow) emitError('STORE_ERROR', `Run '${idPrefix}' not found`, {}, 1);

      const art = db.prepare(`
        SELECT * FROM run_artifacts WHERE run_id = :id AND artifact_type = :what LIMIT 1
      `).get({ id: runRow.id, what });

      let records = [];
      let columns = ['datetime', 'equity', 'drawdown'];
      if (art && art.payload && art.format === 'json') {
        try {
          const parsed = JSON.parse(art.payload);
          columns = parsed.columns || columns;
          records = parsed.rows || [];
        } catch {}
      }

      emitJson('vt.runs.export.v1', {
        run_id: runRow.id,
        what,
        step,
        variant,
        format,
        rows: records.length,
        output: null,
        bytes: null,
        columns,
        records
      });
    }

    if (sub === 'delete') {
      const idPrefix = args[2];
      const runRow = db.prepare(`SELECT id FROM runs WHERE id LIKE :idPrefix LIMIT 1`).get({ idPrefix: `${idPrefix}%` });
      if (!runRow) emitError('STORE_ERROR', `Run '${idPrefix}' not found`, {}, 1);

      db.prepare(`DELETE FROM runs WHERE id = :id`).run({ id: runRow.id });
      emitJson('vt.runs.delete.v1', { id: runRow.id, deleted: true });
    }
  }

  // =================== BACKTEST ===================
  if (cmd === 'backtest' || cmd === 'simulate') {
    let alpha = 'sample_momentum';
    for (let i = 1; i < args.length; i++) {
      if ((args[i] === '-a' || args[i] === '--alpha') && args[i + 1]) alpha = args[++i];
    }

    const runId = Math.random().toString(16).substring(2, 18);
    const mockCurve = [];
    let eq = 1000000000;
    let peak = eq;
    for (let i = 0; i < 50; i++) {
      eq += (Math.random() - 0.45) * 10000000;
      if (eq > peak) peak = eq;
      const dd = (eq - peak) / peak;
      mockCurve.push([`2025-06-${String(Math.floor(i / 2) + 1).padStart(2, '0')}T00:00:00Z`, Math.round(eq), Number(dd.toFixed(4))]);
    }

    const result = {
      schema: 'vt.backtest.v1',
      data: {
        run_id: runId,
        reused: false,
        alpha,
        params: { lookback: 20 },
        profile: 'binance_spot',
        currency: 'USDT',
        period: { start: '2025-01-01T00:00:00Z', end: '2025-06-30T00:00:00Z', bars: 4320 },
        metrics: {
          total_return: 0.185,
          cagr: 0.405,
          annual_volatility: 0.192,
          sharpe_ratio: 1.82,
          sortino_ratio: 2.45,
          max_drawdown: -0.068,
          max_drawdown_days: 14,
          calmar_ratio: 5.95,
          var_95: -0.015,
          trades: 48,
          round_trips: 48,
          win_rate: 0.58,
          profit_factor: 1.75,
          avg_win_loss_ratio: 1.25,
          turnover: 3.4,
          avg_gross_exposure: 0.85,
          avg_net_exposure: 0.85,
          fees_paid: 12400.0,
          fee_rate: 0.001
        },
        diagnostics: {
          checked: true,
          check_bars: 50,
          rule_counts: { MODE_CLIP: 4, ASSET_CAP: 2 },
          rejection_counts: { BELOW_MIN_NOTIONAL: 1 },
          bars: 4320,
          symbols: 10,
          interval: '1h',
          fill_at: 'next_open',
          seconds_alpha: 0.25,
          seconds_ledger: 0.12
        },
        assumptions: [
          'Initial cash: 1,000,000,000 USDT',
          'Fill mode: next_open',
          'Slippage: 5 bps',
          'Taker fee: 10 bps'
        ],
        events: [
          { datetime: '2025-03-15T14:00:00Z', kind: 'stop', code: 'STOP_LOSS', symbol: 'BTCUSDT', details: { drop: -0.05 } }
        ],
        equity_curve: mockCurve,
        trades_count: 48
      }
    };

    if (isNdjson) {
      return handleStream('backtest', 5, result);
    }
    emitJson('vt.backtest.v1', result.data);
  }

  // =================== OPTIMIZE ===================
  if (cmd === 'optimize') {
    let alpha = 'trend_atr';
    for (let i = 1; i < args.length; i++) {
      if ((args[i] === '-a' || args[i] === '--alpha') && args[i + 1]) alpha = args[++i];
    }
    const runId = Math.random().toString(16).substring(2, 18);
    const steps = [];
    for (let i = 1; i <= 10; i++) {
      steps.push({
        rank: i,
        idx: i - 1,
        params: { fast_span: 8 + i * 2, slow_span: 20 + i * 2, atr_mult: 2.0 },
        eligible: true,
        error: null,
        metrics: {
          sharpe_ratio: Number((2.1 - i * 0.12).toFixed(2)),
          cagr: Number((0.45 - i * 0.03).toFixed(2)),
          total_return: Number((0.22 - i * 0.015).toFixed(2)),
          max_drawdown: Number((-0.05 - i * 0.01).toFixed(2)),
          trades: 40 + i * 2
        },
        test_metrics: {
          sharpe_ratio: Number((1.7 - i * 0.1).toFixed(2)),
          cagr: Number((0.35 - i * 0.025).toFixed(2)),
          total_return: Number((0.18 - i * 0.012).toFixed(2)),
          max_drawdown: Number((-0.07 - i * 0.012).toFixed(2)),
          trades: 18 + i
        }
      });
    }

    const result = {
      schema: 'vt.optimize.v1',
      data: {
        run_id: runId,
        reused: false,
        alpha,
        profile: 'binance_spot',
        objective: 'sharpe_ratio',
        in_sample_only: false,
        split: {
          at: '2025-05-01T00:00:00Z',
          train: { start: '2025-01-01T00:00:00Z', end: '2025-04-30T23:59:59Z', bars: 2880 },
          test: { start: '2025-05-01T00:00:00Z', end: '2025-06-30T00:00:00Z', bars: 1440 }
        },
        combinations: 24,
        eligible: 20,
        overfit: {
          combinations: 24,
          rank_correlation: 0.62,
          best_train: 2.1,
          best_test: 1.7,
          test_percentile_of_best: 0.85,
          warning: null
        },
        steps
      }
    };

    if (isNdjson) {
      return handleStream('optimize', 8, result);
    }
    emitJson('vt.optimize.v1', result.data);
  }

  // =================== CHECK ===================
  if (cmd === 'check') {
    let alpha = 'sample_momentum';
    for (let i = 1; i < args.length; i++) {
      if ((args[i] === '-a' || args[i] === '--alpha') && args[i + 1]) alpha = args[++i];
    }
    const result = {
      schema: 'vt.check.v1',
      data: {
        ok: true,
        alpha,
        params: { lookback: 20 },
        data_fingerprint: 'vt1:b7e12f389a4',
        prefix_status: 'PASS',
        prefix_bars_tested: 50,
        prefix_mismatches: [],
        lookback_status: 'OK',
        lookback_measured: 20,
        lookback_declared: 20,
        worst_difference: 0.0,
        alpha_eval_seconds: 0.08
      }
    };

    if (isNdjson) {
      return handleStream('check', 3, result);
    }
    emitJson('vt.check.v1', result.data);
  }

  emitError('CONFIG_ERROR', `Unknown command: ${cmd}`, {}, 1);
}

main().catch(err => {
  emitError('INTERNAL', err.message, { stack: err.stack }, 2);
});
