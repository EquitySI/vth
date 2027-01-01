//! Drawing. One function per screen; each reads the [`App`] and draws, nothing else.

use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::style::{Color, Modifier, Style};
use ratatui::text::{Line, Span};
use ratatui::widgets::{
    Block, Cell, Clear, Gauge, Paragraph, Row, Sparkline, Table, TableState, Tabs, Wrap,
};
use ratatui::Frame;
use serde_json::Value;

use crate::app::{App, ConnectorPane, JobState, Screen, SCREENS};

const ACCENT: Color = Color::Cyan;

fn text<'a>(row: &'a Value, key: &str) -> &'a str {
    row.get(key).and_then(Value::as_str).unwrap_or("-")
}

fn num(row: &Value, path: &str) -> Option<f64> {
    row.pointer(path).and_then(Value::as_f64)
}

fn pct(value: Option<f64>) -> String {
    value.map_or("-".to_owned(), |v| format!("{:+.2}%", v * 100.0))
}

fn fixed(value: Option<f64>) -> String {
    value.map_or("-".to_owned(), |v| format!("{v:.2}"))
}

fn tone(value: Option<f64>) -> Style {
    match value {
        Some(v) if v > 0.0 => Style::new().fg(Color::Green),
        Some(v) if v < 0.0 => Style::new().fg(Color::Red),
        _ => Style::new(),
    }
}

pub fn draw(frame: &mut Frame, app: &App) {
    let [tabs, body, footer] = Layout::vertical([
        Constraint::Length(3),
        Constraint::Min(3),
        Constraint::Length(1),
    ])
    .areas(frame.area());

    let titles: Vec<Line> = SCREENS
        .iter()
        .enumerate()
        .map(|(i, (_, name))| Line::from(format!("{} {name}", i + 1)))
        .collect();
    let selected = SCREENS
        .iter()
        .position(|(s, _)| *s == app.screen())
        .unwrap_or(0);
    frame.render_widget(
        Tabs::new(titles)
            .select(selected)
            .block(Block::bordered().title(format!(" Vector Trading Harness {} ", app.version)))
            .highlight_style(Style::new().fg(ACCENT).add_modifier(Modifier::BOLD)),
        tabs,
    );

    match app.screen() {
        Screen::Overview => overview(frame, body, app),
        Screen::Alphas => alphas(frame, body, app),
        Screen::Runs => runs(frame, body, app),
        Screen::Datasets => datasets(frame, body, app),
        Screen::Paper => paper(frame, body, app),
        Screen::Connectors => connectors(frame, body, app),
        Screen::Download => download(frame, body, app),
        Screen::Jobs => jobs(frame, body, app),
        Screen::Chat => chat(frame, body, app),
    }

    let hint = if app.filtering {
        format!("filter: {}_   (Enter or Esc to finish)", app.filter)
    } else if app.screen() == Screen::Connectors && app.connector.auth.is_some() {
        "Auth form: Tab/Up/Down field  Left/Right choose  Enter posts  Esc cancels".to_owned()
    } else if !app.status.is_empty() {
        app.status.clone()
    } else {
        match app.screen() {
            Screen::Paper => "p pause  u resume  s stop  S stop+flatten  R refresh  Tab screens  ? help  q quit",
            Screen::Connectors => {
                "j/k account  o orders  c cancel  a auth  d doctor  h halt/resume  l list  r refresh  ? help  q quit"
            }
            Screen::Download => "j/k field  h/l choose  Enter edit text  g start download  Tab screens  ? help",
            Screen::Chat => {
                if app.chat.typing {
                    "Typing: Enter sends  Esc normal mode"
                } else if app.chat.searching {
                    "Searching: Enter submits  Esc cancel"
                } else if app.chat.streaming {
                    "Streaming: c cancel  ? help  q quit"
                } else {
                    "i type  Tab pane  j/k move  Enter open  n new  m model  r reasoning  R refresh  / search  c cancel  1-8 screens  ? help  q quit"
                }
            }
            _ => "Tab/1-8 screens  j/k move  Enter open  / filter  r run  c cancel  R refresh  ? help  q quit",
        }
            .to_owned()
    };
    frame.render_widget(
        Paragraph::new(hint).style(Style::new().fg(Color::DarkGray)),
        footer,
    );

    if app.help {
        help(frame);
    }
}

fn table(
    frame: &mut Frame,
    area: Rect,
    title: &str,
    header: &[&str],
    widths: &[Constraint],
    rows: Vec<Row>,
    selected: usize,
) {
    let header = Row::new(header.iter().map(|h| Cell::from(*h)))
        .style(Style::new().add_modifier(Modifier::BOLD).fg(ACCENT));
    let mut state = TableState::default();
    if !rows.is_empty() {
        state.select(Some(selected.min(rows.len() - 1)));
    }
    frame.render_stateful_widget(
        Table::new(rows, widths.to_vec())
            .header(header)
            .block(Block::bordered().title(title.to_owned()))
            .row_highlight_style(Style::new().add_modifier(Modifier::REVERSED)),
        area,
        &mut state,
    );
}

