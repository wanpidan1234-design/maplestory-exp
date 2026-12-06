use maple_exp::{exp::Reading, history, writer::Writer};
use rusqlite::Connection;

#[test]
fn samples_and_snapshots_commit_together() {
    let dir = std::env::temp_dir().join(format!(
        "maple-writer-test-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    std::fs::create_dir(&dir).unwrap();
    let path = dir.join("history.sqlite3");
    {
        let (mut writer, mut ledger, elapsed) = Writer::open(&path).unwrap();
        assert_eq!(elapsed, 0.0);
        let (mut stale, _, _) = Writer::open(&path).unwrap();
        let r = Reading {
            current: Some(100),
            cap: Some(200),
            percent: Some(50.0),
        };
        ledger.sample(1.0, 100, r.cap, false);
        writer
            .append(57599.0, 0.0, &r, "baseline", 0, &ledger)
            .unwrap();
        assert!(
            stale
                .append(57599.0, 0.0, &r, "baseline", 0, &ledger)
                .is_err()
        );
        let r = Reading {
            current: Some(120),
            cap: Some(200),
            percent: Some(60.0),
        };
        ledger.sample(3.0, 120, r.cap, false);
        writer.append(57601.0, 2.0, &r, "ok", 20, &ledger).unwrap();
        let db = Connection::open(&path).unwrap();
        let by_day: Vec<f64> = db
            .prepare("SELECT seconds FROM daily_time ORDER BY day")
            .unwrap()
            .query_map([], |r| r.get(0))
            .unwrap()
            .collect::<Result<_, _>>()
            .unwrap();
        assert_eq!(by_day, [1.0, 1.0]);
        db.execute_batch("CREATE TRIGGER fail_snapshot BEFORE INSERT ON resume_state BEGIN SELECT RAISE(ABORT,'injected storage failure'); END;").unwrap();
        ledger.sample(4.0, 130, r.cap, false);
        assert!(
            writer
                .append(
                    57602.0,
                    3.0,
                    &Reading {
                        current: Some(130),
                        ..r
                    },
                    "ok",
                    10,
                    &ledger
                )
                .is_err()
        );
        let saved = history::resume(&path).unwrap();
        assert_eq!(saved.total(), 20);
        assert_eq!(saved.elapsed, 2.0);
        assert_eq!(
            history::days(&path)
                .unwrap()
                .iter()
                .map(|d| d.samples)
                .sum::<i64>(),
            2
        );
        db.execute_batch("DROP TRIGGER fail_snapshot").unwrap();
    }
    {
        let (mut writer, mut t, elapsed) = Writer::open(&path).unwrap();
        assert_eq!(elapsed, 2.0);
        assert_eq!(t.sample(500.0, 190, None, false), ("baseline", 0));
        writer
            .append(
                60000.0,
                elapsed,
                &Reading {
                    current: Some(190),
                    cap: None,
                    percent: None,
                },
                "baseline",
                0,
                &t,
            )
            .unwrap();
        assert_eq!(t.total, 20);
        assert_eq!(t.rates.windows()[0].per_minute, Some(600.0));
    }
    std::fs::remove_file(path).unwrap();
    std::fs::remove_dir(dir).unwrap();
}

// Ensure accepting a failed checkpoint can never silently create a new session.
#[test]
fn absent_parent_database_is_not_created_by_read_only_history() {
    let path = std::env::temp_dir().join(format!("missing-maple-{}-db", std::process::id()));
    assert!(history::days(&path).is_err());
    assert!(!path.exists());
}