fn overview(frame: &mut Frame, area: Rect, app: &App) {
    let [top, bottom] = Layout::vertical([Constraint::Length(5), Constraint::Min(3)]).areas(area);
    let counts = [
        ("Alphas", app.library.len()),
        ("Runs", app.runs.len()),
        ("Datasets", app.datasets.len()),
        (
            "Jobs running",
            app.jobs
                .iter()
                .filter(|j| j.state == JobState::Running)
                .count(),
        ),
    ];
    let cells = Layout::horizontal(vec![Constraint::Ratio(1, 4); 4]).split(top);
    for ((name, n), cell) in counts.iter().zip(cells.iter()) {
        frame.render_widget(
            Paragraph::new(Line::from(Span::styled(
                n.to_string(),
                Style::new().add_modifier(Modifier::BOLD).fg(ACCENT),
            )))
            .block(Block::bordered().title(*name)),
            *cell,
        );
    }
    let mut best: Vec<&Value> = app
        .library
        .iter()
        .filter(|r| num(r, "/metrics/sharpe_ratio").is_some())
        .collect();
    best.sort_by(|a, b| {
        num(b, "/metrics/sharpe_ratio")
            .partial_cmp(&num(a, "/metrics/sharpe_ratio"))
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let rows = best
        .iter()
        .take(10)
        .map(|r| {
            Row::new(vec![
                Cell::from(text(r, "name").to_owned()),
                Cell::from(fixed(num(r, "/metrics/sharpe_ratio"))),
                Cell::from(pct(num(r, "/metrics/total_return")))
                    .style(tone(num(r, "/metrics/total_return"))),
            ])
        })
        .collect();
    table(
        frame,
        bottom,
        "Best by Sharpe",
        &["Alpha", "Sharpe", "Return"],
        &[
            Constraint::Min(20),
            Constraint::Length(8),
            Constraint::Length(10),
        ],
        rows,
        usize::MAX,
    );
}

fn alphas(frame: &mut Frame, area: Rect, app: &App) {
    if let Some((name, source)) = &app.source_view {
        frame.render_widget(
            Paragraph::new(source.clone())
                .block(Block::bordered().title(format!("{name}.py  (j/k scroll, Esc back)")))
                .scroll((app.source_scroll, 0)),
            area,
        );
        return;
    }
    let rows = app
        .visible()
        .into_iter()
        .map(|r| {
            let ret = num(r, "/metrics/total_return");
            Row::new(vec![
                Cell::from(text(r, "name").to_owned()),
                Cell::from(r.get("succeeded").map_or("-".into(), |v| v.to_string())),
                Cell::from(pct(ret)).style(tone(ret)),
                Cell::from(fixed(num(r, "/metrics/sharpe_ratio"))),
                Cell::from(pct(num(r, "/metrics/max_drawdown"))),
            ])
        })
        .collect();
    table(
        frame,
        area,
        &format!(
            "Alphas ({})  Enter = source, r = backtest, F = run again",
            app.visible().len()
        ),
        &["Alpha", "Runs", "Return", "Sharpe", "Max DD"],
        &[
            Constraint::Min(24),
            Constraint::Length(6),
            Constraint::Length(10),
            Constraint::Length(8),
            Constraint::Length(10),
        ],
        rows,
        app.selected[1],
    );
}

fn runs(frame: &mut Frame, area: Rect, app: &App) {
    if let Some((run, equity)) = &app.run_detail {
        run_detail(frame, area, run, equity);
        return;
    }
    let rows = app
        .visible()
        .into_iter()
        .map(|r| {
            let ret = num(r, "/metrics/total_return");
            Row::new(vec![
                Cell::from(text(r, "id").to_owned()),
                Cell::from(text(r, "alpha").to_owned()),
                Cell::from(text(r, "dataset").to_owned()),
                Cell::from(text(r, "state").to_owned()),
                Cell::from(pct(ret)).style(tone(ret)),
                Cell::from(fixed(num(r, "/metrics/sharpe_ratio"))),
            ])
        })
        .collect();
    table(
        frame,
        area,
        &format!("Runs ({})  Enter opens a run", app.visible().len()),
        &["Run", "Alpha", "Dataset", "State", "Return", "Sharpe"],
        &[
            Constraint::Length(12),
            Constraint::Min(18),
            Constraint::Min(14),
            Constraint::Length(10),
            Constraint::Length(10),
            Constraint::Length(8),
        ],
        rows,
        app.selected[2],
    );
}

fn run_detail(frame: &mut Frame, area: Rect, run: &Value, equity: &Value) {
    let [head, chart, metrics] = Layout::vertical([
        Constraint::Length(5),
        Constraint::Length(8),
        Constraint::Min(3),
    ])
    .areas(area);
    frame.render_widget(
        Paragraph::new(vec![
            Line::from(format!("run      {}", text(run, "id"))),
            Line::from(format!(
                "alpha    {}   dataset {}   profile {}",
                text(run, "alpha"),
                text(run, "dataset"),
                text(run, "profile")
            )),
            Line::from(format!(
                "state    {}   (Esc to go back)",
                text(run, "state")
            )),
        ])
        .block(Block::bordered().title("Run")),
        head,
    );
    let values: Vec<f64> = equity
        .get("equity")
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(Value::as_f64).collect())
        .unwrap_or_default();
    let low = values.iter().copied().fold(f64::INFINITY, f64::min);
    let data: Vec<u64> = values
        .iter()
        .map(|v| ((v - low).max(0.0) * 100.0) as u64)
        .collect();
    frame.render_widget(
        Sparkline::default()
            .data(&data)
            .style(Style::new().fg(ACCENT))
            .block(Block::bordered().title(format!("Equity ({} points)", values.len()))),
        chart,
    );
    let mut lines = Vec::new();
    if let Some(m) = run.get("metrics").and_then(Value::as_object) {
        for (key, value) in m {
            if let Some(v) = value.as_f64() {
                let shown =
                    if key.contains("return") || key.contains("drawdown") || key.contains("cagr") {
                        pct(Some(v))
                    } else {
                        format!("{v:.4}")
                    };
                lines.push(Line::from(format!("{key:<22}{shown}")));
            }
        }
    }
    frame.render_widget(
        Paragraph::new(lines)
            .block(Block::bordered().title("Metrics"))
            .wrap(Wrap { trim: false }),
        metrics,
    );
}

fn datasets(frame: &mut Frame, area: Rect, app: &App) {
    if let Some((id, data)) = &app.preview {
        let columns: Vec<String> = data
            .get("columns")
            .and_then(Value::as_array)
            .map(|a| {
                a.iter()
                    .map(|c| c.as_str().unwrap_or("").to_owned())
                    .collect()
            })
            .unwrap_or_default();
        let rows: Vec<Row> = data
            .get("rows")
            .and_then(Value::as_array)
            .map(|rows| {
                rows.iter()
                    .map(|r| {
                        Row::new(
                            r.as_array()
                                .map(|cells| {
                                    cells
                                        .iter()
                                        .map(|c| {
                                            Cell::from(
                                                c.as_str()
                                                    .map_or_else(|| c.to_string(), str::to_owned),
                                            )
                                        })
                                        .collect::<Vec<_>>()
                                })
                                .unwrap_or_default(),
                        )
                    })
                    .collect()
            })
            .unwrap_or_default();
        let header: Vec<&str> = columns.iter().map(String::as_str).collect();
        let widths = vec![Constraint::Min(10); columns.len().max(1)];
        table(
            frame,
            area,
            &format!("{id}  (Esc to go back)"),
            &header,
            &widths,
            rows,
            usize::MAX,
        );
        return;
    }
    let rows = app
        .visible()
        .into_iter()
        .map(|r| {
            Row::new(vec![
                Cell::from(text(r, "id").to_owned()),
                Cell::from(r.get("rows").map_or("-".into(), |v| v.to_string())),
                Cell::from(
                    r.get("symbols")
                        .and_then(Value::as_array)
                        .map_or(0, Vec::len)
                        .to_string(),
                ),
                Cell::from(text(r, "interval").to_owned()),
                Cell::from(text(r, "start").chars().take(10).collect::<String>()),
                Cell::from(text(r, "end").chars().take(10).collect::<String>()),
            ])
        })
        .collect();
    table(
        frame,
        area,
        &format!("Datasets ({})  Enter previews", app.visible().len()),
        &["Dataset", "Rows", "Symbols", "Interval", "Start", "End"],
        &[
            Constraint::Min(20),
            Constraint::Length(9),
            Constraint::Length(8),
            Constraint::Length(9),
            Constraint::Length(11),
            Constraint::Length(11),
        ],
        rows,
        app.selected[3],
    );
}

fn paper(frame: &mut Frame, area: Rect, app: &App) {
    let Some(status) = &app.paper else {
        frame.render_widget(
            Paragraph::new("No paper session yet. Start one with: vth paper start --alpha A --feed dataset:ID --max-order-value N")
                .block(Block::bordered().title("Paper trading"))
                .wrap(Wrap { trim: true }),
            area,
        );
        return;
    };
    let [head, positions] =
        Layout::vertical([Constraint::Length(8), Constraint::Min(3)]).areas(area);
    let session = status.get("session").cloned().unwrap_or(Value::Null);
    frame.render_widget(
        Paragraph::new(vec![
            Line::from(format!(
                "session  {}   alpha {}",
                text(&session, "id"),
                text(&session, "alpha")
            )),
            Line::from(format!(
                "feed     {}   profile {}",
                text(&session, "feed"),
                text(&session, "profile")
            )),
            Line::from(format!("state    {}", text(status, "control_state"))),
            Line::from(format!("last bar {}", text(status, "last_bar"))),
            Line::from(format!(
                "equity   {}   cash {}   drawdown {}",
                fixed(num(status, "/equity")),
                fixed(num(status, "/cash")),
                pct(num(status, "/drawdown"))
            )),
        ])
        .block(Block::bordered().title("Paper trading")),
        head,
    );
    let rows = status
        .get("positions")
        .and_then(Value::as_array)
        .map(|rows| {
            rows.iter()
                .map(|p| {
                    Row::new(vec![
                        Cell::from(text(p, "symbol").to_owned()),
                        Cell::from(fixed(num(p, "/qty"))),
                        Cell::from(fixed(num(p, "/avg_price"))),
                        Cell::from(fixed(num(p, "/market_value"))),
                    ])
                })
                .collect()
        })
        .unwrap_or_default();
    table(
        frame,
        positions,
        "Positions",
        &["Symbol", "Qty", "Avg price", "Value"],
        &[
            Constraint::Min(14),
            Constraint::Length(12),
            Constraint::Length(12),
            Constraint::Length(14),
        ],
        rows,
        usize::MAX,
    );
}

fn connectors(frame: &mut Frame, area: Rect, app: &App) {
    let [list, detail] = Layout::vertical([Constraint::Length(8), Constraint::Min(5)]).areas(area);
    let state = &app.connector;
    if state.accounts.is_empty() {
        let message = state.list_error.clone().unwrap_or_else(|| {
            "No connector accounts.\n\nAdd a test-money account on your own terminal (creds.json: a 0600 JSON object of the fields):\n  vth connectors add <venue>-sandbox --account main --fields-file creds.json\n\nIf 'vth connectors list' is empty, install a connector package or set VT_CONNECTORS=module:Class."
                .to_owned()
        });
        frame.render_widget(
            Paragraph::new(message)
                .block(Block::bordered().title("Connectors  (r refreshes)"))
                .wrap(Wrap { trim: false }),
            list,
        );
    } else {
        let rows = state
            .accounts
            .iter()
            .map(|row| {
                Row::new(vec![
                    Cell::from(row.key.clone()),
                    Cell::from(row.environment.clone()),
                    Cell::from(row.status.clone()),
                    Cell::from(if row.live_enabled { "yes" } else { "no" }),
                    Cell::from(row.cap.clone()),
                    Cell::from(if row.halted { "HALTED" } else { "no" }).style(if row.halted {
                        Style::new().fg(Color::Red).add_modifier(Modifier::BOLD)
                    } else {
                        Style::new()
                    }),
                ])
            })
            .collect();
        table(
            frame,
            list,
            &format!(
                "Accounts ({})  l list  a auth  d doctor  h halt/resume",
                state.accounts.len()
            ),
            &["Account", "Env", "Auth", "Live", "Cap", "Halted"],
            &[
                Constraint::Min(18),
                Constraint::Length(8),
                Constraint::Min(16),
                Constraint::Length(5),
                Constraint::Length(12),
                Constraint::Length(7),
            ],
            rows,
            state.selected,
        );
    }

    if let Some(form) = &state.auth {
        auth_form(frame, detail, form);
        return;
    }
    if let Some(doctor) = &state.doctor {
        doctor_pane(frame, detail, doctor);
        return;
    }
    connector_detail(frame, detail, app);
}

fn auth_form(frame: &mut Frame, area: Rect, form: &crate::app::AuthForm) {
    let mut lines = Vec::new();
    if !form.description.is_empty() {
        lines.push(Line::from(form.description.clone()));
    }
    if !form.hint.is_empty() {
        lines.push(Line::from(Span::styled(
            form.hint.clone(),
            Style::new().fg(Color::DarkGray),
        )));
    }
    if let Some(expires) = &form.expires_at {
        lines.push(Line::from(Span::styled(
            format!("expires_at {expires}"),
            Style::new().fg(Color::DarkGray),
        )));
    }
    lines.push(Line::raw(""));
    for (index, entry) in form.fields.iter().enumerate() {
        let focused = index == form.focus;
        let marker = if focused { "> " } else { "  " };
        let label_style = if focused {
            Style::new().fg(ACCENT).add_modifier(Modifier::BOLD)
        } else {
            Style::new()
        };
        let required = if entry.spec.required { "*" } else { "" };
        let name = if entry.spec.label.is_empty() {
            &entry.spec.name
        } else {
            &entry.spec.label
        };
        let secret =
            entry.spec.secret || matches!(entry.spec.kind.as_str(), "password" | "secret" | "otp");
        let value = if secret {
            if entry.value.is_empty() {
                String::new()
            } else {
                "********".to_owned()
            }
        } else {
            entry.value.clone()
        };
        let stored = if entry.value.is_empty() && form.stored.contains(&entry.spec.name) {
            "  (saved value is present)"
        } else {
            ""
        };
        let hint = if !entry.spec.options.is_empty() {
            format!("  [{}]", entry.spec.options.join(" | "))
        } else if !entry.spec.help.is_empty() {
            format!("  {}", entry.spec.help)
        } else if !entry.spec.placeholder.is_empty() && entry.value.is_empty() {
            format!("  {}", entry.spec.placeholder)
        } else if entry.spec.kind == "otp" {
            "  one-time code".to_owned()
        } else {
            String::new()
        };
        let hint = match &entry.spec.pattern {
            Some(pattern) => format!("{hint}  pattern {pattern}"),
            None => hint,
        };
        lines.push(Line::from(vec![
            Span::styled(format!("{marker}{name:<18}{required}"), label_style),
            Span::raw(value),
            Span::styled(format!("{stored}{hint}"), Style::new().fg(Color::DarkGray)),
        ]));
    }
    if let Some(error) = &form.error {
        lines.push(Line::raw(""));
        lines.push(Line::from(Span::styled(
            error.clone(),
            Style::new().fg(Color::Red),
        )));
    }
    let title = if form.title.is_empty() {
        format!(" Auth  {}  step {} ", form.key, form.step_id)
    } else {
        format!(" Auth  {}  {} ({}) ", form.key, form.title, form.step_id)
    };
    frame.render_widget(
        Paragraph::new(lines)
            .block(Block::bordered().title(title))
            .wrap(Wrap { trim: false }),
        area,
    );
}

fn doctor_pane(frame: &mut Frame, area: Rect, doctor: &crate::app::DoctorView) {
    let mut lines = Vec::new();
    if let Some(error) = &doctor.error {
        lines.push(Line::from(Span::styled(
            error.clone(),
            Style::new().fg(Color::Red),
        )));
    } else {
        lines.push(Line::from(if doctor.ok {
            "all checks pass"
        } else {
            "a check failed; every failing check carries its Fix line"
        }));
        for check in &doctor.checks {
            let (mark, style) = if check.ok {
                ("ok  ", Style::new().fg(Color::Green))
            } else {
                (
                    "FAIL",
                    Style::new().fg(Color::Red).add_modifier(Modifier::BOLD),
                )
            };
            lines.push(Line::from(vec![
                Span::styled(mark, style),
                Span::raw(format!("  {:<14}{}", check.name, check.detail)),
            ]));
            if !check.ok {
                let fix = if check.fix.is_empty() {
                    "check the detail above"
                } else {
                    &check.fix
                };
                lines.push(Line::from(Span::styled(
                    format!("      Fix: {fix}"),
                    Style::new().fg(Color::Yellow),
                )));
            }
        }
    }
    let title = if doctor.key.is_empty() {
        " Doctor  (l back, r refresh) ".to_owned()
    } else {
        format!(" Doctor  {}  (l back, r refresh) ", doctor.key)
    };
    frame.render_widget(
        Paragraph::new(lines)
            .block(Block::bordered().title(title))
            .wrap(Wrap { trim: false }),
        area,
    );
}

fn connector_detail(frame: &mut Frame, area: Rect, app: &App) {
    let state = &app.connector;
    let [head, middle, fills_area] = Layout::vertical([
        Constraint::Length(5),
        Constraint::Min(5),
        Constraint::Length(7),
    ])
    .areas(area);
    let [positions_area, orders_area] =
        Layout::horizontal([Constraint::Ratio(2, 5), Constraint::Ratio(3, 5)]).areas(middle);

    let row = state.selected();
    if let Some(error) = &state.command_error {
        frame.render_widget(
            Paragraph::new(error.clone())
                .block(Block::bordered().title("Last command failed"))
                .wrap(Wrap { trim: false })
                .style(Style::new().fg(Color::Red)),
            head,
        );
    } else if let Some(error) = &state.view.snapshot_error {
        frame.render_widget(
            Paragraph::new(error.clone())
                .block(Block::bordered().title("Account"))
                .wrap(Wrap { trim: false })
                .style(Style::new().fg(Color::Red)),
            head,
        );
    } else if let Some(snapshot) = &state.view.snapshot {
        let session = row
            .map(|row| {
                if row.session_present {
                    row.session_expires_at
                        .as_deref()
                        .map_or("present".to_owned(), |at| format!("present until {at}"))
                } else {
                    "none".to_owned()
                }
            })
            .unwrap_or_else(|| "-".to_owned());
        let pending = row
            .and_then(|row| {
                row.pending_step
                    .as_deref()
                    .map(|step| match &row.pending_expires_at {
                        Some(expires) => format!("{step} until {expires}"),
                        None => step.to_owned(),
                    })
            })
            .unwrap_or_else(|| "-".to_owned());
        let guard = row.map_or_else(
            || "-".to_owned(),
            |row| {
                format!(
                    "live {}  cap {}  halted {}",
                    if row.live_enabled { "enabled" } else { "no" },
                    row.cap,
                    if row.halted { "yes" } else { "no" }
                )
            },
        );
        frame.render_widget(
            Paragraph::new(vec![
                Line::from(format!(
                    "{}  {}  {}   at {}",
                    snapshot.key, snapshot.environment, snapshot.currency, snapshot.at
                )),
                Line::from(vec![
                    Span::styled("cash ", Style::new().fg(Color::DarkGray)),
                    Span::raw(snapshot.cash.clone()),
                    Span::styled("   equity ", Style::new().fg(Color::DarkGray)),
                    Span::raw(snapshot.equity.clone()),
                    Span::styled("   buying power ", Style::new().fg(Color::DarkGray)),
                    Span::raw(snapshot.buying_power.clone()),
                ]),
                Line::from(format!("session {session}   pending {pending}   {guard}")),
            ])
            .block(Block::bordered().title(format!("Account  {}", snapshot.account_id))),
            head,
        );
    } else {
        frame.render_widget(
            Paragraph::new("Select an account with j/k; Enter reloads it.")
                .block(Block::bordered().title("Account")),
            head,
        );
    }

    if let Some(error) = &state.view.orders_error {
        frame.render_widget(
            Paragraph::new(error.clone())
                .block(Block::bordered().title("Open orders"))
                .wrap(Wrap { trim: false })
                .style(Style::new().fg(Color::Red)),
            orders_area,
        );
    } else {
        let rows = state
            .view
            .orders
            .iter()
            .map(|order| {
                Row::new(vec![
                    Cell::from(order.client_order_id.clone()),
                    Cell::from(order.symbol.clone()),
                    Cell::from(order.side.clone()),
                    Cell::from(order.order_type.clone()),
                    Cell::from(order.qty.clone()),
                    Cell::from(order.filled_qty.clone()),
                    Cell::from(order.status.clone()),
                ])
            })
            .collect();
        let selected = if state.pane == ConnectorPane::Orders {
            state.order_selected
        } else {
            usize::MAX
        };
        let title = if state.pane == ConnectorPane::Orders {
            format!(
                "Open orders ({})  c cancels the selected order",
                state.view.orders.len()
            )
        } else {
            format!("Open orders ({})  o selects", state.view.orders.len())
        };
        table(
            frame,
            orders_area,
            &title,
            &[
                "Client id",
                "Symbol",
                "Side",
                "Type",
                "Qty",
                "Filled",
                "Status",
            ],
            &[
                Constraint::Min(12),
                Constraint::Min(8),
                Constraint::Length(5),
                Constraint::Length(6),
                Constraint::Length(9),
                Constraint::Length(9),
                Constraint::Length(12),
            ],
            rows,
            selected,
        );
    }

    let positions = state
        .view
        .snapshot
        .as_ref()
        .map(|snapshot| snapshot.positions.as_slice())
        .unwrap_or(&[]);
    let rows = positions
        .iter()
        .map(|position| {
            Row::new(vec![
                Cell::from(position.symbol.clone()),
                Cell::from(position.qty.clone()),
                Cell::from(position.avg_price.clone()),
                Cell::from(position.market_price.clone()),
                Cell::from(position.market_value.clone()),
            ])
        })
        .collect();
    table(
        frame,
        positions_area,
        &format!("Positions ({})", positions.len()),
        &["Symbol", "Qty", "Avg price", "Price", "Value"],
        &[
            Constraint::Min(10),
            Constraint::Length(9),
            Constraint::Length(11),
            Constraint::Length(10),
            Constraint::Length(11),
        ],
        rows,
        usize::MAX,
    );

    let title = match &state.view.fills_cursor {
        Some(cursor) => format!(
            "Recent fills ({})  cursor {}",
            state.view.fills.len(),
            cursor
        ),
        None => format!("Recent fills ({})", state.view.fills.len()),
    };
    if let Some(error) = &state.view.fills_error {
        frame.render_widget(
            Paragraph::new(error.clone())
                .block(Block::bordered().title(title))
                .wrap(Wrap { trim: false })
                .style(Style::new().fg(Color::Red)),
            fills_area,
        );
    } else {
        let rows = state
            .view
            .fills
            .iter()
            .map(|fill| {
                Row::new(vec![
                    Cell::from(fill.at.clone()),
                    Cell::from(fill.client_order_id.clone()),
                    Cell::from(fill.symbol.clone()),
                    Cell::from(fill.side.clone()),
                    Cell::from(fill.qty.clone()),
                    Cell::from(fill.price.clone()),
                    Cell::from(if fill.fee_currency.is_empty() {
                        fill.fee.clone()
                    } else {
                        format!("{} {}", fill.fee, fill.fee_currency)
                    }),
                ])
            })
            .collect();
        table(
            frame,
            fills_area,
            &title,
            &["At", "Client id", "Symbol", "Side", "Qty", "Price", "Fee"],
            &[
                Constraint::Length(20),
                Constraint::Min(10),
                Constraint::Min(8),
                Constraint::Length(5),
                Constraint::Length(9),
                Constraint::Length(10),
                Constraint::Length(8),
            ],
            rows,
            usize::MAX,
        );
    }
}

fn download(frame: &mut Frame, area: Rect, app: &App) {
    let dl = &app.dl;
    let markets = dl.markets().join(", ");
    let rows = [
        (
            "Source",
            dl.source_id(),
            format!(
                "h/l to change: {}",
                dl.sources
                    .iter()
                    .map(|s| text(s, "id"))
                    .collect::<Vec<_>>()
                    .join(", ")
            ),
        ),
        (
            "Market",
            dl.market_id(),
            format!("h/l to change: {markets}"),
        ),
        (
            "Symbols",
            dl.symbols.clone(),
            "comma separated, Enter to edit".to_owned(),
        ),
        ("Dataset id", dl.id.clone(), "Enter to edit".to_owned()),
        (
            "Interval",
            if dl.interval.is_empty() {
                "1d".to_owned()
            } else {
                dl.interval.clone()
            },
            "1m or 1d, Enter to edit".to_owned(),
        ),
    ];
    let lines: Vec<Line> = rows
        .iter()
        .enumerate()
        .map(|(i, (name, value, hint))| {
            let cursor = if app.editing && dl.field == i {
                "_"
            } else {
                ""
            };
            let style = if dl.field == i {
                Style::new().add_modifier(Modifier::REVERSED)
            } else {
                Style::new()
            };
            Line::from(vec![
                Span::styled(format!("{name:<11}{value}{cursor}"), style),
                Span::styled(format!("   {hint}"), Style::new().fg(Color::DarkGray)),
            ])
        })
        .collect();
    frame.render_widget(
        Paragraph::new(lines).block(Block::bordered().title("Download  (g starts it as a job)")),
        area,
    );
}

fn jobs(frame: &mut Frame, area: Rect, app: &App) {
    let block = Block::bordered().title("Jobs  (c = stop the selected job)");
    let inner = block.inner(area);
    frame.render_widget(block, area);
    let rows = Layout::vertical(vec![Constraint::Length(2); app.jobs.len().max(1)]).split(inner);
    if app.jobs.is_empty() {
        frame.render_widget(
            Paragraph::new("No jobs. Press r on the Alphas screen to run a backtest."),
            inner,
        );
        return;
    }
    for (i, (job, row)) in app.jobs.iter().zip(rows.iter()).enumerate() {
        if row.height == 0 {
            continue;
        }
        let state = match job.state {
            JobState::Running => "running",
            JobState::Done => "done",
            JobState::Failed => "failed",
            JobState::Cancelled => "cancelled",
        };
        let marker = if i == app.selected[6] { ">" } else { " " };
        let color = match job.state {
            JobState::Failed => Color::Red,
            JobState::Done => Color::Green,
            _ => ACCENT,
        };
        frame.render_widget(
            Gauge::default()
                .gauge_style(Style::new().fg(color))
                .percent(job.percent.clamp(0.0, 100.0) as u16)
                .label(format!("{marker} {}  {state}  {}", job.label, job.note)),
            *row,
        );
    }
}

fn help(frame: &mut Frame) {
    let area = frame.area();
    let width = 64.min(area.width);
    let height = 20.min(area.height);
    let popup = Rect::new(
        area.x + (area.width - width) / 2,
        area.y + (area.height - height) / 2,
        width,
        height,
    );
    frame.render_widget(Clear, popup);
    let lines = [
        "Tab / Shift-Tab, 1-8   switch screens",
        "j / k, arrows          move the selection",
        "Enter                  open a run, dataset, session or alpha",
        "Esc                    close detail / exit typing mode",
        "/                      filter the list or search chat",
        "r                      backtest alpha (Alphas) / reload (Chat)",
        "F                      backtest, never reuse a run (--rerun)",
        "c                      stop job or cancel chat stream",
        "R                      reload the screen",
        "Paper: p u s S         pause, resume, stop, stop and flatten",
        "Connectors: l o a d h r c  list, orders, auth, doctor, halt, refresh, cancel",
        "Download: g            start the download as a job",
        "Chat: i n m r R / c   type, new, model, reasoning, refresh, search, cancel",
        "?                      this help",
        "q, Ctrl-C              quit",
        "",
        "Every action runs a vth command; nothing is read from files.",
    ];
    frame.render_widget(
        Paragraph::new(lines.join("\n")).block(Block::bordered().title(" Keys ")),
        popup,
    );
}

fn chat(frame: &mut Frame, area: Rect, app: &App) {
    let [main_area, input_area] =
        Layout::vertical([Constraint::Min(6), Constraint::Length(3)]).areas(area);

    let [left_col, right_col] =
        Layout::horizontal([Constraint::Length(32), Constraint::Min(30)]).areas(main_area);

    let [harness_area, session_area] =
        Layout::vertical([Constraint::Length(7), Constraint::Min(6)]).areas(left_col);

    // 1. Harnesses pane
    let h_style = if app.chat.pane == crate::app::ChatPane::Harnesses {
        Style::new().fg(ACCENT).add_modifier(Modifier::BOLD)
    } else {
        Style::new()
    };
    let h_block = Block::bordered()
        .title(" Harnesses (m=model, r=reasoning, R=refresh) ")
        .border_style(h_style);
    let h_inner = h_block.inner(harness_area);
    frame.render_widget(h_block, harness_area);

    let h_lines: Vec<Line> = if app.chat.harnesses.is_empty() {
        vec![Line::from(Span::styled(
            "No harness is installed",
            Style::new().fg(Color::DarkGray),
        ))]
    } else {
        app.chat
            .harnesses
            .iter()
            .enumerate()
            .map(|(i, h)| {
                let name = text(h, "name");
                let status = text(h, "status");
                let marker = if i == app.chat.selected_harness {
                    "> "
                } else {
                    "  "
                };
                let is_active = app.chat.active_harness.as_deref() == Some(name);
                let tag = if is_active { "*" } else { " " };
                let style = if i == app.chat.selected_harness {
                    Style::new().add_modifier(Modifier::REVERSED)
                } else {
                    Style::new()
                };
                Line::from(vec![
                    Span::styled(marker, Style::new().fg(ACCENT)),
                    Span::styled(format!("{tag}{name:<10}"), style),
                    Span::styled(format!(" [{status}]"), Style::new().fg(Color::DarkGray)),
                ])
            })
            .collect()
    };
    frame.render_widget(Paragraph::new(h_lines), h_inner);

    // 2. Sessions pane
    let s_style = if app.chat.pane == crate::app::ChatPane::Sessions {
        Style::new().fg(ACCENT).add_modifier(Modifier::BOLD)
    } else {
        Style::new()
    };
    let s_block = Block::bordered()
        .title(" Sessions (n=new, /=search) ")
        .border_style(s_style);
    let s_inner = s_block.inner(session_area);
    frame.render_widget(s_block, session_area);

    let s_lines: Vec<Line> = if app.chat.sessions.is_empty() {
        vec![Line::from(Span::styled(
            "No sessions. Press 'n' for new",
            Style::new().fg(Color::DarkGray),
        ))]
    } else {
        app.chat
            .sessions
            .iter()
            .enumerate()
            .map(|(i, s)| {
                let title = text(s, "title");
                let marker = if i == app.chat.selected_session {
                    "> "
                } else {
                    "  "
                };
                let is_active =
                    app.chat.active_session_id.as_deref() == s.get("id").and_then(Value::as_str);
                let tag = if is_active { "*" } else { " " };
                let style = if i == app.chat.selected_session {
                    Style::new().add_modifier(Modifier::REVERSED)
                } else {
                    Style::new()
                };
                Line::from(vec![
                    Span::styled(marker, Style::new().fg(ACCENT)),
                    Span::styled(format!("{tag}{title}"), style),
                ])
            })
            .collect()
    };
    frame.render_widget(Paragraph::new(s_lines), s_inner);

    // 3. Conversation Messages pane
    let m_style = if app.chat.pane == crate::app::ChatPane::Messages {
        Style::new().fg(ACCENT).add_modifier(Modifier::BOLD)
    } else {
        Style::new()
    };
    let sess_title = app
        .chat
        .active_session_title
        .as_deref()
        .unwrap_or("New Session");
    let harness_str = app.chat.active_harness.as_deref().unwrap_or("-");
    let model_str = app.chat.active_model.as_deref().unwrap_or("-");
    let model_src = app
        .chat
        .active_model_source
        .as_deref()
        .map(|s| format!(" ({s})"))
        .unwrap_or_default();
    let reasoning_str = app.chat.active_reasoning.as_deref().unwrap_or("-");
    let reasoning_src = app
        .chat
        .active_reasoning_source
        .as_deref()
        .map(|s| format!(" ({s})"))
        .unwrap_or_default();
    let m_block = Block::bordered()
        .title(format!(
            " Conversation: {sess_title} [{harness_str} | model: {model_str}{model_src} | reasoning: {reasoning_str}{reasoning_src}] "
        ))
        .border_style(m_style);
    let m_inner = m_block.inner(right_col);
    frame.render_widget(m_block, right_col);

    let mut m_lines: Vec<Line> = Vec::new();
    if app.chat.messages.is_empty() && !app.chat.streaming {
        let empty = match &app.chat.harness_hint {
            Some(hint) => hint,
            None => "No messages. Press 'i' to type a message and Enter to send.",
        };
        m_lines.push(Line::from(Span::styled(
            empty,
            Style::new().fg(Color::DarkGray),
        )));
    } else {
        for msg in &app.chat.messages {
            let role = text(msg, "role");
            let content = text(msg, "content");
            let (label, style) = match role {
                "user" => (
                    "User: ",
                    Style::new().fg(Color::Cyan).add_modifier(Modifier::BOLD),
                ),
                "assistant" => (
                    "Assistant: ",
                    Style::new().fg(Color::Green).add_modifier(Modifier::BOLD),
                ),
                _ => ("System: ", Style::new().fg(Color::DarkGray)),
            };
            m_lines.push(Line::from(vec![
                Span::styled(label, style),
                Span::raw(content),
            ]));
            m_lines.push(Line::raw(""));
        }
        if app.chat.streaming {
            m_lines.push(Line::from(vec![
                Span::styled(
                    "Assistant (streaming): ",
                    Style::new().fg(Color::Yellow).add_modifier(Modifier::BOLD),
                ),
                Span::raw(&app.chat.stream_buffer),
                Span::styled("█", Style::new().fg(Color::Yellow)),
            ]));
        }
    }
    frame.render_widget(Paragraph::new(m_lines).wrap(Wrap { trim: false }), m_inner);

    // 4. Input pane
    let (i_title, i_text, i_style) = if app.chat.searching {
        (
            " Search (Enter executes, Esc cancels) ",
            format!("{}_", app.chat.search_query),
            Style::new().fg(Color::Yellow),
        )
    } else if app.chat.typing {
        (
            " Message (Typing - Enter sends, Esc leaves) ",
            format!("{}_", app.chat.input),
            Style::new().fg(Color::Yellow).add_modifier(Modifier::BOLD),
        )
    } else {
        let style = if app.chat.pane == crate::app::ChatPane::Input {
            Style::new().fg(ACCENT)
        } else {
            Style::new()
        };
        (
            " Message (Press 'i' to type) ",
            app.chat.input.clone(),
            style,
        )
    };
    frame.render_widget(
        Paragraph::new(i_text).block(Block::bordered().title(i_title).border_style(i_style)),
        input_area,
    );
}
